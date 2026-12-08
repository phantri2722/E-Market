"""Create or refresh the local demo accounts. Safe to rerun.

    uv run --locked --env-file .env python -m scripts.seed_demo_accounts

Accounts (password from EMARKET_DEMO_PASSWORD, default ``emarket-demo-2026``; local use only):

* admin@example.com – admin console
* buyer@example.com, buyer2@example.com – storefront buyers
* demo.catalog.<shop>@example.invalid – one seller per seeded shop (existing seed users get a password)
"""

import os

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from backend.app.database import get_session_factory
from backend.commerce.accounts.authentication import hash_password
from backend.commerce.accounts.models import User

DEFAULT_PASSWORD = "emarket-demo-2026"
ACCOUNTS = (
    ("admin@example.com", "Demo Admin", "admin"),
    ("buyer@example.com", "Demo Buyer", "buyer"),
    ("buyer2@example.com", "Second Buyer", "buyer"),
)


def main() -> None:
    password_hash = hash_password(os.environ.get("EMARKET_DEMO_PASSWORD", DEFAULT_PASSWORD))
    with get_session_factory(os.environ["DATABASE_URL"]).begin() as session:
        for email, name, role in ACCOUNTS:
            session.execute(insert(User).values(email=email, full_name=name, role=role, password_hash=password_hash)
                            .on_conflict_do_update(index_elements=[User.email],
                                                   set_={"password_hash": password_hash, "role": role}))
        sellers = session.scalars(select(User).where(User.role == "seller",
                                                     User.email.like("demo.catalog.%@example.invalid"))).all()
        for seller in sellers:
            seller.password_hash = password_hash
        print("Demo accounts ready:")
        for email, _, role in ACCOUNTS:
            print(f"  {role:<6} {email}")
        for seller in sellers:
            print(f"  seller {seller.email}")


if __name__ == "__main__":
    main()
