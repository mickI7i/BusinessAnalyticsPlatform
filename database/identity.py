"""Identity schema is intentionally separate from the business metadata."""
from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, ForeignKey,
                        Integer, String, UniqueConstraint)
from sqlalchemy.orm import declarative_base

from database.models import Business

Identity = declarative_base()


class Account(Identity):
    __tablename__ = "AuthAccounts"
    id = Column(Integer, primary_key=True)
    email = Column(String(254), unique=True, nullable=False)
    password_hash = Column(String(160), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    sharing_code = Column(String(32), nullable=False, unique=True)


class Membership(Identity):
    __tablename__ = "AuthMemberships"
    id = Column(Integer, primary_key=True)
    user_id = Column(ForeignKey(Account.id), nullable=False)
    business_id = Column(ForeignKey(Business.id), nullable=False)
    role = Column(String(12), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    __table_args__ = (UniqueConstraint("user_id", "business_id"),
                      CheckConstraint("role IN ('Owner','Manager','Viewer')"))


class LoginSession(Identity):
    __tablename__ = "AuthSessions"
    digest = Column(String(64), primary_key=True)
    membership_id = Column(ForeignKey(Membership.id), nullable=False, index=True)
    expires = Column(DateTime, nullable=False)
    idle_until = Column(DateTime, nullable=False)


class Throttle(Identity):
    __tablename__ = "AuthThrottle"
    digest = Column(String(64), primary_key=True)
    until = Column(DateTime, nullable=False)
    attempts = Column(Integer, nullable=False)
