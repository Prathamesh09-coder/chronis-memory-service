from app.database import SessionLocal
from app.services.audit import verify

if __name__ == "__main__":
    with SessionLocal() as db:
        if not verify(db):
            raise SystemExit("Audit mismatch. Review the database and volume integrity.")
        print("Audit entries agree with the independent receipts.")
