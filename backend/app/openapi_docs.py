"""Descriptions and request/response examples for the published OpenAPI document.

Route handlers stay focused on behaviour; this module only enriches the generated schema. The example
payloads were captured from the running demo stack (see docs/course/05-Test-Report.md) and trimmed.
``add_examples`` never overwrites a description or example that a route already declares.
"""

from collections.abc import Callable
from copy import deepcopy
from typing import Any

JSON = "application/json"

_SHOP = {"name": "Demo Bookshop", "province_code": "01"}
_BOOK = {
    "id": "1", "name": "You're Not the Boss of Me: Brat-proofing Your Four- to Twelve-Year-Old Child", "brand": None,
    "category_slug": "sach", "shop": _SHOP, "unit_price_vnd": "300000", "in_stock": True,
    "primary_image_url": "https://m.media-amazon.com/images/I/41orvawpM8L.jpg",
}
_HEADPHONES = {
    "id": "822", "name": "Billbord Bluetooth Wireless Over-Ear Headphones - Black", "brand": "Billboard",
    "category_slug": "thiet-bi-am-thanh", "shop": {"name": "Demo Electronics Shop", "province_code": "01"},
    "unit_price_vnd": "646000", "in_stock": True, "primary_image_url": "https://m.media-amazon.com/images/I/41SsDGsr-tL.jpg",
}
_USER = {"id": "6", "email": "buyer@example.com", "full_name": "Demo Buyer", "role": "buyer", "google_linked": False}
_SESSION = {"access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6ImVtYXJrZXQtYWNjZXNzK2p3dCJ9.<payload>.<signature>",
            "token_type": "Bearer", "expires_in": 900, "user": _USER}
_CART_LINE = {
    "product_id": "1", "name": _BOOK["name"], "primary_image_url": _BOOK["primary_image_url"], "quantity": 1,
    "available_quantity": 25, "availability": "available", "unit_price_vnd": "300000", "line_total_vnd": "300000",
}
_CART = {"groups": [{"shop": {**_SHOP, "id": "4"}, "items": [_CART_LINE], "subtotal_vnd": "300000"}],
         "subtotal_vnd": "300000"}
_CONFIRMATION_KEY = "826a74e3-6041-473e-98ec-810432345f47"
_CHECKOUT_REQUEST = {"confirmation_key": _CONFIRMATION_KEY,
                     "items": [{"product_id": "1", "quantity": 1, "unit_price_vnd": "300000"}]}
_RECEIPT_ITEM = {"product_id": "1", "purchased_name": _BOOK["name"], "unit_price_vnd": "300000", "quantity": 1,
                 "line_total_vnd": "300000"}
_RECEIPT = {
    "checkout_id": "4", "confirmed_at": "2026-12-08T15:52:42.062035Z",
    "payment": {"amount_vnd": "300000", "paid_at": "2026-12-08T15:52:42.062035Z"},
    "orders": [{"shop_order_id": "4", "shop_id": "4", "allocation_vnd": "300000", "items": [_RECEIPT_ITEM]}],
}
_BUYER_ORDER = {"order_id": "4", "checkout_id": "4", "shop": {**_SHOP, "id": "4"}, "status": "paid",
                "placed_at": "2026-12-08T15:52:42.062035Z", "allocation": {"amount_vnd": "300000", "reversed_at": None}}
_SELLER_ORDER = {"order_id": "4", "checkout_id": "4", "status": "paid", "buyer_name": "Demo Buyer",
                 "placed_at": "2026-12-08T15:52:42.062035Z", "total_vnd": "300000", "item_count": 1}


def _seller_detail(status: str, dispatched: str | None, delivered: str | None) -> dict:
    return {**_SELLER_ORDER, "status": status, "dispatched_at": dispatched, "delivered_at": delivered,
            "cancelled_at": None, "items": [_RECEIPT_ITEM]}


_SHOP_PRODUCT = {
    "id": "1", "shop_id": "4", "name": _BOOK["name"], "brand": None,
    "description": "From the Back Cover: \"Save me! My child is acting like a brat!\" ...", "category_slug": "sach",
    "unit_price_vnd": "300000", "stock_quantity": 23, "status": "active", "moderated": False,
    "image_urls": [_BOOK["primary_image_url"]], "version": 1,
}
_REVIEW = {"id": "5", "order_id": "4", "product_id": "1", "rating": 5, "body": "Giao nhanh, sách đóng gói cẩn thận.",
           "status": "published", "created_at": "2026-12-08T15:52:42.501337Z",
           "updated_at": "2026-12-08T15:52:42.501337Z"}


def _ex(value: Any, summary: str) -> dict:
    return {"summary": summary, "value": value}


def _error(detail: str, code: str | None = None, **extra: Any) -> dict:
    body: dict[str, Any] = {"detail": detail}
    if code:
        body["code"] = code
    return {**body, **extra}


# operationId -> description, request examples, and response examples keyed by status code.
OPERATIONS: dict[str, dict[str, Any]] = {
    # ---------------------------------------------------------------- accounts
    "registerBuyer": {
        "description": "Create a buyer account and sign it in. Returns a 15-minute access token and sets the "
                       "HttpOnly refresh cookie. Seller and admin accounts are created by an admin.",
        "request": {"new_buyer": _ex({"email": "new.buyer@example.com", "password": "a-long-passphrase",
                                      "full_name": "Nguyễn Văn A"}, "New buyer")},
        "responses": {
            "201": {"created": _ex({**_SESSION, "user": {**_USER, "id": "42", "email": "new.buyer@example.com",
                                                          "full_name": "Nguyễn Văn A"}}, "Account created")},
            "409": {"email_taken": _ex(_error("That email address is already registered"), "Email already registered")},
            "422": {"invalid": _ex({"detail": "Check your account details",
                                    "errors": [{"field": "password", "code": "invalid"}]}, "Password too short")},
        },
    },
    "signInWithPassword": {
        "description": "Exchange email and password for an access token (Bearer, 900 s) and a rotating refresh "
                       "cookie. Limited to 10 attempts per minute per client.",
        "request": {"buyer": _ex({"email": "buyer@example.com", "password": "emarket-demo-2026"}, "Demo buyer")},
        "responses": {
            "201": {"signed_in": _ex(_SESSION, "Signed in")},
            "401": {"wrong_password": _ex(_error("Email or password is incorrect"), "Wrong email or password")},
            "429": {"too_many": _ex(_error("Too many attempts. Try again shortly."), "Rate limit reached")},
        },
    },
    "refreshSession": {
        "description": "Rotate the refresh cookie and issue a new access token. The old refresh token stops working.",
        "responses": {"200": {"refreshed": _ex(_SESSION, "New access token")}},
    },
    "getMyProfile": {
        "description": "The signed-in user's profile, for any role.",
        "responses": {"200": {"buyer": _ex(_USER, "Buyer profile")}},
    },
    "changePassword": {
        "description": "Change the password after checking the current one. Other sessions are signed out and a "
                       "new session is returned.",
        "request": {"change": _ex({"current_password": "emarket-demo-2026", "new_password": "another-long-passphrase"},
                                  "Change password")},
        "responses": {"200": {"changed": _ex(_SESSION, "New session")},
                      "403": {"wrong_current": _ex(_error("Current password is incorrect"), "Wrong current password")}},
    },
    "signOut": {"description": "Revoke the refresh session and clear its cookie. Safe to repeat."},
    "startGoogleChallenge": {
        "description": "Start Google sign-in or account linking: returns a one-time nonce for the Google ID token "
                       "and sets a short-lived challenge cookie.",
    },
    "signInWithGoogle": {"description": "Sign in with a Google ID token after the account was linked."},
    "linkGoogleIdentity": {"description": "Link a verified Google identity to the signed-in buyer."},
    # ---------------------------------------------------------------- catalog
    "listCategories": {
        "description": "Category tree as a flat list; `parent_slug` is null for top-level categories.",
        "responses": {"200": {"categories": _ex({"items": [
            {"slug": "dien-tu", "name": "Electronics", "parent_slug": None},
            {"slug": "thiet-bi-am-thanh", "name": "Audio Equipment", "parent_slug": "dien-tu"},
        ]}, "Categories")}},
    },
    "listProducts": {
        "responses": {
            "200": {"page": _ex({"items": [_BOOK], "next_offset": 1}, "First page (limit=1)")},
            "404": {"unknown_category": _ex(_error("Category not found"), "Unknown category slug")},
        },
    },
    "getProduct": {
        "responses": {"404": {"missing": _ex(_error("Product not found"), "Unknown product")}},
    },
    "listProductsV2": {
        "description": "Catalog v2: opaque cursor paging (`after`, `page.next_cursor`), structured price "
                       "`{amount, currency}`, and an optional field mask `fields=id,name,price`.",
        "responses": {
            "200": {"field_mask": _ex({"data": [{"id": "1", "name": _BOOK["name"],
                                                 "price": {"amount": 300000, "currency": "VND"}}],
                                       "page": {"limit": 1, "next_cursor": "cDox"}}, "fields=id,name,price")},
            "400": {"bad_cursor": _ex(_error("Invalid cursor"), "Tampered cursor")},
        },
    },
    "getProductV2": {"description": "Catalog v2 product detail; supports the same `fields` mask as the list."},
    # ---------------------------------------------------------------- search and discovery
    "searchProducts": {
        "description": "Hybrid search: BM25 keyword ranking and MiniLM semantic ranking merged with reciprocal "
                       "rank fusion. Filters (category, price, stock, rating) are applied before ranking. If the "
                       "semantic model is slow the results fall back to keyword ranking; if the search service is "
                       "unreachable the API returns 503.",
        "responses": {
            "200": {"results": _ex({"items": [_HEADPHONES], "next_offset": 1}, "q=tai nghe bluetooth&limit=1")},
            "503": {"unavailable": _ex(_error("Search temporarily unavailable"), "Search service down")},
        },
    },
    "listPopularProducts": {
        "description": "Popular listings, re-ranked every 5 minutes from unique viewers (x1), cart adds (x3), and "
                       "paid orders (x10), with a 7-day half-life. The cursor is bound to one ranking "
                       "snapshot; when that snapshot expires the API returns 409 and the client reloads page one.",
        "responses": {"200": {"page": _ex({"items": [_BOOK], "next_cursor": "eyJnZW5lcmF0aW9uIjoxOX0",
                                           "ranking_at": "2026-12-08T15:50:00Z"}, "First page")}},
    },
    "listRecommendedProducts": {
        "description": "Personalized listings for the signed-in buyer, ranked by similarity to an interest vector "
                       "built from views, cart, orders, and searches (14-day half-life). Buyers without history "
                       "get `mode: catalog`.",
        "responses": {"200": {"personalized": _ex({"items": [_HEADPHONES], "next_offset": 1, "mode": "personalized"},
                                                  "Buyer with history")}},
    },
    "recordSearchSubmission": {
        "request": {"submit": _ex({"submission_id": "5f0c2a9e-3b7d-4c1e-9a55-2d8f6b1e7c40", "query": "tai nghe"},
                                  "Submitted query")},
        "responses": {"422": {"missing": _ex({"detail": [{"loc": ["body", "query"], "msg": "Field required",
                                                          "type": "missing"}]}, "Query missing")}},
    },
    "replyShoppingAssistant": {
        "responses": {"422": {"missing": _ex({"detail": [{"type": "missing", "loc": ["body", "messages"],
                                                          "msg": "Field required", "input": {}}]}, "No messages")}},
    },
    "recordProductView": {
        "responses": {"429": {"too_many": _ex(_error("Too many product views"), "View rate limit reached")}},
    },
    "listSimilarProducts": {
        "description": "Listings similar to a product: text similarity (MiniLM, weight 0.7) fused with image "
                       "similarity (CLIP, weight 0.3).",
    },
    # ---------------------------------------------------------------- cart
    "getBuyerCart": {
        "description": "The buyer's cart grouped by shop, with current price and availability for every line.",
        "responses": {"200": {"cart": _ex(_CART, "One shop, one line")}},
    },
    "addBuyerCartItem": {
        "description": "Add a quantity of a product. Adding a product already in the cart increases its quantity. "
                       "Returns the whole cart.",
        "request": {"add": _ex({"product_id": "1", "quantity": 1}, "Add one copy")},
        "responses": {
            "200": {"cart": _ex(_CART, "Updated cart")},
            "409": {"insufficient_stock": _ex(_error("Only 25 in stock. Check the quantity in your cart.",
                                                     "insufficient_stock"), "More than the stock")},
            "422": {"invalid": _ex({"detail": [
                {"type": "greater_than_equal", "loc": ["body", "quantity"], "msg": "Input should be greater than or "
                 "equal to 1", "input": 0, "ctx": {"ge": 1}},
                {"type": "extra_forbidden", "loc": ["body", "note"], "msg": "Extra inputs are not permitted",
                 "input": "x"},
            ]}, "quantity 0 and an unknown field")},
        },
    },
    "updateBuyerCartItem": {
        "description": "Set the quantity of a cart line.",
        "request": {"set": _ex({"quantity": 2}, "Set quantity to 2")},
    },
    "removeBuyerCartItem": {"description": "Remove a line from the cart. Returns the updated cart; safe to repeat."},
    # ---------------------------------------------------------------- checkout and orders
    "confirmBuyerCheckout": {
        "description": "Buy the reviewed items in one transaction: lock stock, re-check prices, create one order "
                       "per shop, and record payment.\n\n"
                       "**Idempotency:** generate `confirmation_key` (UUID v4) once per confirmation and resend the "
                       "same key on retry. The first call returns 201; a retry with the same key and items returns "
                       "200 with the original receipt and creates nothing; the same key with different items "
                       "returns 409 `confirmation_key_conflict`.",
        "request": {"confirm": _ex(_CHECKOUT_REQUEST, "Confirm one item")},
        "responses": {
            "201": {"created": _ex(_RECEIPT, "First confirmation")},
            "200": {"replayed": _ex(_RECEIPT, "Retry with the same key: original receipt")},
            "409": {
                "price_changed": _ex(_error("Prices changed. Review the updated amounts and confirm again.",
                                            "price_changed", cart=_CART), "Price differs from the reviewed price"),
                "key_conflict": _ex(_error("This confirmation key was used for a different purchase.",
                                           "confirmation_key_conflict"), "Same key, different items"),
            },
        },
    },
    "getBuyerCheckoutReceipt": {
        "description": "Receipt of a confirmed checkout. Only the buyer who placed it can read it.",
        "responses": {"200": {"receipt": _ex(_RECEIPT, "Receipt")}},
    },
    "listBuyerOrders": {
        "description": "The buyer's shop orders, newest first. Page with `before_order_id` set to the previous "
                       "response's `next_before_order_id`.",
        "responses": {"200": {"page": _ex({"items": [_BUYER_ORDER], "next_before_order_id": "4"}, "One order")}},
    },
    "getBuyerOrder": {
        "description": "One shop order with its items and status timestamps. Orders of other buyers return 404.",
        "responses": {
            "200": {"paid": _ex({**_BUYER_ORDER, "dispatched_at": None, "delivered_at": None, "cancelled_at": None,
                                 "items": [_RECEIPT_ITEM]}, "Paid order")},
            "404": {"not_found": _ex(_error("Order not found"), "Missing, or another buyer's order")},
        },
    },
    "cancelBuyerOrder": {
        "description": "Custom method: cancel an order that has not been dispatched. Stock is restored and the "
                       "payment allocation reversed. Repeating the call returns the cancelled order.",
        "responses": {"409": {"not_cancellable": _ex(_error("This order can no longer be cancelled.",
                                                            "order_not_cancellable"), "Already dispatched")}},
    },
    # ---------------------------------------------------------------- reviews
    "createReview": {
        "description": "Review an item from one of your delivered orders. One review per item; edit it with "
                       "PATCH /reviews/{review_id}.",
        "request": {"review": _ex({"order_id": "4", "product_id": "1", "rating": 5,
                                   "body": "Giao nhanh, sách đóng gói cẩn thận."}, "Five stars")},
        "responses": {
            "201": {"created": _ex(_REVIEW, "Review published")},
            "409": {"exists": _ex(_error("You already reviewed this item. Edit your existing review instead.",
                                         "review_exists"), "Different review for the same item")},
            "422": {"rating": _ex({"detail": [{"type": "less_than_equal", "loc": ["body", "rating"],
                                               "msg": "Input should be less than or equal to 5", "input": 7,
                                               "ctx": {"le": 5}}]}, "rating 7")},
        },
    },
    "listOrderReviews": {"description": "Your reviews for the items of one order, to show which can still be reviewed."},
    "updateReview": {"description": "Partial update: send `rating`, `body`, or both.",
                     "request": {"edit": _ex({"rating": 4}, "Change the rating")}},
    "reportReview": {"description": "Report an abusive review to the moderators. A second report from the same buyer returns "
                                    "409 `already_reported`."},
    "reportProduct": {"description": "Report a listing that breaks the rules. A second report from the same buyer returns 409 "
                                     "`already_reported`."},
    # ---------------------------------------------------------------- seller center
    "listMyShops": {
        "description": "Shops the signed-in seller is a member of.",
        "responses": {"200": {"shops": _ex({"items": [{"id": "4", "slug": "demo-sach-va-van-phong-pham",
                                                       "name": "Demo Bookshop", "province_code": "01"}]}, "One shop")}},
    },
    "listShopOrders": {
        "responses": {
            "200": {"page": _ex({"items": [_SELLER_ORDER], "next_before_order_id": "4"}, "One paid order")},
            "403": {"not_seller": _ex(_error("Seller access required"), "Called with a buyer token")},
        },
    },
    "getShopOrder": {"description": "One order of the shop with items and status timestamps."},
    "dispatchShopOrder": {
        "responses": {"200": {"shipping": _ex(_seller_detail("shipping", "2026-12-08T15:52:42.409276Z", None),
                                              "Now shipping")}},
    },
    "deliverShopOrder": {
        "responses": {"200": {"completed": _ex(_seller_detail("completed", "2026-12-08T15:52:42.409276Z",
                                                              "2026-12-08T15:52:42.481683Z"), "Delivered")}},
    },
    "listShopProducts": {"description": "The shop's listings of every status, newest first, with stock. "
                                         "Filter with `status`."},
    "createShopProduct": {"description": "Create a listing in the shop. Returns the listing with `ETag` and "
                                         "`Location` headers."},
    "getShopProduct": {
        "description": "One listing for editing. The `ETag` header carries the version to send back in `If-Match`.",
        "responses": {"200": {"listing": _ex(_SHOP_PRODUCT, "ETag: \"1\"")}},
    },
    "updateShopProduct": {
        "request": {"restock": _ex({"stock_quantity": 23}, "Change stock only")},
        "responses": {
            "200": {"updated": _ex({**_SHOP_PRODUCT, "version": 2}, "ETag: \"2\"")},
            "412": {"stale": _ex(_error("The resource changed. Reload it and apply your edit again.",
                                        "version_mismatch"), "If-Match carries an old version")},
        },
    },
    # ---------------------------------------------------------------- admin
    "adminListCategories": {
        "description": "All categories with ids, versions, and product counts.",
        "responses": {"200": {"categories": _ex({"items": [
            {"id": "6", "slug": "thiet-bi-am-thanh", "name": "Audio Equipment", "parent_id": "1", "version": 1,
             "product_count": 202}]}, "One category")}},
    },
    "adminCreateCategory": {"description": "Create a category, optionally under a parent."},
    "adminListUsers": {"description": "Accounts, optionally filtered by `role`."},
    "adminListShops": {"description": "All shops."},
    "adminCreateShop": {"description": "Create a shop. Grant sellers access with PUT /admin/shops/{id}/members/{user_id}."},
    "adminListShopMembers": {"description": "Sellers who can manage the shop."},
    "adminRemoveShopMember": {"description": "Association resource: revoke a seller's access. Idempotent."},
    "adminListReviewReports": {"description": "Review reports, open first, optionally filtered by status."},
    "adminListProductReports": {"description": "Listing reports, open first, optionally filtered by status."},
    "adminSystemStatus": {
        "responses": {"200": {"status": _ex({
            "database": "ok", "outbox": {"pending": 0, "oldest_pending_age_seconds": None, "retried_pending": 0},
            "open_review_reports": 0, "open_product_reports": 0,
            "routes": [{"route": "GET /api/v1/cart", "requests": 3, "server_errors": 0, "client_errors": 0,
                        "mean_ms": 13.0, "p95_upper_bound_ms": 25}],
        }, "Healthy")}},
    },
    "getHealth": {"responses": {"200": {"ok": _ex({"status": "ok"}, "Serving")}}},
    "getReadiness": {"responses": {"200": {"ready": _ex({"status": "ready", "version": "1.3.0", "environment": "local"}, "Database reachable")}}},
}

def _validation_example(path: str, operation: dict) -> dict | None:
    """A real FastAPI 422 body for the first input the operation takes: path id, `limit`, or a body field."""
    params = operation.get("parameters", [])
    for param in params:
        if param.get("in") == "path" and param["schema"].get("pattern") == "^[1-9][0-9]{0,18}$":
            return {"detail": [{"type": "string_pattern_mismatch", "loc": ["path", param["name"]],
                                "msg": "String should match pattern '^[1-9][0-9]{0,18}$'", "input": "0",
                                "ctx": {"pattern": "^[1-9][0-9]{0,18}$"}}]}
    if any(param.get("in") == "query" and param["name"] == "limit" for param in params):
        return {"detail": [{"type": "int_parsing", "loc": ["query", "limit"], "msg": "Input should be a valid "
                            "integer, unable to parse string as an integer", "input": "abc"}]}
    if "requestBody" in operation:
        return {"detail": [{"type": "json_invalid", "loc": ["body", 1], "msg": "JSON decode error",
                            "input": {}, "ctx": {"error": "Expecting property name enclosed in double quotes"}}]}
    return None


_ACCOUNT_VALIDATION_EXAMPLE = {"detail": "Check your account details", "errors": [{"field": "email", "code": "invalid"}]}
_UNSAFE = {"post", "put", "patch", "delete"}


def _generic_errors(path: str, method: str, operation: dict, area: str | None, data_area: str,
                    account: bool) -> dict[str, dict]:
    """Errors produced by shared middleware and dependencies, with the exact messages they send."""
    errors: dict[str, dict] = {
        "401": {"unauthenticated": _ex(_error("Sign in to continue"), "Missing, invalid, or expired token")},
        "429": {"rate_limited": _ex(_error("Too many attempts. Try again shortly." if account
                                           else "Too many requests. Try again shortly."), "Rate limit reached")},
        "503": {"unavailable": _ex(_error(f"{data_area} temporarily unavailable"), "Dependency unavailable")},
    }
    if area:
        errors["500"] = {"failed": _ex(_error(f"{area} request failed"), "Unexpected error")}
    if area and method in _UNSAFE:
        errors["403"] = {"bad_origin": _ex(_error("Request origin is not allowed"), "Origin header missing or foreign")}
    elif path.startswith("/api/v1/admin"):
        errors["403"] = {"not_admin": _ex(_error("Admin access required"), "Token of another role")}
    elif path.startswith("/api/v1/shops") or path == "/api/v1/users/me/shops":
        errors["403"] = {"not_seller": _ex(_error("Seller access required"), "Token of another role")}
    validation = _ACCOUNT_VALIDATION_EXAMPLE if account else _validation_example(path, operation)
    if validation:
        errors["422"] = {"invalid": _ex(validation, "Invalid input")}
    return errors


def _set_examples(content: dict, examples: dict) -> None:
    media = content.get(JSON) or next(iter(content.values()), None)
    if media is not None and "example" not in media and "examples" not in media:
        media["examples"] = deepcopy(examples)


def add_examples(schema: dict, area_of: Callable[[str], str | None], search_paths: set[str]) -> dict:
    """Fill in missing descriptions and examples. Existing ones are kept."""
    for path, item in schema.get("paths", {}).items():
        for method, operation in item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            docs = OPERATIONS.get(operation.get("operationId", ""), {})
            if docs.get("description") and not operation.get("description"):
                operation["description"] = docs["description"]
            body = operation.get("requestBody", {}).get("content", {})
            if docs.get("request") and body:
                _set_examples(body, docs["request"])
            area = area_of(path)
            data_area = area or ("Search" if path in search_paths else "Catalog")
            account = "Accounts" in operation.get("tags", [])
            generic = _generic_errors(path, method, operation, area, data_area, account)
            for status, response in operation.get("responses", {}).items():
                examples = docs.get("responses", {}).get(status) or generic.get(status)
                if examples and response.get("content"):
                    _set_examples(response["content"], examples)
    return schema
