"""Bootstrap a seller or admin account from the terminal.

The first admin cannot be created through the API (only admins create staff), so operators run:

    uv run --locked --env-file .env python -m scripts.create_staff_account --role admin \
        --email admin@example.com --name "Marketplace Admin"

The password is read from EMARKET_STAFF_PASSWORD or prompted without echo. It never appears in
shell history or logs. Use --shop <slug> (repeatable) to grant a seller access to shops.
"""

import argparse
import getpass
import os
import sys

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from backend.app.database import get_session_factory
from backend.commerce.accounts.schemas import normalize_email, normalize_full_name
from backend.commerce.accounts.service import create_staff_user
from backend.commerce.catalog.models import Shop, ShopMember


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--role", choices=("seller", "admin"), required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--shop", action="append", default=[], help="Shop slug for a seller (repeatable)")
    args = parser.parse_args()
    if args.shop and args.role != "seller":
        parser.error("--shop applies to sellers only")

    password = os.environ.get("EMARKET_STAFF_PASSWORD") or getpass.getpass("Initial password (12+ characters): ")
    if len(password) < 12:
        print("Choose a password with at least 12 characters.", file=sys.stderr)
        return 2
    email, name = normalize_email(args.email), normalize_full_name(args.name)
    with get_session_factory(os.environ["DATABASE_URL"]).begin() as session:
        shops = []
        for slug in args.shop:
            shop = session.scalar(select(Shop).where(Shop.slug == slug))
            if shop is None:
                print(f"Unknown shop slug: {slug}", file=sys.stderr)
                return 2
            shops.append(shop)
        try:
            user = create_staff_user(session, email, name, args.role, password)
        except HTTPException as error:
            print(error.detail, file=sys.stderr)
            return 1
        user_id = user.id
        for shop in shops:
            session.execute(insert(ShopMember).values(shop_id=shop.id, user_id=user_id).on_conflict_do_nothing())
    print(f"Created {args.role} {email} (id {user_id})" + (f" for shops {', '.join(args.shop)}" if shops else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
