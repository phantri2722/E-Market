# Dàn ý slide các buổi báo cáo

Mỗi slide ghi: tiêu đề · nội dung chính · bằng chứng/nguồn để chụp màn hình.

## T12 – Design Review (7 slide)

1. **E-Market** – bài toán sàn nhiều shop, tìm kiếm thông minh · [01](01-Project-Brief.md) §1
2. **Consumers & use cases** – bảng consumer, 5 use case, luồng trọng tâm · [01](01-Project-Brief.md) §2–3
3. **MVP vs ngoài phạm vi** · [01](01-Project-Brief.md) §4
4. **Resource model** – sơ đồ mermaid, quy tắc đặt tên, custom method · [02](02-Resource-Model-Architecture.md) §1
5. **ERD & resource ≠ schema** · [02](02-Resource-Model-Architecture.md) §2
6. **Kiến trúc & trade-off** – modular monolith + search service + outbox · [02](02-Resource-Model-Architecture.md) §3
7. **API contract** – Swagger: lỗi thống nhất, phân trang, auth, versioning; kế hoạch T13–T15

## T13 – Implementation Review (6 slide, phần chính là demo)

1. Tiếp thu góp ý T12 và thay đổi
2. Tổ chức code: routes → service → queries; migration + seed
3. **Demo**: đăng nhập → giỏ → checkout → retry cùng khóa → đơn hàng
4. Xác thực/phân quyền: JWT + refresh cookie + Origin; demo 401/403/404
5. Postman: happy path + negative (ảnh newman)
6. Tiến độ backlog, PR/commit theo thành viên

## T14 – Technical Evaluation 1 (9 slide)

1. Phạm vi đã hoàn thành: 67 operation, ba vai trò
2. Seller center: đơn & sản phẩm (ảnh UI `/seller`)
3. Admin console: danh mục, kiểm duyệt, trạng thái hệ thống (ảnh `/admin`)
4. Reviews + lọc sao + trợ lý mua sắm (ảnh `/assistant`)
5. **Pattern: idempotency key** – vấn đề, giải pháp, bảng tình huống · [03](03-API-Design-Patterns.md) §1
6. Pattern: ETag/If-Match + custom methods (demo 412)
7. Chất lượng code: lỗi `{detail, code}`, request id, logging, audit
8. Kết quả test: 136 pass, 90% coverage, 131 assertion · [05](05-Test-Report.md)
9. Môi trường demo & phương án dự phòng · README, [Backlog](Backlog.md)

## T15 – Final Defense (11 slide)

1. Tóm tắt sản phẩm và kết quả so với yêu cầu · [10](10-Final-Report.md) §1
2. Test suite & phần chưa test · [05](05-Test-Report.md) §3
3. **Load test**: điều kiện thực nghiệm · [06](06-Performance-Report.md) §1
4. Kết quả p50/p95, throughput, error rate · [06](06-Performance-Report.md) §2
5. **Nút thắt & cải tiến**: encoder một luồng → fallback keyword; cache vector · [06](06-Performance-Report.md) §3–4
6. Security review: auth, BOLA/BFLA, validation, dữ liệu nhạy cảm · [07](07-Security-Review.md)
7. Live: truy cập chéo bị chặn, rate limit 429
8. **Vòng đời API**: v1 → v2 catalog, Deprecation/Sunset, lịch migration · [08](08-API-Lifecycle.md)
9. Release, giám sát, runbook
10. API as a product: quickstart, chỉ số thành công, hướng phát triển · [09](09-API-as-a-Product.md)
11. Hạn chế, bài học, đóng góp cá nhân · [10](10-Final-Report.md)
