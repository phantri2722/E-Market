# Báo cáo cuối kỳ – E-Market

**Môn:** INT3505E_2 – Kiến trúc hướng dịch vụ · **Nhóm 9** · **Phát hành:** API 1.4.0 (2026-12-10)

## 1. Yêu cầu ban đầu so với kết quả

| Nhóm yêu cầu | Cam kết (MVP) | Kết quả | Bằng chứng |
|---|---|---|---|
| Tài khoản, phân quyền (REQ-01–03) | Email/mật khẩu, Google, đăng xuất, ba vai trò | Đạt; thêm thu hồi session, chống CSRF, rate limit | `test_buyer_accounts.py`, [07](07-Security-Review.md) |
| Danh mục, đăng bán (REQ-04–05) | Admin quản lý cây danh mục; seller đăng/sửa/rút | Đạt; thêm ETag/If-Match, audit | `test_admin_console.py`, `test_seller_center.py` |
| Tìm kiếm, xem sản phẩm (REQ-06–07) | Từ khóa + ngữ nghĩa, lọc, fallback | Đạt; thêm lọc theo sao, cache truy vấn | `test_search_api.py`, `test_semantic_search.py` |
| Khám phá (REQ-08–10, 23–26) | Recommended, Popular, gợi ý tìm kiếm, sản phẩm tương tự | Đạt | PR #14–#18 |
| Sự kiện bất đồng bộ (REQ-27–31) | Outbox, RabbitMQ, worker idempotent, giám sát | Đạt; trạng thái outbox trong admin console | `test_*_events.py` |
| Giỏ, checkout, giao hàng (REQ-11–17) | Nhiều shop, idempotent, không bán âm kho, hủy đơn | Đạt; seller dispatch/deliver idempotent | `test_buyer_checkout.py`, `test_buyer_orders.py` |
| V2: trợ lý (REQ-18) | Chat hiểu nhu cầu và ngân sách | Đạt (bộ quy tắc; Claude tùy chọn) | `test_shopping_assistant.py` |
| V2: đánh giá, kiểm duyệt (REQ-19–22) | Đánh giá sau giao hàng, báo cáo, admin xử lý | Đạt | `test_reviews_and_moderation.py` |
| Yêu cầu môn học | OpenAPI, Postman, test report, hiệu năng, bảo mật, vòng đời, tài liệu | Đạt | [README](README.md) |

Số liệu: 59 path / 67 operation; 136 test backend pass, coverage 90%; Postman 67 request / 131 assertion pass;
frontend build không lỗi kiểu; kết quả tải trong [06-Performance-Report.md](06-Performance-Report.md).

## 2. Tổng kết kỹ thuật

- **Kiến trúc:** modular monolith FastAPI cho nghiệp vụ cần transaction, search service tách riêng cho
  model ONNX, pipeline sự kiện qua transactional outbox + RabbitMQ đến ba worker.
- **Thiết kế API:** resource danh từ số nhiều, custom method cho chuyển trạng thái, lỗi `{detail, code}`,
  idempotency key, ETag/If-Match, JSON Merge Patch, cursor, field mask, URI versioning có Deprecation/Sunset.
- **Bảo mật:** Argon2id, JWT ngắn hạn gắn session thu hồi được, refresh cookie HttpOnly xoay vòng, kiểm tra
  Origin, phân quyền ba lớp (vai trò, đối tượng, trạng thái), `extra=forbid`, audit log.
- **Vận hành:** health/readiness, request id, RED metrics, outbox backlog, metrics encoder, runbook, CI;
  circuit breaker cho search, ETag/304, cảnh báo và trạng thái phụ thuộc/hàng đợi, metrics Prometheus, log JSON,
  replay DLQ, tắt êm, Docker, sao lưu ([11-Operations.md](11-Operations.md)).

## 3. Lịch sử thay đổi quan trọng

| Giai đoạn | Thay đổi | Lý do |
|---|---|---|
| PR #1–#9 | Catalog, seed, tìm kiếm lai, outbox | Nền tảng khám phá sản phẩm |
| PR #10–#13 | Tài khoản, giỏ, checkout idempotent, đơn hàng | Luồng mua hàng end-to-end |
| PR #14–#18 | Popular, Recommended, gợi ý tìm kiếm, sản phẩm tương tự | Cá nhân hóa |
| 1.3.0 | Seller center, admin console, reviews, trợ lý, v2 catalog, quan sát, CI, tài liệu | Hoàn thiện MVP + yêu cầu T14–T15 |
| 1.3.0 | Đổi tên security scheme `BuyerAccessToken` → `AccessToken` | Token dùng chung cho mọi vai trò |
| 1.3.0 | Cache vector truy vấn | Kết quả load test (giảm fallback keyword-only) |
| 1.4.0 | Circuit breaker, rate limit search/checkout, HTTP cache, cảnh báo, metrics, log JSON, Docker, sao lưu | Đối chiếu yêu cầu vận hành của phần mềm thật |

Chi tiết: [CHANGELOG.md](../../CHANGELOG.md), `git log`.

## 4. Hạn chế còn lại

1. Rate limit, circuit breaker và metrics nằm trong bộ nhớ từng process → chưa chính xác khi chạy nhiều instance
   (Prometheus cộng metrics giữa các instance; giới hạn cần bộ đếm dùng chung).
2. Thanh toán chỉ giả lập; chưa có hoàn tiền thật, vận chuyển, khuyến mãi.
3. Frontend chưa có test UI tự động (giữ nguyên stack, không thêm thư viện test).
4. Trợ lý mặc định dùng quy tắc: hiểu tốt ngân sách và từ khóa phổ biến VN/EN, kém với câu phức tạp; bật
   Claude để tốt hơn nhưng phát sinh chi phí và phụ thuộc mạng.
5. Search service encoder một luồng; cache giúp truy vấn lặp lại, truy vấn mới vẫn phải xếp hàng.
6. Chưa gắn tag release; cài đặt bằng Docker (`--profile app`) đã chạy thử nhưng chưa có trong CI.
7. Tên danh mục trong seed là tiếng Anh; tìm kiếm tiếng Việt dựa vào mô hình đa ngữ hạn chế (MiniLM tiếng Anh).
8. Cảnh báo chỉ tính khi mở trang admin, chưa tự gửi (cần Alertmanager); consumer backoff là `sleep` trong worker.

## 5. Bài học

- **Hợp đồng trước, nhưng sinh từ code:** OpenAPI sinh tự động + kiểm tra trong CI giúp spec không lệch implementation.
- **Idempotency phải nằm ở database** (unique constraint), không chỉ ở logic ứng dụng, mới chịu được request đồng thời.
- **Đo trước khi tối ưu:** load test cho thấy độ trễ chưa phải vấn đề lớn nhất mà là chất lượng tìm kiếm
  giảm im lặng khi tải cao; cần metric riêng (`semantic_fallbacks`) mới nhìn thấy.
- **Môi trường đo phải sạch:** các lần đo bị nhiễu khi máy chạy tiến trình nặng khác hoặc hai lần đo chồng
  nhau; phải ghi điều kiện thực nghiệm và chạy lại.
- **Phân quyền theo đối tượng dễ sót:** viết test truy cập chéo cho từng tài nguyên (404 với dữ liệu người
  khác, 403 với shop không thuộc mình) phát hiện lỗi sớm hơn review code.

## 6. Đóng góp cá nhân

> Nhóm điền theo thực tế. Bằng chứng Git hiện có: lịch sử `main` (111 commit, PR #1–#18 do Phan Trần Quang Trí
> mở và merge); phần 1.3.0 (seller/admin/reviews/assistant/v2/tài liệu) đang ở working tree, cần commit theo
> người phụ trách trước khi nộp.

| Thành viên | Phần phụ trách | Commit/PR | Sẵn sàng trả lời về |
|---|---|---|---|
| `[họ tên]` | `[module]` | `[link]` | `[chủ đề]` |
| `[họ tên]` | `[module]` | `[link]` | `[chủ đề]` |
| `[họ tên]` | `[module]` | `[link]` | `[chủ đề]` |
| `[họ tên]` | `[module]` | `[link]` | `[chủ đề]` |
