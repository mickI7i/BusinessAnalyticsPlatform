"""Per-rerun identity and policy for business ORM sessions."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import wraps
from hashlib import sha256

from sqlalchemy import Table, event, inspect, select
from sqlalchemy.orm import Session, with_loader_criteria
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import TextClause

from database.identity import Account, LoginSession, Membership
from database.models import (Base, Business, BusinessSettings, Expense, InventoryCostLayer,
                             InventorySettings, Product, Purchase, PurchaseItem,
                             Sale, SaleItem, StockMovement)

PERMISSIONS = {"Owner": {"read", "operate", "admin"},
               "Manager": {"read", "operate"}, "Viewer": {"read"}}


class Denied(PermissionError):
    def __init__(self):
        super().__init__("Access unavailable. Sign in again or contact your business owner.")


@dataclass(frozen=True)
class Principal:
    user_id: int
    email: str
    membership_id: int
    business_id: int
    business: str
    role: str
    session_key: str = field(repr=False)


_actor = ContextVar("business_principal", default=None)


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(token):
    return sha256(token.encode()).hexdigest()


def resolve(conn, key, *, lock=False):
    s, m, u, b = [model.__table__ for model in (LoginSession, Membership, Account, Business)]
    stamp = now()
    stmt = select(u.c.id, u.c.email, m.c.id, b.c.id, b.c.name, m.c.role).select_from(
        s.join(m).join(u).join(b)
    ).where(s.c.digest == key, s.c.expires > stamp, s.c.idle_until > stamp,
            m.c.active == True, u.c.active == True)
    if lock:
        for table in (s, m, u):
            stmt = stmt.with_hint(table, "WITH (HOLDLOCK)", dialect_name="mssql")
    row = conn.execute(stmt).first()
    if not row or row.role not in PERMISSIONS:
        raise Denied()
    return Principal(*row, key)


def current():
    actor = _actor.get()
    if not actor:
        raise Denied()
    return actor


def allowed(action):
    return action in PERMISSIONS.get(current().role, ())


def require(action="read", business_id=None):
    actor = current()
    if not allowed(action) or (business_id is not None and actor.business_id != business_id):
        raise Denied()
    return actor.business_id


def revalidate(conn=None, *, lock=False):
    actor = current()
    if conn is None:
        from database.connection import engine
        with engine.connect() as connection:
            return revalidate(connection)
    if resolve(conn, actor.session_key, lock=lock) != actor:
        raise Denied()
    return actor


@contextmanager
def authenticated(token):
    from database.auth import resume
    if not token:
        raise Denied()
    actor = resume(token)
    reset = _actor.set(actor)
    try:
        yield actor
    finally:
        _actor.reset(reset)


def tenant_cache(**options):
    """Check the live membership before *every* lookup, including cache hits."""
    import streamlit as st

    def decorate(fn):
        def cached(session_key, args, kwargs):
            return fn(*args, **kwargs)

        cached.__qualname__ = fn.__qualname__
        cached.__module__ = fn.__module__
        cached = st.cache_data(**options)(cached)

        @wraps(fn)
        def checked(business_id, *args, **kwargs):
            require("read", business_id)
            actor = revalidate()
            return cached(actor.session_key, (business_id, *args), kwargs)

        checked.clear = cached.clear
        return checked
    return decorate


class TenantSession(Session):
    def __init__(self, **kwargs):
        self.actor = current()
        super().__init__(**kwargs)

    def check(self):
        if current() != self.actor:
            raise Denied()

    def get(self, *args, **kwargs):
        self.check()
        revalidate(self.connection())
        return super().get(*args, **kwargs)

    def forbidden(self, *args, **kwargs):
        raise Denied()

    bulk_save_objects = bulk_insert_mappings = bulk_update_mappings = merge = forbidden


ROOTS = (Product, Purchase, Sale, Expense, BusinessSettings, InventorySettings,
         InventoryCostLayer, StockMovement)
LINES = {SaleItem: (Sale, "sale_id"), PurchaseItem: (Purchase, "purchase_id")}


@event.listens_for(TenantSession, "after_begin")
def validate_transaction(db, transaction, connection):
    db.check()
    revalidate(connection)


@event.listens_for(TenantSession, "do_orm_execute")
def scoped_reads(state):
    db = state.session
    db.check()
    if db.in_transaction():
        revalidate(db.connection())
    if not state.is_select or not state.is_orm_statement or state.is_from_statement:
        raise Denied()
    # A count or nested query can hide its inner mappers from all_mappers.
    for node in visitors.iterate(state.statement):
        if isinstance(node, TextClause) or (
                isinstance(node, Table) and node.metadata is not Base.metadata):
            raise Denied()
    bid = require()
    filters = [with_loader_criteria(Business, Business.id == bid, include_aliases=True)]
    owned_products = select(Product.id).where(Product.business_id == bid).correlate(None)
    for model in ROOTS:
        condition = model.business_id == bid
        if model in (StockMovement, InventoryCostLayer):
            condition &= model.product_id.in_(owned_products)
        if model is InventoryCostLayer:
            purchases = select(Purchase.id).where(Purchase.business_id == bid).correlate(None)
            condition &= model.source_id.is_(None) | model.source_id.in_(purchases)
        filters.append(with_loader_criteria(model, condition, include_aliases=True))
    for item, (parent, field) in LINES.items():
        owned = select(parent.id).where(parent.business_id == bid).correlate(None)
        filters.append(with_loader_criteria(
            item, getattr(item, field).in_(owned) & item.product_id.in_(owned_products),
            include_aliases=True))
    if any(mapper.class_ not in (*ROOTS, *LINES, Business) for mapper in state.all_mappers):
        raise Denied()
    state.statement = state.statement.options(*filters)


@event.listens_for(TenantSession, "before_attach")
def no_detached_objects(db, obj):
    db.check()
    require("operate")
    if inspect(obj).detached:
        raise Denied()


@event.listens_for(TenantSession, "before_flush")
def check_changes(db, context, instances):
    db.check()
    bid = require("operate")
    conn = db.connection()
    revalidate(conn, lock=True)
    if db.deleted:
        raise Denied()

    def owned(model, pk):
        table = model.__table__
        if not pk or not conn.scalar(select(table.c.id).where(
                table.c.id == pk, table.c.business_id == bid)):
            raise Denied()

    for obj in db.new.union(db.dirty):
        model = type(obj)
        state = inspect(obj)
        if model not in (*ROOTS, *LINES, Business):
            raise Denied()
        if model in (BusinessSettings, Business):
            require("admin")
        if state.pending and obj.id is not None:
            raise Denied()
        if state.persistent and model in (Sale, Purchase, StockMovement, Expense):
            raise Denied()
        if state.persistent and state.attrs.id.history.has_changes():
            raise Denied()
        # Only explicit, validated foreign keys are used by the posting services.
        # ORM relationship synchronization happens after before_flush.
        if any(state.attrs[rel.key].history.has_changes() for rel in state.mapper.relationships):
            raise Denied()
        if model is Business:
            if obj.id != bid or not state.persistent:
                raise Denied()
            continue
        if model in ROOTS:
            if obj.business_id != bid:
                raise Denied()
            if state.persistent:
                owned(model, obj.id)
        if model in LINES:
            if state.persistent:
                raise Denied()
            parent, field = LINES[model]
            owned(parent, getattr(obj, field))
        if model in (SaleItem, PurchaseItem, InventoryCostLayer, StockMovement):
            owned(Product, obj.product_id)
        if model is InventoryCostLayer:
            if obj.source_id is not None:
                owned(Purchase, obj.source_id)
            elif state.pending and obj.source_type == "Opening":
                # Never replace a hidden receipt with an estimated opening layer.
                layer = InventoryCostLayer.__table__.c
                purchase = Purchase.__table__.c
                valid = select(purchase.id).where(purchase.business_id == bid)
                if conn.scalar(select(layer.id).where(
                        layer.business_id == bid, layer.product_id == obj.product_id,
                        layer.quantity_remaining > 0, layer.source_id.is_not(None),
                        layer.source_id.not_in(valid)).limit(1)):
                    raise Denied()


@event.listens_for(TenantSession, "before_commit")
def check_commit(db):
    db.check()
    revalidate(db.connection(), lock=True)
