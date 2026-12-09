# Báo cáo hiệu năng (T15)

Báo cáo đo tải hai cấu hình của search service: **không cache** (baseline) và **có cache vector truy vấn**
(improved). Số liệu gốc nằm trong [evidence/load/](evidence/load/); kịch bản tải là
[perf/locustfile.py](../../perf/locustfile.py).

## 1. Điều kiện thực nghiệm

| Hạng mục | Giá trị |
|---|---|
| Máy | Một laptop Linux, 16 luồng CPU, 15 GB RAM. Cùng máy chạy Locust, API, search service, relay, 3 worker, PostgreSQL, RabbitMQ và vài container của dự án khác |
| Dữ liệu | Catalog demo 3.000 sản phẩm (`scripts.reset_demo`), chỉ mục BM25 và vector MiniLM đã dựng sẵn |
| Tiến trình | API 1 worker uvicorn; search service 1 process, encoder truy vấn 1 luồng, timeout 0,25 s (preview 0,12 s) |
| Tải | **40 người dùng đồng thời**, tăng 10 người/giây (đủ 40 sau 4 s), chạy **120 s** mỗi cấu hình |
| Lệnh | `locust -f perf/locustfile.py --host http://127.0.0.1:8000 --headless -u 40 -r 10 -t 2m --csv docs/course/evidence/load/<tên>` |
| Hành vi người dùng | 80% khách vãng lai (`Shopper`): xem danh mục, catalog v2 có phân trang, chi tiết sản phẩm và review, gợi ý khi gõ rồi tìm kiếm, Popular. 20% người mua đã đăng nhập (`Buyer`): các thao tác trên cộng xem giỏ hàng, lịch sử đơn, Recommended. Nghỉ 1–3 s giữa các thao tác |
| Truy vấn | 12 truy vấn cố định, trộn tiếng Việt và tiếng Anh ("tai nghe bluetooth", "headphones", "nồi chiên", ...) |
| Khác biệt hai lần chạy | Baseline: `EMARKET_QUERY_CACHE_SIZE=0`. Improved: mặc định 2.048 vector |

Hai lần chạy cách nhau khoảng 2 phút, cùng dữ liệu và cùng máy.

## 2. Kết quả

### 2.1 Tổng hợp

| Chỉ số | Baseline (không cache) | Improved (có cache) |
|---|---:|---:|
| Tổng request | 4.707 | 4.466 |
| Lỗi | **0** | **0** |
| Throughput | 39,4 req/s | 37,3 req/s |
| p50 | 34 ms | 45 ms |
| p95 | 320 ms | 420 ms |
| p99 | 580 ms | 710 ms |
| Truy vấn tới search service | 1.109 | 1.123 |
| **Truy vấn rơi về keyword-only** (`semantic_fallbacks`) | **165 (14,9%)** | **2 (0,2%)** |
| Cache hit | 0 | 1.096 (97,6%) |

Nguồn: `baseline_stats.csv`, `improved_stats.csv`, `*-search-metrics.json`.

### 2.2 Theo route (ms)

| Route | Baseline p50 / p95 | Improved p50 / p95 | SLO p95 < 500 ms |
|---|---:|---:|---|
| `GET /api/v1/categories` | 21 / 140 | 27 / 250 | Đạt |
| `GET /api/v2/products` | 25 / 120 | 29 / 200 | Đạt |
| `GET /api/v2/products?after` | 22 / 91 | 24 / 180 | Đạt |
| `GET /api/v1/products/{id}` | 23 / 140 | 28 / 280 | Đạt |
| `GET /api/v1/products/{id}/reviews` | 20 / 97 | 23 / 210 | Đạt |
| `GET /api/v1/popular` | 42 / 330 | 52 / 390 | Đạt |
| `GET /api/v1/cart` | 35 / 170 | 37 / 340 | Đạt |
| `GET /api/v1/orders` | 44 / 340 | 34 / 160 | Đạt |
| `GET /api/v1/search` | 180 / 370 | 200 / 540 | Baseline đạt, improved vượt |
| `GET /api/v1/search/previews` | 220 / 560 | 250 / 690 | **Không đạt** |
| `GET /api/v1/recommended` | 57 / 1.100 | 240 / 1.500 | **Không đạt** (chỉ 27–29 mẫu) |

Báo cáo HTML của Locust: [baseline.html](evidence/load/baseline.html), [improved.html](evidence/load/improved.html).

## 3. Phân tích nút thắt

### 3.1 Encoder truy vấn một luồng (search, preview)

- Mỗi lần tìm kiếm phải chạy MiniLM để biến câu truy vấn thành vector. Search service chỉ có **một luồng**
  inference, để model không chiếm hết CPU của máy.
- Ở 40 người dùng, khoảng 9 truy vấn/giây (search + preview) xếp hàng chờ luồng đó. Truy vấn nào chờ quá
  0,25 s (preview: 0,12 s) bị cắt và chỉ dùng BM25.
- Lỗi này **không hiện ra ở status code hay latency**: người dùng vẫn nhận `200` trong thời gian chấp nhận được,
  chỉ là kết quả kém "hiểu nghĩa" hơn. Phải thêm counter `semantic_fallbacks` vào `/internal/v1/metrics` mới
  thấy được 14,9% truy vấn bị giảm chất lượng.
- Preview chậm nhất vì mỗi lần gọi trộn ba nguồn (tiền tố tên, BM25, MiniLM) và còn chạy truy vấn gợi ý danh mục.

### 3.2 Recommended xếp hạng trong Python

`list_recommended_products` (`backend/discovery/homepage/queries.py`) nạp **mọi sản phẩm còn hàng kèm vector
384 chiều** (khoảng 3.000 dòng), tính cosine với vector sở thích và sắp xếp trong Python ở mỗi request. Chi phí
tăng tuyến tính theo kích thước catalog, nên p95 vượt 1 giây dù route này ít được gọi.

### 3.3 Nhiễu đo

Mọi route, kể cả route không liên quan đến search (`categories`, `products/{id}`), đều chậm hơn ở lần chạy
thứ hai: ví dụ p95 của `products/{id}` tăng từ 140 lên 280 ms. Cache chỉ ảnh hưởng đến search, nên chênh lệch
này đến từ máy đo (Locust và toàn bộ hệ thống chạy chung một laptop cùng các container khác), không phải từ
thay đổi. Vì vậy **không kết luận được cache làm latency tốt hơn hay tệ hơn** từ hai lần chạy này.

## 4. Cải tiến đã làm: cache vector truy vấn

- **Thay đổi:** `BoundedQueryEncoder` (`backend/discovery/search/embeddings.py`) giữ LRU 2.048 vector truy
  vấn gần nhất. Truy vấn lặp lại lấy vector từ cache, không cần chờ luồng inference. Tắt bằng
  `EMARKET_QUERY_CACHE_SIZE=0`. Test: `tests/test_semantic_search.py`.
- **Kết quả đo được:** tỷ lệ rơi về keyword-only giảm từ **14,9% xuống 0,2%**. Gần như mọi truy vấn đều được
  xếp hạng lai đầy đủ. Đạt mục tiêu "< 10%" trong [09-API-as-a-Product.md](09-API-as-a-Product.md) §3.
- **Giới hạn của kết quả:**
  - Kịch bản chỉ có 12 truy vấn (cộng 12 tiền tố preview), nên tỷ lệ hit 97,6% là trường hợp thuận lợi. Người
    dùng thật gõ nhiều câu khác nhau hơn, nên hit thấp hơn. Tuy vậy truy vấn phổ biến luôn lặp lại nhiều.
  - Latency không cải thiện rõ (xem §3.3).

## 5. Đối chiếu SLO và việc tiếp theo

| SLO ([09](09-API-as-a-Product.md) §3) | Kết quả | Đánh giá |
|---|---|---|
| p95 route đọc phổ biến < 500 ms | Catalog, chi tiết, review, Popular, giỏ, đơn: 90–390 ms | Đạt |
| | Search 370–540 ms, preview 560–690 ms, Recommended 1,1–1,5 s | Chưa đạt |
| Tỷ lệ 5xx < 0,5% | 0 lỗi / 9.173 request | Đạt |
| Keyword-only < 10% | 0,2% khi có cache | Đạt |

Đề xuất theo thứ tự lợi ích / công sức:

1. **Recommended:** đẩy phép tính cosine vào PostgreSQL (pgvector) hoặc lưu sẵn danh sách gợi ý theo người mua,
   do profile worker cập nhật khi có sự kiện. Mục tiêu p95 < 300 ms.
2. **Preview:** debounce phía client (đã có) kết hợp cache theo tiền tố, hoặc bỏ phần ngữ nghĩa khi tiền tố
   ngắn hơn 4 ký tự.
3. **Encoder:** tăng số luồng inference theo số lõi CPU dành cho search service, hoặc chạy nhiều instance search
   sau load balancer (service vốn đã tách riêng và stateless phía truy vấn).
4. **Đo lại cho đúng điều kiện SLO:** chạy Locust trên máy khác với máy chủ, 50 người dùng, 3 phút, lặp mỗi cấu
   hình ít nhất 3 lần và báo cáo trung vị:

   ```sh
   EMARKET_QUERY_CACHE_SIZE=0 # khởi động lại search service cho baseline
   locust -f perf/locustfile.py --host http://127.0.0.1:8000 --headless -u 50 -r 10 -t 3m \
       --csv docs/course/evidence/load/baseline --html docs/course/evidence/load/baseline.html
   curl -s http://127.0.0.1:8001/internal/v1/metrics > docs/course/evidence/load/baseline-search-metrics.json
   ```
