# Tuần 14 – Technical Evaluation (Giai đoạn 1): trả lời theo đề

**Nhóm 9 · E-Market · API 1.3.0 · 2026-12-08.** Mỗi mục dưới đây trả lời đúng một yêu cầu trong đề T14, kèm
bằng chứng (file, test, lệnh chạy). Mục **"Chưa đạt / còn thiếu"** ở cuối ghi rõ những gì chưa xong.

---

## A1. Hoàn thiện chức năng và API design

### Đã hoàn thành các endpoint MVP và luồng nghiệp vụ quan trọng chưa?

Có. OpenAPI hiện có **59 path / 67 operation** ([openapi.yaml](../e-market/openapi.yaml), Swagger tại
`http://127.0.0.1:8000/docs`), phục vụ ba vai trò:

| Vai trò | Luồng nghiệp vụ | Endpoint tiêu biểu |
|---|---|---|
| Khách / người mua | Xem danh mục, tìm kiếm lai, Popular, Recommended, sản phẩm tương tự, trợ lý mua sắm | `GET /products`, `GET /search`, `POST /assistant/replies` |
| Người mua | Đăng ký/đăng nhập, giỏ nhiều shop, checkout idempotent, lịch sử và hủy đơn, đánh giá, báo cáo vi phạm | `POST /auth/sessions`, `POST /cart/items`, `POST /checkouts`, `POST /orders/{id}/cancel`, `POST /reviews` |
| Người bán | Đơn của shop (lọc, cursor), giao hàng, quản lý sản phẩm (ETag) | `GET /shops/{id}/orders`, `POST /shops/{id}/orders/{oid}/dispatch`, `PATCH /shops/{id}/products/{pid}` |
| Quản trị | Cây danh mục, nhân sự, shop và thành viên, kiểm duyệt, trạng thái hệ thống | `POST /admin/categories`, `POST /admin/review-reports/{id}/resolve`, `GET /admin/system/status` |

### CRUD, quan hệ giữa resources và business rules có được kiểm tra không?

Có, bằng test tự động. Một số rule tiêu biểu và test chứng minh:

| Business rule | Kết quả khi vi phạm | Test |
|---|---|---|
| Không bán âm kho, hai người tranh đơn vị cuối | Một `201`, một `409 items_unavailable` | `test_buyer_checkout.py` |
| Giá đổi sau khi người mua xem | `409 price_changed` kèm giá mới | `test_buyer_checkout.py` |
| Chỉ hủy được đơn chưa giao cho vận chuyển, hủy thì hoàn kho | `409 order_not_cancellable` | `test_buyer_orders.py` |
| Seller chỉ thao tác đơn/sản phẩm của shop mình | `403` (không phải thành viên) / `404` (đơn shop khác) | `test_seller_center.py` |
| Chỉ đánh giá sản phẩm thuộc đơn **đã giao**, mỗi sản phẩm một lần | `409 review_not_allowed` / `review_exists` | `test_reviews_and_moderation.py` |
| Sản phẩm bị admin rút thì seller không sửa được | `409 listing_under_moderation` | `test_seller_center.py` |
| Cây danh mục không được có vòng lặp | `409 category_cycle` | `test_admin_console.py` |

Quan hệ resource được thể hiện qua URL lồng nhau có kiểm tra sở hữu (`/shops/{shop_id}/products/{id}`: sản
phẩm phải thuộc shop, người gọi phải là thành viên shop), và association resource
`/admin/shops/{id}/members/{user_id}` (PUT thêm, DELETE gỡ – idempotent).

### Pagination / filtering / validation; naming, HTTP semantics, status codes

- **Phân trang:** offset cho catalog/search v1 (`offset`, `next_offset`); cursor theo id cho danh sách riêng
  tư (`before_order_id`, `next_before_order_id`); cursor mờ cho v2 (`after`, `next_cursor`).
- **Lọc:** danh mục, khoảng giá, còn hàng, số sao tối thiểu (`min_rating`), trạng thái đơn, vai trò người dùng.
- **Validation:** Pydantic với `extra="forbid"` (trường lạ → `422`), giới hạn độ dài, id số dương có giới hạn
  trên, giá không âm, rating 1–5, `confirmation_key` phải là UUID.
- **Naming:** danh từ số nhiều, kebab-case, không động từ trong path; hành động chuyển trạng thái dùng custom
  method dạng `POST …/dispatch`, `/deliver`, `/cancel`, `/withdraw`, `/resolve` (theo slide B11–12), vì
  chúng không phải cập nhật trường tùy ý mà là chuyển trạng thái có điều kiện.
- **HTTP semantics và status code:**

| Tình huống | Mã |
|---|---|
| Tạo mới (kèm `Location`) | `201 Created` |
| Retry checkout cùng khóa | `200 OK` + receipt gốc |
| Xóa / đăng xuất | `204 No Content` |
| Thiếu hoặc sai token | `401` |
| Sai vai trò, sai shop, thiếu `Origin` hợp lệ | `403` |
| Tài nguyên không tồn tại **hoặc của người khác** (tránh lộ thông tin) | `404` |
| Vi phạm business rule | `409` + `code` |
| `If-Match` không khớp phiên bản | `412 version_mismatch` |
| Sai dữ liệu đầu vào | `422` |
| Vượt giới hạn tần suất | `429` + `Retry-After` |
| Model AI (MiniLM) bận hoặc lỗi → chỉ xếp hạng keyword | `200` (giảm chất lượng, không lỗi) |
| Cả search service không phản hồi | `503` thông báo chung, không lộ chi tiết nội bộ |

### Phân tích ít nhất một API design pattern có lý do kỹ thuật

**Pattern chính: Idempotency key cho checkout** (chi tiết: [03-API-Design-Patterns.md](03-API-Design-Patterns.md) §1).

- **Vấn đề:** `POST /checkouts` trừ kho, tạo đơn, ghi thanh toán. Khi mạng chập chờn, client không biết
  request đã thành công chưa. Gửi lại có thể khiến người mua **trả tiền hai lần**.
- **Giải pháp:** client sinh `confirmation_key` (UUID) một lần cho mỗi lần xác nhận và gửi lại đúng khóa đó
  khi retry. Server lưu khóa và dấu vân tay nội dung trong **cùng transaction** tạo đơn, có unique constraint
  (người mua + khóa).
- **Kết quả:** lần đầu `201`; retry cùng nội dung `200` với receipt gốc, không tạo đơn hay trừ kho thêm; cùng
  khóa nhưng khác nội dung `409 confirmation_key_conflict`; hai request đồng thời cùng khóa thì unique
  constraint chọn một bên thắng.
- **Vì sao chọn:** nghiệp vụ có hậu quả tiền bạc. Idempotency đặt ở **database** (unique constraint) chứ
  không chỉ ở code nên chịu được request đồng thời. Giữ ngữ nghĩa "tạo mới" của POST thay vì bắt client tự
  sinh id cho PUT.
- **Bằng chứng:** `tests/test_buyer_checkout.py` (replay tuần tự và đồng thời), request Postman *Retry with the
  same key returns the original receipt*.

Các pattern khác đã áp dụng: ETag/If-Match (optimistic concurrency), JSON Merge Patch, custom methods,
cursor pagination, field mask (v2), association resource, versioning và deprecation, transactional outbox
cùng idempotent consumer, lỗi thống nhất.

---

## A2. Chất lượng code và kiến trúc

### Tổ chức module / service / data access

Kiến trúc **modular monolith + một search service tách riêng + pipeline sự kiện**
([02-Resource-Model-Architecture.md](02-Resource-Model-Architecture.md) §3):

```
backend/
  app/          main.py (lắp router), errors.py, observability.py, rate_limit.py   ← hạ tầng dùng chung
  commerce/     accounts · catalog · cart · orders · sellers · reviews · admin       ← nghiệp vụ cần transaction
  discovery/    search (service :8001) · popular · recommended · homepage · similar_products · assistant
  messaging/    relay.py (outbox → RabbitMQ), định nghĩa sự kiện
```

Mỗi module chia lớp:

| Lớp | Trách nhiệm |
|---|---|
| `routes.py` | HTTP: path, status code, header (`ETag`, `Location`), phụ thuộc xác thực theo vai trò |
| `schemas.py` | Hợp đồng request/response và validation (Pydantic) |
| `service.py` | Nghiệp vụ, transaction, phân quyền theo đối tượng |
| `queries.py` / `models.py` | Truy cập dữ liệu (SQLAlchemy) |

**Hạn chế phụ thuộc không cần thiết:**

- Router không gọi thẳng database.
- Module discovery không import service của commerce. Nó nhận thay đổi qua sự kiện (outbox → RabbitMQ →
  worker).
- Search là process riêng, API chỉ gọi qua HTTP nội bộ có timeout.
- Ba worker (homepage, search, product page) độc lập với nhau.

### Chuẩn hóa error response, edge cases, logging

- **Lỗi thống nhất** (`backend/app/errors.py`):
  - Mọi lỗi trả về dạng `{"detail": "...", "code": "..."}`.
  - `code` là mã ổn định để client rẽ nhánh, ví dụ `price_changed`, `version_mismatch`.
  - Lỗi `422` giữ danh sách vị trí lỗi.
  - Bảng mã lỗi nằm trong [04-API-Guide.md](04-API-Guide.md) §3.
- **Edge case đã xử lý:**
  - Request đồng thời: checkout trùng khóa, tranh đơn vị cuối, hủy và dispatch cùng lúc.
  - Retry: dispatch/deliver idempotent, consumer sự kiện idempotent.
  - Dữ liệu lỗi: JSON hỏng, id quá lớn, cursor giả.
  - Model MiniLM bận (quá 0,25 s) hoặc lỗi: search tự rơi về xếp hạng keyword BM25. Cả search service
    chết: API trả `503` chung; trợ lý mua sắm vẫn gợi ý bằng cách đếm từ khớp.
  - RabbitMQ ngừng: nghiệp vụ vẫn chạy, sự kiện nằm chờ trong outbox.
- **Logging và quan sát** (`backend/app/observability.py`):
  - Mỗi request có `X-Request-ID` (nhận từ client hoặc tự sinh, luôn trả lại trong response).
  - Access log ghi `request_id`, method, **route template**, status, `duration_ms`. Không ghi query string để
    từ khóa tìm kiếm không lọt vào log.
  - Có RED metrics theo route và audit log cho thao tác của seller và admin.
  - Health/readiness, cùng trạng thái outbox trong admin console.

### Trade-offs và thay đổi quan trọng so với thiết kế ban đầu

| Quyết định | Được | Mất / chấp nhận |
|---|---|---|
| Modular monolith, chỉ tách search | Transaction ACID cho checkout, triển khai đơn giản | Không scale từng module riêng |
| Tách search service | Model ONNX nặng không làm chậm khởi động API, scale riêng | Thêm một lời gọi mạng nội bộ, phải xử lý timeout |
| Transactional outbox | Không mất sự kiện, broker ngừng thì nghiệp vụ vẫn chạy | Discovery cập nhật trễ vài giây (eventual consistency) |
| JWT 15 phút + refresh cookie thu hồi được | Đọc token không cần tra DB | Phải xoay vòng refresh và kiểm tra session |
| Trợ lý stateless | Dễ scale, không lưu hội thoại cá nhân | Request lớn hơn (tối đa 12 lượt) |

**Thay đổi so với thiết kế T12:**

1. Trợ lý dùng search lai thay vì engine Recommended, để khách chưa đăng nhập cũng dùng được.
2. Trợ lý mặc định chạy bằng bộ quy tắc offline; Claude API chỉ là tùy chọn, tránh phụ thuộc mạng và chi phí.
3. Security scheme đổi tên `BuyerAccessToken` → `AccessToken` vì token dùng chung cho cả ba vai trò.
4. Admin đầu tiên được tạo bằng lệnh terminal; không có endpoint tự nâng quyền.
5. Thêm ETag/If-Match cho sản phẩm sau khi phát hiện xung đột sửa giữa seller và admin.

---

## A3. Tài liệu và kiểm thử

### OpenAPI khớp implementation, có ví dụ request/response

- Spec **sinh tự động từ code** (`scripts.export_openapi`) và CI chạy `--check`, nên build fail nếu spec lệch
  code ([.github/workflows/ci.yml](../../.github/workflows/ci.yml)).
- **67/67 operation có mô tả và ví dụ** (316 ví dụ response, ví dụ request cho mọi body chính). Ví dụ được lấy
  từ response thật của hệ thống demo, gồm cả luồng checkout (201 lần đầu, 200 khi retry cùng khóa, 409
  `price_changed` / `confirmation_key_conflict`), 412 `version_mismatch` và các lỗi chung 401/403/422/429/503
  với đúng thông điệp server trả về. Mã: [backend/app/openapi_docs.py](../../backend/app/openapi_docs.py),
  chỉ làm giàu schema sinh ra, không đổi logic route.
- Mọi operation có `operationId` dạng camelCase (đã đổi các id tự sinh của nhóm Accounts, ví dụ
  `signInWithPassword`).
- Kiểm tra cấu trúc spec: OpenAPI 3.1.0, không có `$ref` hỏng, không trùng `operationId`, mọi operation khai
  báo response. Luồng đầy đủ có thêm trong [04-API-Guide.md](04-API-Guide.md) §4–5 và Postman collection.

### Unit tests và integration / API tests

| Loại | Ví dụ |
|---|---|
| Unit (logic thuần) | Hiểu ngân sách "500k", "1.5 triệu"; BM25; reciprocal rank fusion; cache vector truy vấn |
| Integration (PostgreSQL, RabbitMQ thật) | Checkout trong transaction, outbox → RabbitMQ, worker idempotent, khóa tồn kho đồng thời |
| API (FastAPI TestClient + Postman) | Toàn bộ luồng seller → buyer → review → moderation |

### Happy path, validation, unauthorized / forbidden, lỗi điển hình

| Nhóm | Ví dụ ca kiểm thử |
|---|---|
| Happy path | Mua hàng nhiều shop, giao hàng, đánh giá, kiểm duyệt |
| Validation `422` | Trường lạ, id quá lớn, giá âm, rating ngoài 1–5, field mask sai, cursor sai |
| `401` | Không có token, token giả, token của session đã đăng xuất |
| `403` | Buyer gọi API seller, seller sửa shop khác, thiếu `Origin` |
| `404` | Xem đơn của người khác |
| `409` / `412` | `price_changed`, `items_unavailable`, `review_exists`, `category_cycle`, `version_mismatch` |
| `429` | Đăng nhập quá 10 lần/phút |

### Số test, pass/fail, coverage, lỗi đã sửa

| Bộ | Kết quả | Bằng chứng |
|---|---|---|
| pytest backend | **136 pass / 0 fail / 0 skip** | [evidence/pytest-summary.txt](evidence/pytest-summary.txt), [pytest-junit.xml](evidence/pytest-junit.xml) |
| Coverage backend | **90%** (5.133 câu lệnh) | [evidence/coverage-summary.txt](evidence/coverage-summary.txt) |
| Postman / newman | **67 request, 131/131 assertion pass** | [evidence/newman-run.txt](evidence/newman-run.txt) |
| Frontend | `tsc` + `vite build` không lỗi | CI job `frontend` |

Phân bố theo module, phần chưa test và **7 lỗi phát hiện và đã sửa** (ví dụ dispatch vi phạm ràng buộc DB do
autoflush; v2 thiếu `currency`; trợ lý bị chặn 403 sai chỗ): [05-Test-Report.md](05-Test-Report.md) §2–4.

---

## A4. Môi trường chạy thử

- **Tái hiện được:** Docker Compose chạy PostgreSQL 17 và RabbitMQ 4.2. API, search, relay và worker chạy bằng
  `uv` theo `uv.lock` (phiên bản thư viện cố định). Frontend dùng Vite.
- **README** ([README.md](../../README.md)) có đủ các bước: cài đặt (uv, Node) → cấu hình `.env` →
  `docker compose up` → migration và seed (`scripts.reset_demo --yes`, 3.000 sản phẩm và tài khoản demo cho mọi
  vai trò) → dựng chỉ mục tìm kiếm → khởi động 6 tiến trình → chạy pytest, newman, locust.
- **Khôi phục dữ liệu mẫu:** `uv run --env-file .env python -m scripts.reset_demo --yes` (khoảng 1 phút).
  Nên chạy trước buổi demo, nhất là sau khi đã chạy Postman.
- **Phương án dự phòng:**

| Sự cố | Cách xử lý tại lớp |
|---|---|
| Model AI lỗi hoặc máy thiếu RAM | Search tự rơi về tìm kiếm keyword (BM25); tính năng vẫn chạy |
| Search service (cổng 8001) không chạy | Tìm kiếm trả `503`; duyệt danh mục, giỏ, checkout, trợ lý vẫn chạy. Khởi động lại search service |
| RabbitMQ ngừng | Mua hàng vẫn chạy; sự kiện chờ trong outbox, phát lại khi broker lên |
| Không có mạng | Không cần mạng: model đã cache sẵn, đăng nhập bằng email/mật khẩu demo, trợ lý chạy bộ quy tắc offline |
| Dữ liệu demo bị sửa hỏng | `scripts.reset_demo --yes` |
| Docker hoặc máy demo hỏng hoàn toàn | Trình bày bằng bằng chứng đã lưu: `docs/course/evidence/` (newman, pytest, coverage), ảnh chụp giao diện, Swagger tĩnh từ `openapi.yaml` |

---

## B. Sản phẩm bắt buộc phải nộp

| Sản phẩm | Trạng thái | Ở đâu |
|---|---|---|
| MVP hoàn chỉnh | ✅ | 67 operation, giao diện cho cả ba vai trò |
| Codebase tích hợp module, xử lý lỗi chính | ✅ | `backend/`, `frontend/`, `backend/app/errors.py` |
| OpenAPI và README | ✅ 67/67 operation có mô tả và ví dụ | `docs/e-market/openapi.yaml`, `/docs`, `README.md`, `04-API-Guide.md` |
| Unit/integration/API tests + test report | ✅ | `tests/`, `docs/postman/`, `05-Test-Report.md` |
| Môi trường demo ổn định, dữ liệu khôi phục được | ✅ | Docker Compose + `scripts.reset_demo` |
| Thuyết trình 7–10 slide | ⏳ Có dàn ý 9 slide | [Slides.md](Slides.md) mục T14 |

---

## C. Kịch bản demo

Mở `http://127.0.0.1:5173`; mật khẩu demo `emarket-demo-2026`.

1. **Use case hoàn chỉnh (khoảng 5 phút):**
   1. `buyer@example.com` tìm "tai nghe", thêm vào giỏ, rồi checkout.
   2. Người bán của shop đó (`demo.catalog.dien-tu@example.invalid`) mở Seller center và bấm **Dispatch**, rồi
      **Deliver**.
   3. Người mua viết đánh giá cho đơn đã giao.
   4. Người mua báo cáo một đánh giá; `admin@example.com` xử lý báo cáo trong Admin console → Reports.
2. **Design pattern thực sự đã triển khai:**
   - *Idempotency:* trong Swagger, gửi `POST /api/v1/checkouts` hai lần với cùng `confirmation_key`. Lần một
     trả `201`, lần hai trả `200` với cùng `checkout_id` và không có đơn mới. Đổi nội dung nhưng giữ khóa →
     `409 confirmation_key_conflict`.
   - *ETag:* mở cùng một sản phẩm trong hai tab Seller center, lưu tab 1, rồi lưu tab 2 → `412 version_mismatch`
     và giao diện tự nạp bản mới.
3. **Request thành công và request lỗi:**
   - Gọi `GET /api/v1/users/me` không có token → `401`.
   - Đăng nhập buyer rồi gọi `GET /api/v1/shops/1/orders` → `403`.
   - Xem đơn của buyer2 → `404`.
   - Tạo review có `rating: 7` → `422`.
4. **Chạy một phần test suite:**

   ```sh
   uv run --locked python -m pytest tests/test_buyer_checkout.py tests/test_seller_center.py -v
   ```

5. **Giảng viên chỉ định một endpoint bất kỳ.** Trả lời theo khung:
   1. Resource gì, vì sao dùng method này?
   2. Ai được gọi (vai trò và quyền sở hữu)?
   3. Validation gì?
   4. Những status code nào có thể trả về, kèm `code` lỗi?
   5. Business rule hoặc transaction bên trong (`service.py`)?
   6. Test nào chứng minh?

   Mở Swagger thử trực tiếp, rồi mở `routes.py` → `service.py` của module tương ứng.

---

## D. Điều kiện hoàn thành mốc

| Điều kiện | Tự đánh giá | Bằng chứng |
|---|---|---|
| MVP đáp ứng yêu cầu đã chốt, chạy lặp lại được | Đạt | `reset_demo` + 136 test pass; CI chạy lại từ database rỗng |
| API contract, code, tài liệu nhất quán | Đạt | Spec sinh từ code, CI `export_openapi --check`; README và API Guide cập nhật theo 1.3.0 |
| Luồng quan trọng có automated test kèm bằng chứng | Đạt | `evidence/pytest-*`, `evidence/newman-*` |
| Nhóm giải thích được kiến trúc, pattern, quyết định | Chuẩn bị | Mục A1–A2 ở trên, tài liệu 02 và 03 |

---

## E. Báo cáo tiến độ (theo đúng mẫu đề)

| Mục | Nội dung |
|---|---|
| **Việc đã làm** | Seller center, admin console, đánh giá và kiểm duyệt, trợ lý mua sắm, catalog v2, quan sát hệ thống, rate limit, audit, CI, Postman 131 assertion, 136 test (90% coverage), OpenAPI có ví dụ cho mọi operation, giao diện mới cho ba vai trò |
| **Việc chưa xong** | File slide; đo tải lại đúng điều kiện SLO (50 người dùng, máy đo riêng); tối ưu Recommended và preview; điền phân công và bằng chứng commit theo thành viên |
| **Vấn đề cần hỗ trợ** | Máy demo cần ≥ 8 GB RAM để chạy model; xin xác nhận được demo bằng Docker cục bộ thay vì cloud |
| **Kế hoạch tuần tới (T15)** | Load test và phân tích nút thắt, security review, vòng đời v1 → v2 (Deprecation/Sunset), API as a product, báo cáo cuối kỳ |
| **Thành viên chịu trách nhiệm** | Xem bảng phân công trong [Backlog.md](Backlog.md) – `[nhóm điền]` |

Nộp kèm: slide, link repository (nhánh/PR), `openapi.yaml` hoặc Swagger, file này cùng
[progress/T14.md](progress/T14.md), thư mục [evidence/](evidence/).

---

## Chưa đạt / còn thiếu (ghi trung thực)

1. **Hiệu năng chưa đạt SLO ở vài route:** search, preview và Recommended có p95 vượt 500 ms (Recommended
   1,1–1,5 s). Lần đo hiện có là 40 người dùng trên cùng máy chạy hệ thống, chưa đúng điều kiện 50 người dùng
   của SLO. Chi tiết và hướng xử lý: [06-Performance-Report.md](06-Performance-Report.md) §3, §5.
2. **Bằng chứng commit/PR theo từng thành viên:** phần 1.3.0 nằm trong ít commit trên nhánh `nguyentt`; bảng
   phân công trong [Backlog.md](Backlog.md) còn trống.
3. **Tìm kiếm ngữ nghĩa tiếng Việt yếu:** MiniLM huấn luyện chủ yếu bằng tiếng Anh; truy vấn tiếng Việt dựa
   chủ yếu vào BM25 bỏ dấu ([search-evaluation.md](../e-market/search-evaluation.md)).
4. **Slide:** mới có dàn ý 9 slide trong [Slides.md](Slides.md), chưa có file trình chiếu.
5. **Chưa có validator OpenAPI độc lập trong CI:** CI kiểm tra spec khớp code; tính hợp lệ cấu trúc mới kiểm
   bằng script nội bộ. Có thể chạy thêm
   `uvx --from openapi-spec-validator openapi-spec-validator docs/e-market/openapi.yaml`.
