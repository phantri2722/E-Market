# API design patterns đã áp dụng

Mỗi pattern dưới đây đã được triển khai, có test tự động và có request tương ứng trong
[Postman collection](../postman/E-Market.postman_collection.json). Tên pattern theo bài giảng B11–12.

## 1. Idempotency key cho checkout (pattern phân tích chính)

**Vấn đề.** `POST /api/v1/checkouts` trừ kho, tạo đơn và ghi thanh toán. Nếu mạng chập chờn, client không
biết request đã thành công chưa; gửi lại có thể **mua hai lần**.

**Giải pháp.** Client sinh `confirmation_key` (UUID v4) một lần cho mỗi lần xác nhận và gửi lại đúng khóa
đó khi retry. Server ghi khóa và dấu vân tay nội dung (`confirmation_fingerprint`) vào `checkouts` (duy nhất theo người
mua + khóa) trong cùng transaction tạo đơn.

| Tình huống | Kết quả |
|---|---|
| Lần đầu | `201 Created`, `Location: /api/v1/checkouts/{id}`, receipt |
| Retry cùng khóa, cùng nội dung | `200 OK`, **receipt gốc**, không tạo đơn/thanh toán/trừ kho thêm |
| Cùng khóa nhưng khác nội dung | `409`, `code: confirmation_key_conflict` |
| Giá đổi kể từ lúc người mua xem | `409`, `code: price_changed`, kèm giỏ hàng với giá mới để xác nhận lại |
| Hai người tranh đơn vị hàng cuối | Một `201`, một `409 items_unavailable` — không bán âm kho |
| Hai request đồng thời cùng khóa | Một request thắng nhờ unique constraint; request kia đọc receipt đã commit |

**Vì sao chọn.** Đây là nghiệp vụ có hậu quả tiền bạc; PUT với id do client sinh cũng làm được nhưng làm lộ
id nội bộ; khóa trong body giữ được ngữ nghĩa "tạo mới" của POST. Bằng chứng:
`tests/test_buyer_checkout.py`, request *Retry with the same key returns the original receipt*.

## 2. Optimistic concurrency với ETag / If-Match

Người bán có thể sửa cùng một sản phẩm từ hai tab, hoặc admin rút sản phẩm trong lúc người bán đang sửa.
`GET /shops/{id}/products/{pid}` trả `ETag: "<version>"`. `PATCH` gửi `If-Match`; nếu version đã đổi →
`412 Precondition Failed` với `code: version_mismatch`. Giao diện seller center nạp lại bản mới và yêu cầu
người dùng áp lại thay đổi. Không dùng khóa bi quan vì thời gian "suy nghĩ" của người dùng dài.

## 3. JSON Merge Patch (RFC 7396)

`PATCH /shops/{id}/products/{pid}` và `PATCH /admin/categories/{id}`: trường vắng mặt giữ nguyên, `null`
xóa giá trị (chỉ cho phép với trường có thể rỗng như `brand`, `parent_id`). Pydantic `model_fields_set`
phân biệt "không gửi" và "gửi null".

## 4. Custom methods cho chuyển trạng thái

`POST /shops/{id}/orders/{oid}/dispatch` (paid → shipping), `/deliver` (shipping → completed),
`/orders/{id}/cancel`, `/products/{pid}/withdraw`, `/admin/*-reports/{id}/resolve`,
`/admin/products/{pid}/lift-moderation`.
Thay vì cho client `PATCH status` tùy ý, mỗi bước là một động từ có điều kiện tiên quyết rõ ràng và lỗi
`409` có `code` riêng (`order_not_dispatchable`, `order_not_shipping`). Các bước dispatch/deliver lặp lại
trả về trạng thái hiện tại (idempotent) để retry an toàn.

## 5. Phân trang

| Kiểu | Ở đâu | Lý do |
|---|---|---|
| Offset (`offset`, `limit`) | v1 catalog, search | Kết quả xếp hạng, cần nhảy trang |
| Keyset/cursor theo id (`before_order_id`, `before_review_id`…) | Đơn hàng, review, báo cáo, user | Danh sách tăng liên tục; không lặp/sót khi có bản ghi mới |
| Cursor mờ (`after` = base64) | `/api/v2/products` | Client không phụ thuộc cách mã hóa vị trí; server tự do đổi |

## 6. Field mask (partial response)

`GET /api/v2/products?fields=name,price` chỉ trả các trường được yêu cầu (+ `id`). Giảm payload cho app di
động; trường không tồn tại → `400`.

## 7. Association resource

Thành viên shop là tài nguyên riêng `/admin/shops/{shop_id}/members/{user_id}`: `PUT` thêm (201 lần đầu,
200 khi đã có), `DELETE` xóa — cả hai idempotent, không cần body.

## 8. Lọc và tìm kiếm

`/api/v1/search?q=&category=&min_price_vnd=&max_price_vnd=&brand=&province_code=&min_rating=`.
`min_rating` loại sản phẩm chưa có đánh giá (quyết định nghiệp vụ ghi trong `docs/e-market/defer.md`).

## 9. Versioning và deprecation

URI versioning (`/api/v1`, `/api/v2`), header `Deprecation`, `Sunset`, `Link: rel="successor-version"`.
Xem [08-API-Lifecycle.md](08-API-Lifecycle.md).

## 10. Transactional outbox + idempotent consumer

Sự kiện `listing.*`, `category.*`, hoạt động mua sắm được ghi vào `outbox_events` trong cùng transaction;
relay publish với publisher confirm; worker ghi `processed_events` để xử lý lại không lặp tác dụng.

## 11. Lỗi thống nhất

Mọi lỗi trả JSON `{"detail": "...", "code": "..."}` (`code` có ở lỗi nghiệp vụ). Lỗi validation 422 theo
định dạng FastAPI (`detail` là mảng vị trí lỗi). Mỗi response có `X-Request-ID` để đối chiếu log.
