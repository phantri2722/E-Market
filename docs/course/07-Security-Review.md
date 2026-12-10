# Security review

Phạm vi: E-Market API 1.4.0 (FastAPI) và search service nội bộ. Đối chiếu theo OWASP API Security Top 10
(2023). Mỗi kiểm soát có test tự động (pytest) và/hoặc request trong thư mục *08 Security checks* của
[Postman collection](../postman/E-Market.postman_collection.json) — kết quả chạy ở
[evidence/newman-run.txt](evidence/newman-run.txt).

## 1. Authentication

| Kiểm soát | Cách làm | Bằng chứng |
|---|---|---|
| Lưu mật khẩu | Argon2id (`argon2-cffi`), không bao giờ log hay trả về | `accounts/authentication.py::hash_password` |
| Access token | JWT HS256, 15 phút, kiểm tra `iss`, `aud`, `typ`; khóa ký từ biến môi trường `EMARKET_JWT_SIGNING_KEY` | `verify_access_token` |
| Thu hồi | Mỗi JWT gắn `session_id`; mọi request kiểm tra session còn hiệu lực → đăng xuất/đổi mật khẩu có hiệu lực ngay | `get_current_user`; test `test_buyer_accounts.py` |
| Refresh token | Ngẫu nhiên, lưu dạng hash, xoay vòng mỗi lần dùng, cookie `HttpOnly; SameSite=Lax; Path=/api/v1/auth`, `Secure` khi HTTPS | `routes.py::_set_cookie` |
| CSRF | Vì có cookie, request thay đổi dữ liệu ở vùng riêng tư phải có `Origin` khớp storefront | `main.py` middleware; Postman *Mutation without storefront Origin: 403* |
| Brute force | 10 lần/phút/địa chỉ cho đăng nhập, đăng ký, đổi mật khẩu → `429 Retry-After` | `limit_account_attempts` |
| Token giả mạo | Chữ ký sai → `401` | Postman *Tampered token: 401* |
| Tài khoản nhân sự | Admin đầu tiên tạo bằng lệnh terminal, mật khẩu đọc từ biến môi trường/`getpass` (không vào shell history); nhân sự khác do admin tạo | `scripts/create_staff_account.py` |

## 2. Authorization (API1 BOLA, API5 BFLA)

Ba lớp kiểm tra:

1. **Theo chức năng** – dependency `BUYER`, `SELLER`, `ADMIN` trên từng route → `403`.
2. **Theo đối tượng** – service luôn lọc theo chủ sở hữu:
   - đơn/giỏ/review của người mua: truy vấn có `buyer_id = current_user` → đơn của người khác trả **404** (không
     tiết lộ sự tồn tại);
   - seller: `require_shop()` kiểm tra bảng `shop_members` → shop không thuộc mình trả **403**; sản phẩm/đơn
     phải thuộc đúng `shop_id` trong path;
   - review: chỉ người mua của order item đã `completed` mới tạo được, một lần.
3. **Theo trạng thái** – listing bị admin kiểm duyệt (`moderated_at`) thì seller không sửa/đăng lại được (`409`).

Kiểm thử truy cập chéo (tự động):

| Kịch bản | Kỳ vọng | Test |
|---|---|---|
| Không token gọi `/admin/categories` | 401 | `test_api_lifecycle_and_security.py`, Postman |
| Buyer gọi API admin / seller | 403 | `test_admin_console.py`, Postman |
| Seller A đọc đơn của shop B | 403 | `test_seller_center.py`, Postman *Seller on another shop* |
| Seller A đọc đơn của shop B qua path shop A | 404 | `test_seller_center.py` |
| Seller không phải thành viên sửa sản phẩm của shop | 403 | `test_seller_center.py` |
| Buyer 2 đọc đơn của buyer 1 | 404 | `test_buyer_orders.py`, Postman *Another buyer's order* |
| Buyer sửa/xóa review của người khác | 404 | `test_reviews_and_moderation.py` |
| Buyer tự báo cáo review của mình | 409 `own_review` | `test_reviews_and_moderation.py` |

## 3. Input validation (API3, API6, API8)

- Pydantic `extra="forbid"` ở mọi body: trường lạ → 422, chống **mass assignment** (ví dụ không thể gửi
  `role`, `version`, `moderated` khi tạo sản phẩm/đăng ký).
- Ràng buộc kiểu/độ dài/pattern: id là số thập phân ≤ 19 chữ số và ≤ `BIGINT`, giá dạng chuỗi số, URL ảnh
  `http(s)`, slug, độ dài text (review ≤ 2000, chat ≤ 1000 × 12 lượt), `quantity` strict int.
- SQL chỉ qua SQLAlchemy tham số hóa; engine `hide_parameters=True` để lỗi DB không lộ dữ liệu.
- Ràng buộc ở database (CHECK, UNIQUE, FK) là lớp phòng thủ thứ hai (ví dụ rating 1–5, một review mỗi order item).
- Field mask v2 chỉ chấp nhận danh sách trường cho phép → `400`.

## 4. Thông tin nhạy cảm (API3 Excessive data exposure)

- Response không bao giờ chứa `password_hash`, refresh token, email người khác; tên tác giả review chỉ là
  "Tên + chữ cái đầu họ".
- Response riêng tư có `Cache-Control: no-store`.
- Bí mật chỉ ở `.env` (bị `.gitignore`); repo chỉ có `.env.example`. CI dùng khóa giả riêng.
- Log truy cập ghi **route template** (`/api/v1/orders/{order_id}`), không ghi query string (tránh lộ từ khóa
  tìm kiếm), không ghi body/token.
- Trợ lý mua sắm không lưu hội thoại phía server. Khi bật Claude API (tùy chọn), chỉ nội dung chat được gửi đi,
  không có định danh người dùng.

## 5. Rate limiting và tài nguyên (API4)

| Giới hạn | Giá trị |
|---|---|
| Đăng nhập/đăng ký/đổi mật khẩu | 10/phút/địa chỉ + đường dẫn |
| Báo cáo review/sản phẩm | 20/phút/địa chỉ |
| Trợ lý mua sắm | 30/phút/địa chỉ |
| Tìm kiếm `/search` · gợi ý `/search/previews` | 120 · 300/phút/địa chỉ (`EMARKET_SEARCH_RATE_LIMIT`, `EMARKET_PREVIEW_RATE_LIMIT`) |
| Đặt hàng `POST /checkouts` | 30/phút/địa chỉ (`EMARKET_CHECKOUT_RATE_LIMIT`) |
| Kích thước trang | `limit` ≤ 50 (danh sách riêng tư), ≤ 100 (v2) |
| Gọi search service | timeout 4 s; mã hóa truy vấn timeout 0,25 s → fallback keyword; **circuit breaker** mở sau 5 lỗi liên tiếp, trả 503 + `Retry-After` ngay trong 30 s |

**Hạn chế:** bộ đếm nằm trong bộ nhớ từng process; khi chạy nhiều worker/instance, giới hạn thực tế nhân
theo số process. Khuyến nghị chuyển sang bộ đếm dùng chung (PostgreSQL/Redis) hoặc API gateway khi triển khai thật.

## 6. Logging, giám sát, audit (API9/API10)

- `X-Request-ID` cho mọi request (nhận từ client nếu hợp lệ, ngược lại tự sinh) và trong log.
- Metrics RED theo route (`/api/v1/admin/system/status`): số request, 4xx, 5xx, thời gian trung bình, p95;
  kèm trạng thái phụ thuộc, hàng đợi/DLQ, circuit và danh sách cảnh báo. Bản Prometheus ở `GET /api/v1/metrics`,
  **tắt mặc định** (404) và cần bearer token `EMARKET_METRICS_TOKEN` khi bật.
- Log truy cập dạng text hoặc JSON (`EMARKET_LOG_FORMAT=json`), chỉ ghi template route, không ghi query string.
- **Audit log** (`audit_events`): mọi thao tác của admin và seller (tạo/sửa danh mục, tạo nhân sự, thêm/bớt
  thành viên shop, xử lý báo cáo, gửi/giao đơn, tạo/sửa/rút sản phẩm) lưu người thực hiện, hành động, đối tượng,
  thời điểm — 14 điểm gọi `record_audit`.
- Header bảo mật: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  CSP `default-src 'none'` cho API (trừ trang docs), HSTS khi bật cookie secure.

## 7. Bảng rủi ro còn lại và khuyến nghị

| Rủi ro | Mức | Khuyến nghị |
|---|---|---|
| Rate limit trong bộ nhớ, không chia sẻ giữa instance | Trung bình | Bộ đếm dùng chung hoặc gateway |
| JWT HS256 dùng khóa đối xứng chung | Thấp | RS256/EdDSA + xoay khóa (`kid`) khi có nhiều dịch vụ xác minh token |
| Chưa có MFA cho admin | Trung bình | TOTP/WebAuthn cho role admin |
| Search service tin tưởng mạng nội bộ, không xác thực | Thấp (chỉ bind 127.0.0.1) | mTLS hoặc token dịch vụ khi tách máy |
| Ảnh sản phẩm là URL ngoài do seller nhập | Thấp | Proxy/quét ảnh, danh sách domain cho phép |
| Không có khóa tài khoản sau nhiều lần sai | Thấp | Khóa tạm theo tài khoản (ngoài giới hạn theo địa chỉ) |
| Dữ liệu audit không có giao diện xem | Thấp | Thêm `GET /admin/audit-events` có lọc |
