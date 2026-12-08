# Resource model, domain model và kiến trúc

## 1. Resource model

Tài nguyên được đặt tên bằng **danh từ số nhiều**, định danh bằng **id thập phân dạng chuỗi** (tránh mất
chính xác của số 64-bit trong JavaScript), lồng nhau tối đa một cấp khi tài nguyên con chỉ có nghĩa trong
tài nguyên cha (`/shops/{shop_id}/orders`). Hành động không phải CRUD dùng **custom method** dạng động từ
sau tài nguyên (`/orders/{id}/cancel`, `/dispatch`, `/deliver`, `/withdraw`, `/resolve`).

```mermaid
flowchart LR
    subgraph Public
      C[categories] --> P[products]
      P --> R[products/{id}/reviews]
      P --> SIM[products/{id}/similar]
      S[search] -.ranks.-> P
      A[assistant/replies] -.suggests.-> P
    end
    subgraph Buyer["Buyer (role buyer)"]
      U[users/me] --> CART[cart] --> CI[cart/items/{product_id}]
      CART -.POST.-> CO[checkouts] --> O[orders]
      O --> OR[orders/{id}/reviews]
      RV[reviews] --> RR[reviews/{id}/reports]
      P --> PR[products/{id}/reports]
    end
    subgraph Seller["Seller (role seller + shop member)"]
      MS[users/me/shops] --> SH[shops/{shop_id}]
      SH --> SO[shops/{id}/orders] --> SOX["…/dispatch · …/deliver"]
      SH --> SP[shops/{id}/products] --> SPW["…/withdraw"]
    end
    subgraph Admin["Admin (role admin)"]
      AC[admin/categories]
      AU[admin/users]
      AS[admin/shops] --> AM["admin/shops/{id}/members/{user_id}"]
      ARR[admin/review-reports] --> RES["…/resolve"]
      APR[admin/product-reports] --> RES2["…/resolve"]
      AST[admin/system/status]
    end
```

| Resource | Định danh | Quan hệ chính | Thao tác |
|---|---|---|---|
| Category | `id`, `slug` (công khai) | cây cha–con | GET (public), POST/PATCH (admin) |
| Product (listing) | `id` | thuộc 1 shop, 1 category | GET public v1/v2; seller CRUD + withdraw |
| Cart / cart item | cart = của người dùng hiện tại; item theo `product_id` | 1 buyer – n item | GET, POST, PATCH, DELETE |
| Checkout | `id`, `confirmation_key` (idempotency) | sinh n shop order + 1 payment | POST, GET receipt |
| Shop order | `id` | thuộc checkout + shop; n order item | buyer GET/cancel; seller dispatch/deliver |
| Review | `id`; duy nhất theo order item | thuộc order item | POST, PATCH, DELETE (mềm) |
| Review/Product report | `id`; duy nhất theo (đối tượng, người báo cáo) | thuộc review/product | POST; admin resolve |
| Shop membership | (`shop_id`, `user_id`) | association resource | PUT/DELETE idempotent |

## 2. Domain model / ERD

ERD đầy đủ: [Database-ERD.mmd](../e-market/Database-ERD.mmd) và [ERD.dbml](../e-market/ERD.dbml)
(mở bằng dbdiagram.io). Migration: `database/migrations/001…011`. Migration 011 thêm `audit_events`,
`reviews`, `review_reports`, `product_reports`, `products.moderated_at` và các index cho seller center.

### Khác biệt giữa resource model và database schema

| Resource (API) | Database | Lý do khác |
|---|---|---|
| `Product` trả về `in_stock`, `shop{name, province_code}`, `rating_average` | `products` + `inventories` + `product_images` + `shops` + aggregate từ `reviews` | Ẩn cấu trúc lưu trữ, tránh nhiều request |
| `price` v2 là `{amount, currency}` | `unit_price_vnd BIGINT` | Hợp đồng sẵn sàng cho đa tiền tệ |
| `Cart` nhóm theo shop | bảng phẳng `cart_items` | Trình bày theo nhu cầu người mua |
| `Checkout receipt` | `checkouts`, `shop_orders`, `payments`, `payment_allocations`, `order_items` | Một tài nguyên tổng hợp, ghi trong một transaction |
| `author_name` = "Nguyen V." | `users.full_name` | Bảo vệ dữ liệu cá nhân |
| `ETag: "version"` | cột `version` | Optimistic concurrency |
| Không có resource | `outbox_events`, `processed_events`, embeddings, popularity | Dữ liệu nội bộ của pipeline bất đồng bộ |

## 3. Kiến trúc

```mermaid
flowchart LR
    Browser["React SPA<br/>storefront · seller center · admin"] -->|/api/v1, /api/v2| API
    subgraph API["FastAPI application :8000"]
      MW["Middleware: request id, metrics, security headers,<br/>Origin guard, rate limit"] --> MOD
      MOD["Modules: accounts · catalog · cart · orders · sellers ·<br/>reviews · admin · discovery (search, popular, recommended, assistant)"]
    end
    API -->|SQLAlchemy, transaction + outbox| PG[("PostgreSQL 17")]
    API -->|HTTP nội bộ: rank, embed| SS["Search service :8001<br/>BM25 + MiniLM (ONNX)"]
    SS --> PG
    PG -->|outbox_events| Relay["Outbox relay"] --> MQ[["RabbitMQ<br/>topic exchange discovery.events"]]
    MQ --> HW["Homepage worker<br/>popularity, profiles"]
    MQ --> SW["Search worker<br/>index, embeddings"]
    MQ --> PW["Product-page worker<br/>image embeddings"]
    HW & SW & PW --> PG
    API -. tùy chọn .-> Claude["Claude API<br/>(assistant interpreter)"]
```

**Tổ chức code** (mỗi module có `routes.py` → `service.py` → `queries.py`/`models.py`, schema Pydantic riêng):

| Lớp | Trách nhiệm | Ví dụ |
|---|---|---|
| `routes.py` | HTTP: path, status code, header (ETag, Location), phụ thuộc xác thực | `sellers/routes.py` |
| `schemas.py` | Hợp đồng request/response, validation | `ProductPatch` (JSON Merge Patch) |
| `service.py` | Nghiệp vụ, transaction, phân quyền theo đối tượng | `sellers/service.py::dispatch_order` |
| `queries.py`, `models.py` | Truy cập dữ liệu | `catalog/queries.py` |
| `backend/app/*` | Hạ tầng dùng chung: lỗi, rate limit, quan sát | `errors.py`, `observability.py` |
| `backend/messaging` | Outbox relay, topology RabbitMQ | `relay.py` |

**Quyết định và trade-off chính**

- *Modular monolith + một search service tách riêng.* Commerce cần transaction ACID trên nhiều bảng (checkout),
  nên giữ chung một process và database. Search tách vì nạp model ONNX nặng (RAM, thời gian khởi động) và có
  thể scale độc lập. Đổi lại: thêm một lời gọi HTTP nội bộ, xử lý timeout → fallback keyword.
- *Transactional outbox thay vì publish trực tiếp.* Sự kiện chỉ tồn tại nếu transaction commit; RabbitMQ
  ngừng thì nghiệp vụ vẫn chạy. Đổi lại: độ trễ cập nhật discovery (eventual consistency).
- *Stateless JWT ngắn hạn (15 phút) + refresh cookie có thể thu hồi.* Không cần tra DB ở mỗi request đọc
  token, nhưng vẫn kiểm tra session còn hiệu lực để đăng xuất có hiệu lực ngay.
- *Trợ lý mua sắm stateless.* Client gửi lại lịch sử hội thoại; server không lưu, dễ scale và không giữ dữ
  liệu cá nhân. Đổi lại: request lớn hơn (giới hạn 12 lượt × 1000 ký tự).
