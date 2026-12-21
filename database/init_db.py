
from database.connection import engine, MaintenanceSession
from database.models import Base, Business


def initialize_database():

    print("Connecting to SQL Server...")

    # Create tables if they do not already exist
    Base.metadata.create_all(bind=engine)

    print("Database tables created successfully.")

    # Create a default business if one does not exist
    with MaintenanceSession() as db:

        business = db.query(Business).filter_by(id=1).first()

        if business is None:
            business = Business(
                id=1,
                name="My Business"
            )

            db.add(business)
            db.commit()

            print("Default business created.")

    print("Database initialization completed.")


if __name__ == "__main__":
    initialize_database()
