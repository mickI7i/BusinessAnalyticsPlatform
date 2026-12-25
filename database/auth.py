"""Identity service. Passwords and raw session tokens never enter ORM columns."""
from datetime import timedelta
from hashlib import scrypt
from hmac import compare_digest
import re
import secrets
from threading import BoundedSemaphore

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from database import access
from database.access import Denied, digest, now, resolve
from database.connection import MaintenanceSession
from database.identity import Account, LoginSession, Membership, Throttle
from database.models import Business, BusinessSettings

IDLE = timedelta(minutes=30)
LIFETIME = timedelta(hours=8)
WINDOW = timedelta(minutes=15)
LIMIT = 5
_WORKERS = BoundedSemaphore(2)
GENERIC = "Unable to sign in. Check your details or try again later."


def normalize(email):
    email = email.strip().casefold()
    if (len(email) > 254 or not re.fullmatch(
            r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email)
            or ".." in email or email.startswith(".") or ".@" in email):
        raise ValueError("Enter a valid email address.")
    return email


def _derive(password, salt):
    with _WORKERS:
        return scrypt(password.encode(), salt=salt, n=2**17, r=8, p=1,
                      maxmem=192 * 1024 * 1024, dklen=32)


def _hash(password):
    if not 15 <= len(password) <= 256 or not password.strip():
        raise ValueError("Use a password of 15 to 256 characters.")
    salt = secrets.token_bytes(16)
    return "scrypt-v1$" + salt.hex() + "$" + _derive(password, salt).hex()


def _matches(password, stored):
    record = re.fullmatch(r"scrypt-v1\$([0-9a-f]{32})\$([0-9a-f]{64})", stored or "")
    if not record or len(password) > 256:
        # Unknown accounts and malformed records take the same verification path.
        _derive(password[:256], secrets.token_bytes(16))
        return False
    salt, expected = record.groups()
    return compare_digest(_derive(password, bytes.fromhex(salt)), bytes.fromhex(expected))


def _reserve(email=None):
    # Reserve before expensive verification. SQL Server serializes competing
    # requests for the same unique key, including first-time attempts.
    try:
        with MaintenanceSession.begin() as db:
            # Password changes must authorize the throttle write itself.
            key = digest(_actor(db).email if email is None else email)
            stamp = now()
            row = db.query(Throttle).with_hint(
                Throttle, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql"
            ).filter_by(digest=key).first()
            if row is None:
                db.add(Throttle(digest=key, attempts=1, until=stamp + WINDOW))
            elif row.until <= stamp:
                row.attempts, row.until = 1, stamp + WINDOW
            elif row.attempts >= LIMIT:
                raise Denied()
            else:
                row.attempts += 1
    except IntegrityError:
        raise Denied() from None


def _new_owner(db, business_id, email, password):
    user = Account(email=normalize(email), password_hash=_hash(password),
                   sharing_code=secrets.token_hex(16))
    db.add(user)
    db.flush()
    db.add(Membership(user_id=user.id, business_id=business_id, role="Owner"))


def register(name, email, password):
    name = name.strip()
    if not 1 <= len(name) <= 150:
        raise ValueError("Enter a business name of up to 150 characters.")
    try:
        with MaintenanceSession.begin() as db:
            business = Business(name=name)
            db.add(business)
            db.flush()
            if business.id == 1:
                raise ValueError("Initialize the reserved legacy business before registration.")
            db.add(BusinessSettings(business_id=business.id))
            _new_owner(db, business.id, email, password)
    except IntegrityError:
        raise ValueError("Registration unavailable for these details.") from None


def _issue(db, membership_id, expires=None):
    token = secrets.token_urlsafe(32)
    stamp = now()
    db.add(LoginSession(digest=digest(token), membership_id=membership_id,
                        expires=expires or stamp + LIFETIME, idle_until=stamp + IDLE))
    return token


def login(email, password):
    try:
        email = normalize(email)
    except ValueError:
        raise Denied() from None
    _reserve(email)
    with MaintenanceSession.begin() as db:
        user = db.query(Account).with_hint(
            Account, "WITH (HOLDLOCK)", dialect_name="mssql").filter_by(email=email).first()
        if not _matches(password, user.password_hash if user else None) or not user.active:
            raise Denied()
        membership = db.query(Membership).filter_by(
            user_id=user.id, active=True).order_by(Membership.id).first()
        if not membership:
            raise Denied()
        db.execute(delete(Throttle).where(Throttle.digest == digest(email)))
        return _issue(db, membership.id)


def resume(token):
    key = digest(token)
    with MaintenanceSession.begin() as db:
        actor = resolve(db.connection(), key)
        stamp = now()
        result = db.execute(update(LoginSession).where(
            LoginSession.digest == key, LoginSession.expires > stamp,
            LoginSession.idle_until > stamp).values(idle_until=stamp + IDLE))
        if result.rowcount != 1:
            raise Denied()
        return actor


def logout(token):
    with MaintenanceSession.begin() as db:
        db.execute(delete(LoginSession).where(LoginSession.digest == digest(token)))


def _actor(db, action="read"):
    access.require(action)
    return access.revalidate(db.connection(), lock=True)


def profile():
    with MaintenanceSession() as db:
        actor = _actor(db)
        businesses = db.query(Business.id, Business.name).join(
            Membership, Membership.business_id == Business.id).filter(
            Membership.user_id == actor.user_id, Membership.active == True
        ).order_by(Business.id).all()
        return db.get(Account, actor.user_id).sharing_code, dict(businesses)


def switch(business_id):
    with MaintenanceSession.begin() as db:
        actor = _actor(db)
        target = db.query(Membership).filter_by(
            user_id=actor.user_id, business_id=business_id, active=True).first()
        if target is None:
            raise Denied()
        expires = db.get(LoginSession, actor.session_key).expires
        db.execute(delete(LoginSession).where(LoginSession.digest == actor.session_key))
        return _issue(db, target.id, expires)


def _revoke(db, uid, business_id=None):
    ids = select(Membership.id).where(Membership.user_id == uid)
    if business_id is not None:
        ids = ids.where(Membership.business_id == business_id)
    db.execute(delete(LoginSession).where(LoginSession.membership_id.in_(ids)))


def change_password(old, new):
    _reserve()
    with MaintenanceSession.begin() as db:
        actor = _actor(db)
        user = db.get(Account, actor.user_id)
        if not _matches(old, user.password_hash):
            raise Denied()
        if old == new:
            raise ValueError("Choose a different password.")
        user.password_hash = _hash(new)
        _revoke(db, user.id)
        db.execute(delete(Throttle).where(Throttle.digest == digest(user.email)))


def members():
    with MaintenanceSession() as db:
        actor = _actor(db, "admin")
        return db.query(Membership.id, Account.email, Membership.role, Membership.active
                        ).join(Account).filter(Membership.business_id == actor.business_id
                                              ).order_by(Account.email).all()


def set_member(role, *, membership_id=None, email=None, code=None, active=True):
    """An owner can grant access only to this business. No global account edits."""
    if role not in access.PERMISSIONS or type(active) is not bool:
        raise Denied()
    with MaintenanceSession.begin() as db:
        actor = _actor(db, "admin")
        if membership_id is None:
            user = db.query(Account).filter_by(email=normalize(email), active=True).first()
            if not user or not code or not compare_digest(user.sharing_code.encode(), code.strip().encode()):
                raise Denied()
            if db.query(Membership).filter_by(user_id=user.id, business_id=actor.business_id).first():
                raise ValueError("This account already has a membership.")
            db.add(Membership(business_id=actor.business_id, user_id=user.id, role=role))
        else:
            member = db.query(Membership).filter_by(
                id=membership_id, business_id=actor.business_id).first()
            if member is None or member.user_id == actor.user_id:
                raise Denied()
            member.role, member.active = role, active
            _revoke(db, member.user_id, actor.business_id)
