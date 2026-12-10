# Test report

**Phiên bản:** API 1.4.0 · **Ngày chạy:** 2026-12-10 · **Môi trường:** Ubuntu, Python 3.12, PostgreSQL 17 và
RabbitMQ 4.2 (Docker Compose), database kiểm thử riêng `emarket_catalog_test`, vhost `emarket_test`.

## 1. Tổng hợp

| Bộ kiểm thử | Công cụ | Số ca | Kết quả | Bằng chứng |
|---|---|---|---|---|
| Unit + integration + API (backend) | pytest, FastAPI TestClient, PostgreSQL/RabbitMQ thật | **150** | **150 pass, 0 fail, 0 skip** (51,3 s) | [pytest-junit.xml](evidence/pytest-junit.xml), [pytest-summary.txt](evidence/pytest-summary.txt) |
| Độ phủ backend | pytest-cov | 5.451 câu lệnh | **90%** (545 chưa phủ) | [coverage-summary.txt](evidence/coverage-summary.txt) |
| End-to-end API (luồng nghiệp vụ + bảo mật) | Postman / newman | 67 request, **131 assertion** | **131 pass, 0 fail** | [newman-run.txt](evidence/newman-run.txt), [newman-junit.xml](evidence/newman-junit.xml) |
| Hợp đồng API | `scripts.export_openapi --check` | 2 spec | khớp code | CI |
| Frontend | `tsc --noEmit` + `vite build` | toàn bộ `frontend/src` | build thành công, 0 lỗi kiểu | CI job `frontend` |
| Hiệu năng | Locust | 2 cấu hình | xem [06-Performance-Report.md](06-Performance-Report.md) | `evidence/load/` |

Chạy lại:

```sh
export TEST_DATABASE_URL=postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket_catalog_test
export TEST_AMQP_URL=amqp://emarket:emarket_dev@127.0.0.1:5672/emarket_test
uv run --locked --with pytest-cov python -m pytest tests --cov=backend --cov-report=term --junitxml=pytest-junit.xml
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/E-Market.local.postman_environment.json
```

## 2. Phân bố test backend theo module

| File | Ca | Nội dung chính |
|---|---:|---|
| `test_catalog_api.py` | 18 | Danh mục, danh sách/chi tiết sản phẩm, phân trang, validation id, OpenAPI |
| `test_search_api.py` | 18 | Lọc, search service lỗi → `503` chung, preview, tách API công khai/nội bộ |
| `test_operations.py` | 14 | **Circuit breaker** (mở, fail-fast, half-open), rate limit search/preview/checkout, **ETag/304** và chính sách cache, metrics Prometheus, cảnh báo, probe phụ thuộc, log JSON, SIGTERM, **replay DLQ** (broker thật) |
| `test_buyer_accounts.py` | 10 | Đăng ký, đăng nhập, refresh xoay vòng, đăng xuất thu hồi, đổi mật khẩu, Google, rate limit |
| `test_buyer_checkout.py` | 9 | Receipt, đổi giá → 409, **idempotency, replay đồng thời, tranh đơn vị cuối**, rollback, sự kiện sau khi broker phục hồi |
| `test_buyer_orders.py` | 9 | Lịch sử, hủy đơn một lần, hoàn kho, truy cập chéo 404, Origin 403 |
| `test_interest_profiles.py` | 8 | Vector sở thích, trọng số theo thời gian, hủy đơn gỡ tín hiệu |
| `test_semantic_search.py` | 7 | Hybrid ranking, timeout encoder, fallback, **cache vector truy vấn** |
| `test_popular_api.py`, `test_popularity_events.py` | 6 + 5 | Xếp hạng phổ biến, sự kiện idempotent |
| `test_product_image_embeddings.py` | 6 | Job ảnh CLIP, retry |
| `test_buyer_cart.py` | 5 | Giỏ nhiều shop, số lượng, tồn kho |
| `test_seller_center.py` | 5 | Đơn theo shop, dispatch/deliver idempotent, **phân quyền shop (403/404)**, sản phẩm ETag/412, kiểm duyệt khóa sửa |
| `test_reviews_and_moderation.py` | 5 | Chỉ người mua đơn đã giao mới đánh giá, một lần, sửa/xóa, rating tổng hợp, lọc `min_rating`, báo cáo, admin xử lý |
| `test_api_lifecycle_and_security.py` | 5 | v2 cursor + field mask, header deprecation v1, request id, header bảo mật, readiness, lỗi JSON |
| `test_admin_console.py` | 4 | Danh mục (tạo/đổi tên/di chuyển, chống vòng lặp), nhân sự, shop & thành viên, system status |
| `test_search_events.py`, `test_search_hints.py`, `test_search_evaluation.py` | 4 + 2 + 3 | Worker tìm kiếm, gợi ý placeholder, đánh giá xếp hạng |
| `test_shopping_assistant.py` | 2 | Hiểu ngân sách VN/EN, hỏi lại khi mơ hồ, chỉ gợi ý hàng hợp lệ, lý do có căn cứ, validation |
| `test_recommended_api.py`, `test_similar_products_api.py`, `test_product_page_events.py` | 2 + 2 + 1 | Recommended, sản phẩm tương tự |

### Theo loại kiểm thử

| Loại | Ví dụ |
|---|---|
| Unit (logic thuần) | `RuleInterpreter` (ngân sách "500k", "1.5 triệu", câu hỏi làm rõ), BM25, reciprocal rank fusion, cache encoder |
| Integration (DB/broker thật) | Checkout trong transaction, outbox → RabbitMQ, worker idempotent, khóa hàng tồn đồng thời |
| API happy path | Toàn bộ luồng seller → buyer → review → moderation (pytest và Postman) |
| Validation | Trường lạ (`extra=forbid`), id quá lớn, giá âm, rating ngoài 1–5, field mask sai, cursor sai |
| Unauthorized / forbidden | 401 không token/token giả; 403 sai vai trò, sai shop, thiếu Origin; 404 tài nguyên của người khác |
| Lỗi nghiệp vụ | 409 `price_changed`, `items_unavailable`, `review_exists`, `order_not_shipping`, `listing_under_moderation`, `category_cycle`; 412 `version_mismatch` |
| Đồng thời | Hai checkout tranh đơn vị cuối; replay đồng thời cùng khóa; hủy và dispatch cùng lúc |

## 3. Phần chưa được kiểm thử (phân tích)

| Khu vực | Độ phủ | Lý do | Rủi ro / kế hoạch |
|---|---|---|---|
| Vòng lặp chính của worker (`*/worker.py`), relay | 0–49% | Là tiến trình chạy mãi, kết nối RabbitMQ thật; logic xử lý bên trong được test riêng | Trung bình – thêm test chạy worker một vòng với broker test |
| Tải ảnh và CLIP (`similar_products/images.py`) | ~54% | Cần mạng và model ảnh | Thấp – có retry và job trạng thái |
| `ClaudeInterpreter` | không chạy trong CI | Cần API key và SDK tùy chọn; nhánh fallback đã test | Thấp – mọi lỗi rơi về rules |
| Frontend | chỉ kiểm tra kiểu + build | Không thêm thư viện test (giữ nguyên stack) | Trung bình – luồng UI được kiểm tra thủ công; bổ sung Playwright khi cho phép |
| Google sign-in thật | mock | Cần client Google | Thấp |

## 4. Lỗi phát hiện và đã sửa trong quá trình kiểm thử

| # | Lỗi | Phát hiện bởi | Sửa |
|---|---|---|---|
| 1 | Dispatch vi phạm ràng buộc `shop_orders_dispatch_status` do autoflush khi đọc `clock_timestamp()` sau khi đã đổi trạng thái | `test_seller_center.py` | Lấy thời điểm trước, gán trạng thái và thời điểm cùng lúc |
| 2 | v2 thiếu `currency` vì `response_model_exclude_unset` bỏ giá trị mặc định | `test_api_lifecycle_and_security.py` | Gán `currency="VND"` tường minh |
| 3 | Trợ lý bị chặn 403 vì nằm trong vùng kiểm tra Origin dù là API công khai | `test_shopping_assistant.py` | Đưa ra khỏi vùng riêng tư, thêm `Cache-Control: no-store` |
| 4 | Trợ lý không gợi ý gì cho "waterproof hat" khi search service không chạy | `test_shopping_assistant.py` | Fallback xếp hạng theo số từ khớp, báo rõ đặc tính chưa xác nhận |
| 5 | Script tạo nhân sự có thể đọc đối tượng đã tách khỏi session | review code | Lấy `user_id` trong transaction |
| 6 | Kỳ vọng sai mã trạng thái đăng nhập trong Postman (200 thay vì 201 Created) | newman | Sửa assertion theo hợp đồng |
| 8 | Log truy cập của API (có `request_id`) **không bao giờ được in** khi chạy bằng uvicorn vì root logger chưa có handler | Chạy uvicorn thật, đếm dòng log | `configure_logging()` dùng chung cho API, relay, worker; test `test_access_log_carries_request_fields` |
| 7 | Dưới tải 40 người dùng, 14,9% truy vấn tìm kiếm rơi về keyword-only vì encoder bận (còn 0,2% sau khi sửa) | Locust + metrics mới | Cache vector truy vấn ([06](06-Performance-Report.md)) |
