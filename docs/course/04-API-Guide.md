# E-Market API – Quickstart và hướng dẫn tích hợp

Dành cho developer muốn dùng E-Market API (frontend, app di động, đối tác). Hợp đồng đầy đủ:
[openapi.yaml](../e-market/openapi.yaml), Swagger UI tại `http://127.0.0.1:8000/docs`, ReDoc tại `/redoc`.

## 1. Chạy thử trong 5 phút

```sh
cp .env.example .env                       # đặt EMARKET_JWT_SIGNING_KEY ngẫu nhiên
docker compose up -d                       # PostgreSQL + RabbitMQ (migration tự chạy lần đầu)
uv sync --locked
uv run --locked --env-file .env python -m scripts.reset_demo --yes          # schema + 3.000 sản phẩm + tài khoản demo
uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
uv run --locked --env-file .env uvicorn backend.discovery.search.main:app --port 8001 &
uv run --locked --env-file .env uvicorn backend.app.main:app --port 8000
```

Tài khoản demo (mật khẩu `EMARKET_DEMO_PASSWORD`, mặc định `emarket-demo-2026`, chỉ dùng cục bộ):
`admin@example.com`, `buyer@example.com`, `buyer2@example.com`, `demo.catalog.dien-tu@example.invalid` (seller).

Request đầu tiên – không cần xác thực:

```sh
curl -s 'http://127.0.0.1:8000/api/v2/products?limit=2&fields=name,price'
```

```json
{"data":[{"id":"1","name":"…","price":{"amount":249000,"currency":"VND"}}, …],
 "page":{"limit":2,"next_cursor":"cDoy"}}
```

## 2. Xác thực

| Bước | Request | Ghi chú |
|---|---|---|
| Đăng nhập | `POST /api/v1/auth/sessions` `{"email","password"}` → `201` | Body có `access_token` (JWT, 15 phút) và `user.role`; cookie `HttpOnly` chứa refresh token |
| Gọi API | `Authorization: Bearer <access_token>` | |
| Làm mới | `POST /api/v1/auth/tokens` (gửi kèm cookie) | Xoay vòng refresh token; token cũ bị vô hiệu |
| Đăng xuất | `DELETE /api/v1/auth/sessions/current` | Session bị thu hồi, access token cũ không còn dùng được |

**Quy tắc bắt buộc cho request thay đổi dữ liệu ở vùng riêng tư** (cart, checkout, orders, reviews,
seller center, admin, tài khoản): gửi header `Origin` trùng với `EMARKET_APP_ORIGIN` (chống CSRF vì refresh
token nằm trong cookie). Thiếu hoặc sai → `403 Request origin is not allowed`.

Vai trò: `buyer` (mua hàng, đánh giá), `seller` (chỉ các shop mình là thành viên), `admin`.
Admin đầu tiên tạo bằng lệnh `python -m scripts.create_staff_account --role admin …`; sau đó admin tạo
nhân sự qua `POST /api/v1/admin/users`.

## 3. Quy ước chung

| Chủ đề | Quy ước |
|---|---|
| Id | Chuỗi số thập phân (`"12"`) |
| Tiền | v1: chuỗi VND nguyên (`"249000"`); v2: `{"amount": 249000, "currency": "VND"}` |
| Thời gian | ISO 8601 có múi giờ |
| Lỗi | `{"detail": "...", "code": "..."}`; 422 validation trả mảng vị trí lỗi |
| Phân trang | v1 catalog/search: `offset`/`next_offset`; danh sách riêng tư: `before_*_id`/`next_before_*_id`; v2: `after`/`next_cursor` |
| Truy vết | Gửi `X-Request-ID` (8–64 ký tự `[A-Za-z0-9._-]`) hoặc server tự sinh; luôn có trong response |
| Giới hạn tần suất | Đăng nhập/đăng ký 10 lần/phút/địa chỉ; báo cáo 20/phút; trợ lý 30/phút → `429` + `Retry-After` |
| Cache | Response riêng tư có `Cache-Control: no-store` |

### Mã lỗi nghiệp vụ thường gặp

| HTTP | `code` | Ý nghĩa |
|---|---|---|
| 409 | `price_changed` | Giá đã đổi; xác nhận lại với giá trong body |
| 409 | `items_unavailable` | Hết hàng/không đủ tồn kho |
| 409 | `confirmation_key_conflict` | Khóa idempotency dùng cho nội dung khác |
| 409 | `order_not_cancellable` / `order_not_dispatchable` / `order_not_shipping` | Sai trạng thái đơn |
| 409 | `review_not_allowed` / `review_exists` | Chưa giao xong / đã đánh giá |
| 409 | `listing_under_moderation` | Sản phẩm bị admin rút, seller không sửa được |
| 412 | `version_mismatch` | `If-Match` không khớp phiên bản hiện tại |
| 422 | `unknown_category` | Slug danh mục không tồn tại |

## 4. Ví dụ request/response

**Tìm kiếm có lọc**

```http
GET /api/v1/search?q=tai%20nghe%20bluetooth&max_price_vnd=500000&min_rating=4
```
```json
{"items":[{"id":"2027","name":"…Headphones…","brand":"Perytong","category_slug":"thiet-bi-am-thanh",
  "shop":{"name":"Demo Electronics Shop","province_code":"01"},"unit_price_vnd":"500000",
  "in_stock":true,"primary_image_url":"https://…"}],"next_offset":null}
```

**Trợ lý mua sắm**

```http
POST /api/v1/assistant/replies
Content-Type: application/json

{"messages":[{"role":"user","content":"Tôi cần tai nghe bluetooth dưới 500k"}]}
```
```json
{"message":"Here are 5 in-stock listings for “headphones bluetooth” at or under 500,000 VND.",
 "needs_clarification":false,"query":"headphones bluetooth","max_price_vnd":"500000",
 "suggestions":[{"product":{"id":"2027", "…": "…"},
   "reasons":["Listing mentions “headphones”, “bluetooth”.","Category: Audio Equipment. Brand: Perytong.",
              "Price 500,000 VND, within your 500,000 VND limit.","25 in stock from Demo Electronics Shop (01)."]}],
 "interpreter":"rules"}
```
Nếu ngân sách mơ hồ ("2 cái mũ, 200k tổng") API trả `needs_clarification: true` và câu hỏi; client gửi lại
toàn bộ hội thoại kèm câu trả lời.

**Seller cập nhật giá an toàn**

```http
GET /api/v1/shops/1/products/3001          → 200, ETag: "1"
PATCH /api/v1/shops/1/products/3001
If-Match: "1"
Origin: http://127.0.0.1:5173
Content-Type: application/json

{"unit_price_vnd":"320000"}                → 200, ETag: "2"
```
Gửi lại `If-Match: "1"` → `412 {"detail":"…","code":"version_mismatch"}`.

## 5. Workflow tích hợp mẫu: đặt hàng từ một app bên ngoài

1. `POST /auth/sessions` → lưu `access_token`.
2. `GET /api/v2/products?fields=name,price,availability` → hiển thị; `GET /api/v1/products/{id}` khi mở chi tiết.
3. `POST /cart/items {"product_id","quantity"}`; `GET /cart` để lấy giá hiện tại theo shop.
4. Sinh `confirmation_key = uuid4()` **một lần**, `POST /checkouts {confirmation_key, items:[{product_id, quantity, unit_price_vnd}]}`.
   - `201` → lưu `checkout_id`; mất kết nối → gửi lại y nguyên (nhận `200` + receipt gốc).
   - `409 price_changed` → hiển thị giá mới, người dùng xác nhận → khóa **mới**.
5. Theo dõi `GET /orders/{order_id}` (paid → shipping → completed) và cho phép `POST /orders/{id}/cancel` khi còn `paid`.
6. Khi `completed`: `POST /reviews {order_id, product_id, rating, body}`.

Toàn bộ workflow (kèm seller và admin) có sẵn trong [Postman collection](../postman/E-Market.postman_collection.json):

```sh
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/E-Market.local.postman_environment.json
```
