# Vận hành: độ tin cậy, giám sát, triển khai

**Phiên bản:** API 1.4.0 · **Ngày:** 2026-12-10 · Bổ sung cho [07-Security-Review.md](07-Security-Review.md) (rate limit)
và [08-API-Lifecycle.md](08-API-Lifecycle.md) §4 (giám sát, runbook). Mọi thay đổi giữ nguyên stack và không thêm
thư viện.

## 1. Bảng tổng hợp

| Hạng mục | Trước | Hiện tại | Ở đâu | Kiểm chứng |
|---|---|---|---|---|
| **Circuit breaker** | Không có: search service treo → mỗi request chờ đủ timeout 4 s | Sau 5 lỗi liên tiếp mở mạch 30 s: trả `503` ngay kèm `Retry-After`, rồi cho **một** request thử (half-open) | `backend/app/circuit_breaker.py`, `discovery/search/routes.py` | `test_operations.py` (3 ca) |
| **Rate limit** | Đăng nhập/đăng ký, báo cáo, trợ lý | Thêm `/search` 120/phút, `/search/previews` 300/phút, checkout 30/phút; `429` + `Retry-After` | `rate_limit.py`, `search/routes.py`, `orders/routes.py` | `test_search_previews_and_checkout_are_rate_limited` |
| **HTTP cache** | Mọi response `no-store` | Dữ liệu công khai có `ETag` yếu + `304 Not Modified`; danh mục `public, max-age=60`; sản phẩm/review `public, no-cache` (luôn xác nhận lại nên giá/tồn kho không cũ); dữ liệu riêng tư vẫn `no-store` | `backend/app/http_cache.py` | 2 ca + kiểm tra thực tế (`304`) |
| Retry + backoff | Relay `2^n` tới 60 s; consumer 5 lần (1, 2, 4, 8 s) rồi DLQ | Giữ nguyên, thêm **công cụ replay DLQ** | `scripts/replay_dead_letters.py` | `test_replay_moves_dead_letters_back…` (broker thật) |
| Timeout | DB 3 s; search 4 s (connect 0,5 s); encoder 0,25 s | Giữ nguyên; probe phụ thuộc 1–1,5 s | `database.py`, `dependencies_health.py` | — |
| **Health / phụ thuộc** | `/health` (liveness), `/health/ready` (DB) | Admin status kiểm tra thêm search service, RabbitMQ, độ sâu 6 hàng đợi và DLQ, trạng thái circuit | `dependencies_health.py`, `admin/service.py` | `test_system_status_reports_dependencies…` |
| **Cảnh báo** | Chỉ có số liệu, người xem tự đánh giá | Danh sách cảnh báo tính sẵn (critical/warning), hiển thị ở trang Admin → System status | `build_alerts` | `test_build_alerts_flags…` |
| **Log** | Có format `request_id=… route=…` nhưng **API không in ra** (root logger chưa cấu hình dưới uvicorn) | Cấu hình chung cho API, relay, 3 worker; `EMARKET_LOG_FORMAT=json` cho log collector, trường `request_id`, `route`, `status`, `duration_ms` thành khóa JSON | `backend/app/logging_setup.py` | `test_access_log_carries_request_fields`, `test_json_log_lines…` |
| **Metrics** | RED trong bộ nhớ, chỉ xem qua admin | Thêm `GET /api/v1/metrics` định dạng Prometheus (counter, histogram, trạng thái circuit), bảo vệ bằng token | `backend/app/prometheus.py` | `test_prometheus_metrics_need_a_configured_token` |
| **Tắt êm** | SIGTERM giết tiến trình giữa vòng lặp | SIGTERM → thoát sạch như Ctrl+C, đóng kết nối broker, message chưa ack được giao lại | `backend/app/shutdown.py` | ca unit + relay thật thoát mã 0 |
| **Đóng gói / triển khai** | Chỉ compose cho PostgreSQL, RabbitMQ | `Dockerfile` backend (một image cho 6 tiến trình, user không root, healthcheck), `frontend/Dockerfile` (nginx), profile compose `app` | `Dockerfile`, `compose.yaml`, `frontend/docker/nginx.conf` | `docker compose --profile app up` chạy đủ 9 container, kiểm tra qua nginx :8080 (mục 10) |
| **Sao lưu** | Chỉ khuyến nghị trong tài liệu | `scripts/backup_database.sh` (pg_dump custom, kiểm tra dump, giữ 7 bản), `restore_database.sh` (xác nhận tên DB) | `scripts/` | chạy thật: dump 15 MB, `pg_restore --list` OK, xoay vòng đúng |
| Truy vết | `X-Request-ID` | Giữ nguyên; có trong log JSON | — | — |

## 2. Circuit breaker cho search service

```
closed ──5 lỗi liên tiếp──▶ open ──30 s──▶ half_open ──thành công──▶ closed
                              ▲                 │
                              └─────thất bại────┘
```

- Lỗi tính là: timeout, lỗi kết nối, response sai schema. Breaker nằm ở phía API (bên gọi) nên bảo vệ cả
  `/search`, `/search/previews` và xếp hạng của trợ lý (trợ lý vẫn rơi về xếp hạng theo từ khóa).
- Khi mở: `503 {"detail": "Search temporarily unavailable"}` + `Retry-After: <giây còn lại>`, không gọi mạng.
- Cấu hình: `EMARKET_SEARCH_BREAKER_FAILURES` (5), `EMARKET_SEARCH_BREAKER_RESET_SECONDS` (30).
- Quan sát: admin status → `circuits[]`; Prometheus `emarket_circuit_state` (0/1/2),
  `emarket_circuit_rejected_calls_total`.

## 3. Rate limit

| Endpoint | Giới hạn mặc định / phút / địa chỉ | Biến môi trường |
|---|---|---|
| Đăng nhập, đăng ký, đổi mật khẩu | 10 | — |
| Báo cáo review/sản phẩm | 20 | — |
| Trợ lý | 30 | — |
| `GET /api/v1/search` | 120 | `EMARKET_SEARCH_RATE_LIMIT` |
| `GET /api/v1/search/previews` (gõ từng phím) | 300 | `EMARKET_PREVIEW_RATE_LIMIT` |
| `POST /api/v1/checkouts` | 30 | `EMARKET_CHECKOUT_RATE_LIMIT` |

Bộ đếm cửa sổ cố định, trong bộ nhớ từng process. **Khi chạy Locust** (mọi người dùng ảo chung một IP) cần
nâng `EMARKET_SEARCH_RATE_LIMIT`, nếu không kết quả đo sẽ là `429` chứ không phải độ trễ.

## 4. HTTP caching

| Tài nguyên | `Cache-Control` | Lý do |
|---|---|---|
| `GET /api/v1/categories` | `public, max-age=60` | Hiếm thay đổi; trễ tối đa 1 phút chấp nhận được |
| `GET /api/v{1,2}/products`, `/products/{id}`, `/products/{id}/reviews` | `public, no-cache` + `ETag` | Giá và tồn kho phải luôn đúng: client luôn hỏi lại, nhưng nếu không đổi chỉ nhận `304` rỗng |
| Giỏ, đơn, tài khoản, seller, admin, search, popular, recommended | `no-store` | Riêng tư hoặc cá nhân hóa |

`ETag` là SHA-256 của nội dung (weak); so khớp `If-None-Match` theo RFC 9110 (danh sách, `*`, so sánh yếu).
Response `304` lặp lại `ETag`, `Cache-Control`, `Deprecation`/`Sunset`/`Link` (v1) và `X-Request-ID`.
Lưu ý: tiết kiệm băng thông và công render phía client; server vẫn truy vấn DB để tính ETag.

## 5. Giám sát và cảnh báo

**Admin → System status** (`GET /api/v1/admin/system/status`) trả `dependencies`, `queues`, `circuits`, `alerts`:

| Mã cảnh báo | Mức | Điều kiện |
|---|---|---|
| `<dependency>_down` / `_degraded` | critical / warning | Search service hoặc RabbitMQ không tới được / thiếu hàng đợi |
| `circuit_open` | critical | Circuit đang mở |
| `outbox_backlog` | critical | Sự kiện chưa gửi cũ hơn 60 s |
| `dead_letters` | warning | DLQ có message (kèm hướng dẫn replay) |
| `server_error_rate` | critical | Route có ≥ 20 request và tỷ lệ 5xx ≥ 1% |

Readiness (`/health/ready`) **cố ý chỉ kiểm tra DB**: search và broker hỏng không làm catalog/checkout hỏng
(outbox giữ sự kiện), nên không được rút API khỏi load balancer vì chúng.

**Prometheus:** đặt `EMARKET_METRICS_TOKEN`, rồi cấu hình scrape:

```yaml
scrape_configs:
  - job_name: emarket-api
    metrics_path: /api/v1/metrics
    authorization: {credentials: "<EMARKET_METRICS_TOKEN>"}
    static_configs: [{targets: ["api:8000"]}]
```

Gợi ý luật: `sum(rate(emarket_http_errors_total{class="5xx"}[5m])) / sum(rate(emarket_http_requests_total[5m])) > 0.01`;
`histogram_quantile(0.95, sum by (le, route) (rate(emarket_http_request_duration_seconds_bucket[5m]))) > 1`;
`emarket_circuit_state == 2`. Không đặt token thì endpoint trả `404` (không lộ thông tin).

**Log JSON** (`EMARKET_LOG_FORMAT=json`, mặc định trong Docker):

```json
{"time": "2026-12-10T16:37:30.244+00:00", "level": "INFO", "logger": "emarket.access",
 "message": "request_id=a4ef… method=GET route=/api/v1/categories status=304 duration_ms=3.4",
 "request_id": "a4ef…", "method": "GET", "route": "/api/v1/categories", "status": 304, "duration_ms": 3.4}
```

Log chỉ ghi template route, không ghi query string (không lộ từ khóa tìm kiếm).

## 6. Xử lý dead-letter

Sau 5 lần thất bại, sự kiện vào `*.events.dead`. Khi đã sửa nguyên nhân:

```sh
uv run --locked --env-file .env python -m scripts.replay_dead_letters --queue search --dry-run
uv run --locked --env-file .env python -m scripts.replay_dead_letters --queue search --limit 100
```

Mỗi message được chép về hàng đợi chính với bộ đếm lần thử đặt lại 1, và **chỉ ack trên DLQ sau khi RabbitMQ
xác nhận bản chép** (publisher confirm), nên không mất sự kiện. Consumer idempotent theo `event_id`, replay hai
lần không gây đếm trùng. `--queue`: `search`, `homepage`, `product-page`.

## 7. Triển khai bằng Docker

```sh
cp .env.example .env   # đặt EMARKET_JWT_SIGNING_KEY
docker compose --profile app up -d --build
# Storefront + API: http://127.0.0.1:8080 · Swagger: http://127.0.0.1:8080/docs
docker compose --profile app exec api /opt/venv/bin/python -m scripts.reset_demo --yes
```

- Một image backend cho API, search service, relay, 3 worker; nginx phục vụ frontend và proxy `/api`.
  Asset Vite có hash nên cache `immutable` 1 năm; `index.html` `no-cache`.
- Chỉ nginx publish cổng (127.0.0.1:8080); API/search không lộ ra ngoài. Model AI lưu ở volume `models`.
- `docker compose up -d` (không profile) vẫn như cũ: chỉ PostgreSQL + RabbitMQ cho phát triển.
- `stop_grace_period: 20s` + xử lý SIGTERM: `docker compose stop` cho worker hoàn tất message đang xử lý.

## 8. Sao lưu và khôi phục

```sh
scripts/backup_database.sh             # backups/emarket-YYYYmmdd-HHMMSS.dump, giữ 7 bản mới nhất (KEEP=…)
scripts/restore_database.sh backups/emarket-20261210-163232.dump   # hỏi lại tên DB trước khi ghi đè
```

Dump được kiểm tra bằng `pg_restore --list` trước khi xoay vòng bản cũ, và file dở dang bị xóa khi lỗi. Đặt
cron hằng ngày (ví dụ `0 2 * * *`) và chép thư mục `backups/` ra ngoài máy; thử khôi phục mỗi quý. Sau khôi
phục chạy `python -m scripts.rebuild_search_index --embeddings`.

## 9. Giới hạn còn lại

| Giới hạn | Ảnh hưởng | Hướng xử lý |
|---|---|---|
| Rate limit và circuit breaker nằm trong bộ nhớ từng process | Nhiều instance → giới hạn nhân theo số process; mỗi instance tự mở mạch | Redis/PostgreSQL hoặc API gateway |
| Backoff của consumer là `sleep` trong worker (1–8 s) | Một message lỗi chặn hàng đợi tới 15 s | Hàng đợi retry có TTL (thuộc mã worker AI, chưa đổi để không ảnh hưởng phần AI) |
| Cảnh báo tính khi mở trang admin, không tự gửi | Không ai xem thì không ai biết | Prometheus Alertmanager dùng `/api/v1/metrics` |
| Metrics theo từng process | Reset khi khởi động lại | Prometheus lưu chuỗi thời gian |
| Chưa có distributed tracing | Chỉ nối request qua `X-Request-ID` | OpenTelemetry (cần thêm thư viện) |
| Profile Docker `app` đã chạy thử thủ công, chưa có trong CI | Lỗi đóng gói chỉ lộ khi triển khai | Thêm job compose smoke test |

## 10. Kiểm chứng trên hệ thống chạy thật (2026-12-10)

Chạy `docker compose --profile app up -d --build`, gọi qua nginx `http://127.0.0.1:8080`:

| Kịch bản | Kết quả |
|---|---|
| `GET /api/v1/health/ready` | `{"status":"ready","version":"1.4.0"}` |
| `/`, `/popular` (SPA) | 200 |
| `GET /api/v2/products?limit=2` | 200, `Cache-Control: public, no-cache`, `ETag: W/"…"`; gửi lại với `If-None-Match` → 304 |
| Admin status khi mọi thứ chạy | `dependencies` đều `ok`, 6 hàng đợi 0 message, circuit `closed`, `alerts: []` |
| `docker compose stop search` rồi gọi `/api/v1/search` 7 lần | Lần 1–5: 503 (lỗi kết nối, ~20 ms); lần 6–7: 503 **không gọi mạng** (~6 ms), `Retry-After: 30` |
| Admin status lúc đó | `critical search-service_down`, `critical circuit_open` |
| `docker compose stop search-worker` | Log `shutdown_requested signal=SIGTERM`, container dừng sạch |
| Relay chạy ngoài Docker, `kill -TERM` | Thoát mã 0 |
| Log container API | Mỗi dòng là JSON có `request_id`, `route`, `status`, `duration_ms` |

Kiểm thử tự động: **150 ca pass** (14 ca mới trong `tests/test_operations.py`), độ phủ backend 90%
(5.451 câu lệnh) — xem [05-Test-Report.md](05-Test-Report.md).
