# Project brief – E-Market

**Môn:** INT3505E_2 – Kiến trúc hướng dịch vụ · **Nhóm 9** · **Phiên bản API:** 1.3.0 (`/api/v1`, `/api/v2`)

## 1. Bài toán và giá trị

Người bán nhỏ lẻ ở Việt Nam thường bán trên nhiều kênh rời rạc, còn người mua khó tìm đúng sản phẩm khi
tìm kiếm chỉ khớp từ khóa. E-Market là một **sàn thương mại điện tử nhiều shop** cung cấp:

- một giỏ hàng chung cho nhiều shop, checkout một lần, tự tách thành đơn theo từng shop;
- tìm kiếm kết hợp từ khóa (BM25) và ngữ nghĩa (MiniLM), gợi ý cá nhân hóa, sản phẩm tương tự;
- công cụ cho người bán (đăng bán, xử lý đơn) và quản trị viên (danh mục, kiểm duyệt);
- trợ lý mua sắm hiểu nhu cầu và ngân sách bằng tiếng Việt/tiếng Anh, chỉ gợi ý hàng còn bán, có lý do.

Giá trị cốt lõi nằm ở **API**: mọi chức năng đều đi qua một REST API có hợp đồng OpenAPI, nên frontend web
hiện tại, một ứng dụng di động sau này, hay một đối tác (ví dụ công cụ quản lý kho của shop) đều dùng chung.

## 2. API consumers

| Consumer | Dùng phần API nào | Xác thực |
|---|---|---|
| Storefront web (React) của người mua | Catalog, Search, Cart, Checkout, Orders, Reviews, Assistant | Access token + refresh cookie |
| Seller center (React) | `/users/me/shops`, `/shops/{id}/orders`, `/shops/{id}/products` | Access token, role `seller` |
| Admin console (React) | `/admin/*` | Access token, role `admin` |
| Đối tác / app di động (tương lai) | Catalog v2 (cursor, field mask), Search, Assistant | Public read; ghi cần token |
| Dịch vụ nội bộ | Search service `/internal/v1/*`, RabbitMQ events | Mạng nội bộ |

## 3. Use cases chính

| # | Use case | Actor |
|---|---|---|
| UC1 | Tìm và xem sản phẩm (danh mục, tìm kiếm, lọc giá/thương hiệu/tỉnh/đánh giá) | Người mua, khách |
| UC2 | **Mua hàng nhiều shop: giỏ hàng → checkout idempotent → đơn theo shop** | Người mua |
| UC3 | **Xử lý đơn: shop xác nhận gửi hàng → giao thành công** | Người bán |
| UC4 | Đánh giá sản phẩm đã mua, báo cáo vi phạm, quản trị viên kiểm duyệt | Người mua, quản trị viên |
| UC5 | Quản lý danh mục, shop, tài khoản nhân sự | Quản trị viên |

**Luồng nghiệp vụ trọng tâm dùng để demo ở mọi tuần:** người bán đăng sản phẩm → người mua thêm vào giỏ,
checkout → người bán gửi và giao hàng → người mua đánh giá → người mua khác báo cáo → quản trị viên xử lý.
Luồng này được tự động hóa trong [Postman collection](../postman/E-Market.postman_collection.json).

## 4. Phạm vi

| MVP (đã làm) | Ngoài phạm vi |
|---|---|
| Đăng ký/đăng nhập email, Google, đổi mật khẩu, đăng xuất, ba vai trò | Thanh toán thật (chỉ giả lập phân bổ tiền) |
| Catalog, tìm kiếm lai, gợi ý, phổ biến, sản phẩm tương tự | Vận chuyển, mã giảm giá, khuyến mãi |
| Giỏ hàng nhiều shop, checkout idempotent, hủy đơn hoàn kho | Chat người mua – người bán, hoàn tiền/đổi trả |
| Seller center: đơn hàng, sản phẩm (ETag/If-Match) | Đăng ký shop tự phục vụ (admin tạo shop) |
| Admin: danh mục, nhân sự, shop & thành viên, kiểm duyệt, trạng thái hệ thống | Đa tiền tệ, đa ngôn ngữ giao diện |
| Đánh giá + lọc theo sao, báo cáo vi phạm | Ứng dụng di động |
| Trợ lý mua sắm (quy tắc; tùy chọn Claude API) | Thông báo email/push |
| API v2 catalog + kế hoạch ngừng v1 | |

## 5. Công nghệ

React 19 + Vite + TypeScript · FastAPI + Pydantic v2 + SQLAlchemy 2 · PostgreSQL 17 · RabbitMQ 4 (pika) ·
ONNX MiniLM / CLIP cho embedding · uv, pytest, Postman/newman, Locust · Docker Compose.
Chi tiết kiến trúc ở [02-Resource-Model-Architecture.md](02-Resource-Model-Architecture.md).
