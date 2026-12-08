# Backlog, kế hoạch và phân công

Lộ trình chi tiết theo phase: [plan/feature-system-1.md](../../plan/feature-system-1.md). Bảng dưới tóm tắt
backlog theo tuần môn học. Cột **Phụ trách** cần nhóm điền theo phân công thực tế; cột **Bằng chứng** trỏ
tới PR/commit/test có thể kiểm tra.

| ID | Hạng mục | Tuần | Trạng thái | Phụ trách | Bằng chứng |
|---|---|---|---|---|---|
| BL-01 | Schema catalog, seed 3.000 sản phẩm, API catalog | T12–T13 | Xong | `[điền]` | PR #1–#4, #8; `test_catalog_api.py` |
| BL-02 | Tìm kiếm BM25 + MiniLM, preview, outbox + RabbitMQ | T13 | Xong | `[điền]` | PR #5–#7, #9, #15, #17; `test_search_*.py` |
| BL-03 | Tài khoản người mua, JWT + refresh, Google | T13 | Xong | `[điền]` | PR #10; `test_buyer_accounts.py` |
| BL-04 | Giỏ hàng, checkout idempotent, đơn hàng, hủy đơn | T13 | Xong | `[điền]` | PR #11–#13; `test_buyer_checkout.py`, `test_buyer_orders.py` |
| BL-05 | Popular, Recommended, sản phẩm tương tự | T13–T14 | Xong | `[điền]` | PR #14, #16, #18 |
| BL-06 | Vai trò seller/admin, seller center (đơn, sản phẩm ETag) | T14 | Xong | `[điền]` | `backend/commerce/sellers`, `frontend/src/seller`; `test_seller_center.py` |
| BL-07 | Admin console (danh mục, nhân sự, shop, kiểm duyệt, trạng thái) | T14 | Xong | `[điền]` | `backend/commerce/admin`, `frontend/src/admin`; `test_admin_console.py` |
| BL-08 | Đánh giá, báo cáo, lọc theo sao | T14 | Xong | `[điền]` | `backend/commerce/reviews`; `test_reviews_and_moderation.py` |
| BL-09 | Trợ lý mua sắm | T14 | Xong | `[điền]` | `backend/discovery/assistant`; `test_shopping_assistant.py` |
| BL-10 | Lỗi thống nhất, request id, metrics, header bảo mật, rate limit, audit | T14 | Xong | `[điền]` | `backend/app/*`, `backend/commerce/audit.py` |
| BL-11 | Postman collection + newman | T13–T15 | Xong | `[điền]` | `docs/postman`, `evidence/newman-run.txt` |
| BL-12 | API v2 catalog + deprecation v1 | T15 | Xong | `[điền]` | `catalog/v2.py`, [08-API-Lifecycle.md](08-API-Lifecycle.md) |
| BL-13 | Load test + cải tiến cache truy vấn | T15 | Xong | `[điền]` | `perf/locustfile.py`, [06-Performance-Report.md](06-Performance-Report.md) |
| BL-14 | CI GitHub Actions | T15 | Xong | `[điền]` | `.github/workflows/ci.yml` |
| BL-15 | Tài liệu môn học (brief → final report) | T12–T15 | Xong | `[điền]` | `docs/course/` |
| BL-16 | Diễn tập trên máy mới hoàn toàn, gắn tag `v1.3.0` | T15 | Chưa | `[điền]` | — |
| BL-17 | Bộ đếm rate limit dùng chung khi chạy nhiều process | Sau T15 | Chưa | — | [07-Security-Review.md](07-Security-Review.md) |
| BL-18 | Test UI tự động (Playwright) | Sau T15 | Chưa | — | — |
| BL-19 | Webhooks cho shop, API key đối tác | Sau T15 | Chưa | — | [09-API-as-a-Product.md](09-API-as-a-Product.md) |

## Rủi ro và phương án

| Rủi ro | Ảnh hưởng | Phương án |
|---|---|---|
| Máy demo thiếu RAM khi nạp model MiniLM/CLIP | Search chậm/không có ngữ nghĩa | Search tự rơi về BM25; chạy `rebuild_search_index` trước buổi demo; tắt worker ảnh nếu cần |
| Mạng yếu tại lớp (tải model, Google) | Không đăng nhập Google, không tải model | Cache model sẵn (`EMARKET_MODEL_CACHE`), dùng tài khoản demo email/mật khẩu |
| Dữ liệu demo bị sửa trong lúc thử | Luồng demo sai | `scripts.reset_demo --yes` (≈1 phút) |
| Docker không chạy | Không có DB/RabbitMQ | Demo dự phòng: Swagger + bằng chứng newman/pytest đã lưu trong `docs/course/evidence` |
| Thành viên vắng | Không trả lời được phần mình | Mỗi module có README/test riêng; bảng phân công ở trên |
