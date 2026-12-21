"""Local operator only. Never imported by the web application."""
import argparse
from getpass import getpass

from database.auth import _new_owner, _revoke, normalize
from database.connection import MaintenanceSession
from database.identity import Account, Membership
from database.models import Business


def bootstrap(business_id, email, password):
    with MaintenanceSession.begin() as db:
        business = db.query(Business).with_hint(
            Business, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql"
        ).filter_by(id=business_id).first()
        if not business or db.query(Membership).filter_by(business_id=business_id).first():
            raise ValueError("Business missing or already assigned.")
        _new_owner(db, business_id, email, password)


def set_active(email, active):
    with MaintenanceSession.begin() as db:
        user = db.query(Account).filter_by(email=normalize(email)).one()
        user.active = active
        _revoke(db, user.id)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["bootstrap", "activate", "deactivate"])
    parser.add_argument("--business", type=int)
    args = parser.parse_args()
    email = normalize(input("Verified account email: "))
    if args.action == "bootstrap":
        if not args.business:
            parser.error("Specify --business.")
        with MaintenanceSession() as db:
            business = db.get(Business, args.business)
            if not business:
                parser.error("Unknown business.")
            print("Business", business.id, business.name)
        if input("Confirm verified owner by typing the business ID: ") != str(args.business):
            return
        password = getpass("Owner password: ")
        if password != getpass("Repeat password: "):
            parser.error("Passwords differ.")
        bootstrap(args.business, email, password)
    elif input("Type the action to confirm: ") == args.action:
        set_active(email, args.action == "activate")


if __name__ == "__main__":
    main()
