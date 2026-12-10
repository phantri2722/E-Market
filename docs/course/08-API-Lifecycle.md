# Quản lý vòng đời API: versioning, tương thích, v1 → v2

## 1. Chiến lược phiên bản

| Thành phần | Quy ước |
|---|---|
| **Major** trong URI | `/api/v1`, `/api/v2`. Chỉ tăng khi có breaking change. Hai major chạy song song trong giai đoạn chuyển đổi. |
| **Phiên bản tài liệu** (`info.version` trong OpenAPI, SemVer) | `MINOR` khi thêm endpoint/trường tùy chọn; `PATCH` khi sửa lỗi/tài liệu. Hiện tại **1.4.0**. |
| Phạm vi version | Theo nhóm tài nguyên: chỉ catalog có v2; các nhóm khác vẫn ở v1 cho đến khi cần thay đổi phá vỡ. |
| Ghi nhận thay đổi | [CHANGELOG.md](../../CHANGELOG.md) + `docs/e-market/openapi.yaml` (CI kiểm tra spec khớp code: `export_openapi --check`). |

Chọn **URI versioning** vì dễ thấy trong log/route metrics, dễ cache, dễ route ở gateway, và Swagger tách
rõ hai phiên bản. Header/media-type versioning gọn hơn về REST nhưng khó debug với consumer là sinh viên/đối tác nhỏ.

### Thế nào là breaking change

| Breaking (cần major mới) | Không breaking (minor) |
|---|---|
| Xóa/đổi tên trường, đổi kiểu (`"249000"` → `249000`) | Thêm endpoint mới |
| Đổi ngữ nghĩa phân trang, cấu trúc bao ngoài (`items` → `data`) | Thêm trường tùy chọn trong response (`rating_average`) |
| Thêm trường **bắt buộc** trong request | Thêm query parameter tùy chọn (`min_rating`) |
| Đổi mã trạng thái thành công, đổi yêu cầu xác thực | Thêm giá trị `code` lỗi mới cho tình huống mới |
| Thu hẹp giá trị hợp lệ của input | Nới lỏng validation |

Consumer được yêu cầu **bỏ qua trường lạ** (tolerant reader) để các thay đổi cột phải vẫn an toàn.

## 2. Kịch bản thay đổi v1 → v2: Catalog

**Lý do thay đổi.** (1) Giá là chuỗi khiến app di động phải tự parse và không mở rộng được sang tiền tệ khác;
(2) phân trang offset bị lặp/sót sản phẩm khi seller đăng hàng mới trong lúc người dùng cuộn; (3) app di
động cần response gọn hơn; (4) cần hiển thị đánh giá trong danh sách.

| v1 `GET /api/v1/products` | v2 `GET /api/v2/products` |
|---|---|
| `{"items":[…], "next_offset": 24}` | `{"data":[…], "page":{"limit":24,"next_cursor":"cDoyNA"}}` |
| `?offset=24&limit=24` | `?after=<cursor>&limit=24` |
| `"unit_price_vnd": "249000"` | `"price": {"amount": 249000, "currency": "VND"}` |
| `"in_stock": true` | `"availability": "in_stock"` |
| `"category_slug": "sach"` | `"category": {"slug": "sach", "name": "Books"}` |
| — | `"rating": {"average": 4.5, "count": 12}` |
| — | `?fields=name,price` (field mask) |

Cài đặt: `backend/commerce/catalog/v2.py` dùng lại tầng truy vấn của v1 (không nhân đôi logic nghiệp vụ),
chỉ khác lớp biểu diễn. Test: `tests/test_api_lifecycle_and_security.py`.

### Lịch trình deprecation

| Mốc | Ngày | Hành động |
|---|---|---|
| Phát hành v2 | 2026-12-08 | v2 GA; v1 vẫn hoạt động đầy đủ |
| Deprecation | 2026-12-15 | v1 `/products`, `/products/{id}` trả `Deprecation: @1797292800`, `Sunset: Wed, 30 Jun 2027 00:00:00 GMT`, `Link: </api/v2/products>; rel="successor-version"`; OpenAPI đánh dấu `deprecated: true` |
| Nhắc nhở | 2027-03 và 2027-06 | Email/thông báo cho consumer còn gọi v1 (lấy từ route metrics/log theo `X-Request-ID`, client id) |
| Brownout | 2027-06-16 → 06-29 | Mỗi ngày 1 giờ v1 trả `410 Gone` kèm link migration để lộ consumer chưa chuyển |
| Sunset | 2027-06-30 | v1 catalog trả `410 Gone` với `Link` đến v2; giữ 30 ngày rồi gỡ code |

### Thông báo consumer

1. Header chuẩn RFC 9745 (`Deprecation`) và RFC 8594 (`Sunset`) trên **mọi** response v1 catalog — client
   có thể tự cảnh báo khi thấy header.
2. Swagger/ReDoc: endpoint v1 gạch ngang; tag *Catalog v2* có hướng dẫn migration.
3. CHANGELOG + thông báo trong kênh nhóm/đối tác; README ghi lịch sunset.
4. Theo dõi lượng gọi v1 qua `/api/v1/admin/system/status` (metrics theo route) để biết ai chưa chuyển.

### Hướng dẫn migration cho consumer

```ts
// v1
const page = await fetch(`/api/v1/products?offset=${offset}`).then(r => r.json());
const price = BigInt(page.items[0].unit_price_vnd);
const next = page.next_offset;

// v2
const page = await fetch(`/api/v2/products?limit=24${cursor ? `&after=${cursor}` : ""}&fields=name,price,availability`)
  .then(r => r.json());
const price = page.data[0].price.amount;          // số nguyên VND
const next = page.page.next_cursor;               // chuỗi mờ, không tự giải mã
```

Kiểm tra sau khi chuyển: không còn request nào trả header `Deprecation` (có thể log cảnh báo trong client).

## 3. Quy trình release

1. Nhánh tính năng → Pull Request; CI (`.github/workflows/ci.yml`) chạy migration + seed trên PostgreSQL và
   RabbitMQ thật, `pytest` có coverage, kiểm tra OpenAPI khớp code, build frontend.
2. Review: ít nhất một thành viên; thay đổi hợp đồng API phải cập nhật `openapi.yaml`, CHANGELOG, Postman.
3. Migration database chỉ **thêm** (expand) trong cùng release với code dùng nó; xóa cột/bảng (contract) ở
   release sau khi không còn code cũ chạy.
4. Gắn tag `vX.Y.Z` trên `main`; build image (`docker compose --profile app build`) và triển khai; chạy smoke test = Postman collection (`newman`).
5. Rollback: triển khai lại tag trước; migration expand-only nên code cũ vẫn chạy được trên schema mới.

## 4. Vận hành và giám sát

| Tín hiệu | Nguồn | Ngưỡng cảnh báo gợi ý |
|---|---|---|
| Liveness / readiness | `GET /api/v1/health`, `/api/v1/health/ready` (kiểm tra DB) | readiness ≠ 200 trong 1 phút |
| Cảnh báo tính sẵn | `/api/v1/admin/system/status` → `alerts[]` (trang Admin → System status) | có cảnh báo `critical` |
| RED theo route | `routes[]`; Prometheus `GET /api/v1/metrics` (bật bằng `EMARKET_METRICS_TOKEN`) | 5xx > 1%, p95 > 1 s |
| Phụ thuộc, circuit | `dependencies[]` (search service, RabbitMQ), `circuits[]` | `down` hoặc circuit `open` |
| Outbox | `outbox.pending`, `oldest_pending_age_seconds`, `retried_pending` | tuổi > 60 s |
| Search fallback | Search service `GET /internal/v1/metrics` → `semantic_fallbacks` | tỷ lệ > 10% |
| Hàng đợi RabbitMQ | `queues[]` (độ sâu 3 hàng đợi + 3 DLQ), Management UI `:15672` | DLQ > 0 |
| Kiểm duyệt | `open_review_reports`, `open_product_reports` | tồn > 24 h |
| Truy vết | `X-Request-ID` trong response + log | — |

### Runbook khắc phục sự cố

| Triệu chứng | Kiểm tra | Xử lý |
|---|---|---|
| `/health/ready` 503 | PostgreSQL chạy? `DATABASE_URL` đúng? | Khởi động lại DB; API tự phục hồi kết nối |
| Search trả 503 (có `Retry-After` = circuit đang mở) | Search service `:8001/internal/v1/health`, cảnh báo `circuit_open` | Khởi động lại; circuit tự đóng sau lần thử thành công; catalog/checkout không bị ảnh hưởng |
| Cảnh báo `dead_letters` | Log worker tương ứng (lỗi gì sau 5 lần thử) | Sửa nguyên nhân rồi `python -m scripts.replay_dead_letters --queue <search\|homepage\|product-page>` (thử `--dry-run` trước) |
| Kết quả tìm kiếm kém, `semantic_fallbacks` tăng | CPU search service, model đã nạp? | Scale search service; kiểm tra cache truy vấn |
| Popular/Recommended không cập nhật | `outbox.pending` tăng, relay/worker log | Khởi động relay/worker; sự kiện đang chờ sẽ được gửi lại, consumer idempotent |
| Nhiều `429` | Route metrics 4xx | Xem có tấn công dò mật khẩu; điều chỉnh giới hạn |
| Dữ liệu demo hỏng | — | `python -m scripts.reset_demo --yes` rồi `rebuild_search_index --embeddings` |

## 5. Bảo trì sau triển khai

- Cập nhật phụ thuộc hàng tháng qua `uv lock --upgrade` + CI; theo dõi CVE.
- Sao lưu PostgreSQL hằng ngày bằng `scripts/backup_database.sh` (giữ 7 bản), thử khôi phục mỗi quý bằng
  `scripts/restore_database.sh`. Chi tiết vận hành: [11-Operations.md](11-Operations.md).
- Định kỳ đánh giá chất lượng tìm kiếm bằng `scripts.evaluate_search` khi đổi model hoặc thuật toán.
- Mỗi major mới phải kèm: bảng breaking change, lịch deprecation ≥ 6 tháng, hướng dẫn migration, test song song.
