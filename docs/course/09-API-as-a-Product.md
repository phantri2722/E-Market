# API as a Product và developer experience

## 1. Giá trị cho từng nhóm consumer

| Consumer | Bài toán của họ | E-Market API mang lại |
|---|---|---|
| Đội frontend/app di động | Dựng giao diện mua sắm mà không viết lại nghiệp vụ | Một hợp đồng OpenAPI duy nhất, lỗi có `code` ổn định để hiển thị đúng thông báo, v2 gọn cho mobile (field mask, cursor) |
| Người bán / phần mềm quản lý kho của shop | Đồng bộ tồn kho, giá, xử lý đơn từ hệ thống riêng | Seller API theo shop, ETag/If-Match chống ghi đè, custom method dispatch/deliver idempotent |
| Đối tác nội dung (blog review, so sánh giá) | Nhúng sản phẩm và đánh giá thật | Catalog/Search/Reviews công khai, không cần token, có rating tổng hợp |
| Nhà phát triển chatbot | Gợi ý sản phẩm theo nhu cầu tự nhiên | `POST /assistant/replies` stateless, chỉ gợi ý hàng còn bán, kèm lý do dựa trên dữ liệu |
| Vận hành | Biết hệ thống có khỏe không | Health/readiness, RED metrics, outbox backlog, audit log |

## 2. Use case tích hợp tiêu biểu

1. **Shop đồng bộ tồn kho mỗi 15 phút** – `GET /shops/{id}/products` (cursor) → so sánh với kho → `PATCH`
   kèm `If-Match`; gặp `412` thì đọc lại và hợp nhất.
2. **App di động** – v2 catalog + search, checkout với `confirmation_key` để retry an toàn khi mạng yếu.
3. **Widget "gợi ý quà" trên blog** – gọi trợ lý với câu hỏi người đọc, hiển thị tối đa 5 sản phẩm + lý do.

## 3. Chỉ số thành công (đề xuất đo)

| Nhóm | Chỉ số | Mục tiêu | Cách đo hiện có |
|---|---|---|---|
| Kích hoạt | Thời gian từ clone repo đến request đầu tiên thành công (TTFC) | < 10 phút | Quickstart [04-API-Guide.md](04-API-Guide.md), thử với thành viên mới |
| Chất lượng | Tỷ lệ 5xx | < 0.5% | `/admin/system/status` |
| Hiệu năng | p95 các route đọc phổ biến | < 500 ms ở 50 người dùng đồng thời | Locust, [06-Performance-Report.md](06-Performance-Report.md) |
| Tin cậy | Checkout trùng do retry | 0 | Unique `confirmation_key`, test đồng thời |
| Chuyển đổi phiên bản | % lượng gọi catalog qua v2 trước ngày sunset | > 95% | Route metrics v1 vs v2 |
| Trải nghiệm tìm kiếm | Tỷ lệ truy vấn rơi về keyword-only | < 10% | Search service `/internal/v1/metrics` |
| Hữu ích của trợ lý | % hội thoại có ít nhất một sản phẩm được mở | > 30% | Cần thêm sự kiện click (hướng phát triển) |

## 4. Developer experience đã có

- Swagger UI `/docs`, ReDoc `/redoc`, spec tĩnh `docs/e-market/openapi.yaml` (có ví dụ request), CI đảm bảo spec khớp code.
- Quickstart, hướng dẫn xác thực, bảng mã lỗi, workflow tích hợp: [04-API-Guide.md](04-API-Guide.md).
- Postman collection + environment chạy được ngay bằng `newman` (67 request, 131 assertion).
- Dữ liệu demo khôi phục bằng một lệnh (`scripts.reset_demo --yes`), tài khoản demo cho cả ba vai trò.
- `X-Request-ID` để consumer báo lỗi kèm mã truy vết.
- Header `Deprecation`/`Sunset` máy đọc được, hướng dẫn migration v1 → v2.

## 5. Hướng phát triển tiếp theo

1. **API key cho đối tác** (read-only catalog/search) với hạn mức riêng, tách khỏi phiên người dùng.
2. **Webhooks** cho shop: `order.paid`, `order.cancelled` — tái dùng outbox + RabbitMQ đã có, ký HMAC.
3. **Seller API v2** dùng chung cách biểu diễn tiền/tồn kho như catalog v2.
4. **SDK TypeScript** sinh từ OpenAPI (frontend hiện tự viết client).
5. Sandbox công khai với dữ liệu reset hằng ngày.
6. Gửi sự kiện click từ trợ lý để đo chất lượng gợi ý; bật Claude interpreter khi có ngân sách.

### Mô hình cung cấp dịch vụ (nếu mở public)

| Gói | Phạm vi | Hạn mức |
|---|---|---|
| Free | Catalog, search, reviews (đọc) | 60 request/phút/key |
| Partner | + Assistant, webhooks | 600 request/phút, SLA 99.5% |
| Seller | Seller API cho shop của mình | Theo số shop; miễn phí cho người bán trên sàn |
