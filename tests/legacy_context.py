"""Explicit identity for pre-authentication unit fixtures using maintenance sessions."""
from contextlib import contextmanager
from unittest.mock import patch
from uuid import uuid4

from database import access


@contextmanager
def owner(business_id=1):
    actor = access.Principal(1, "fixture@example.invalid", 1, business_id,
                             "Fixture", "Owner", uuid4().hex)
    with patch.object(access, "current", return_value=actor), \
            patch.object(access, "revalidate", return_value=actor):
        yield actor
