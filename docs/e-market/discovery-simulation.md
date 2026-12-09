# Giả lập Popular và Recommended

Đã triển khai trên nhánh `feature/discovery-simulation`, từ `main` tại `d6a4f11`, ngày **09/12/2026**.
Mục tiêu là quan sát hành vi người mua làm thay đổi thứ tự sản phẩm và đo thời gian cập nhật qua pipeline hiện có.

Kết quả: **4 lượt Recommended và 3 lượt Popular thành công; 34 kiểm thử mục tiêu đều qua.** Một ca cố ý dừng worker được ghi nhận là thất bại do timeout, sau đó xác nhận event được xử lý khi worker khôi phục.

## 1. Hai phần hoạt động như thế nào?

```mermaid
flowchart LR
  A[Runner gọi API] --> B[Commerce ghi nghiệp vụ và outbox]
  B --> C[Relay]
  C --> D[RabbitMQ]
  D --> E[Homepage consumer]
  E --> F[Daily popularity counts]
  F --> G[Popular ranking mỗi 5 phút]
  E --> H[Yêu cầu làm mới profile]
  H --> I[Interest vector của từng buyer]
  I --> J[Recommended]
  G --> K[Popular]
```

**Popular** tổng hợp hành vi toàn hệ thống. Trong cửa sổ 30 ngày, mỗi ngày tính:

`unique viewers + 3 × unique cart adders + 10 × valid paid orders`.

Điểm giảm theo thời gian với half-life 7 ngày. Ranking được công bố ở các mốc UTC chia hết cho 5 phút. Counts có thể đã cập nhật nhưng API vẫn trả ranking của lần công bố trước.

**Recommended** dùng interest vector riêng của buyer, xây từ embedding sản phẩm và truy vấn tìm kiếm. Trọng số view/search/cart/order lần lượt là 1/2/3/5; trọng số order được chia giữa các sản phẩm dùng được trong đơn. Cửa sổ 60 ngày, half-life 14 ngày; vector cuối được chuẩn hóa.

| Hoạt động của buyer mới | Chế độ kỳ vọng sau khi worker xử lý |
| --- | --- |
| Chưa có hoạt động | `catalog`, sản phẩm hợp lệ theo ID tăng dần |
| Chỉ search | `catalog` |
| Xem một sản phẩm nhiều lần | `catalog` |
| Xem hai sản phẩm khác nhau có embedding dùng được | `personalized` |
| Thêm một sản phẩm có embedding vào giỏ | `personalized` |
| Bằng chứng hết hạn hoặc không còn vector dùng được | Fallback `catalog` theo điều kiện của hệ thống |

Không có ngưỡng “quá nhiều hành động thì về catalog”. Mỗi loại hành động xem/thêm giỏ chỉ được tính một lần cho cùng người dùng và sản phẩm trong cùng ngày UTC. Popular và interest nhận một số event giống nhau nhưng được tính độc lập.

## 2. Phần code đã thêm

```text
scripts/
├── simulate_discovery.py              # CLI, preflight, điều phối từng run
└── discovery_simulation/
    ├── __init__.py
    ├── client.py                     # Account/search/view/cart qua API
    ├── scenarios.py                  # Lịch hành vi và các mốc trước–sau
    ├── measurement.py                # Observer read-only, event/profile/counts/ranking, timeout
    └── reports.py                    # JSON, CSV và HTML trước–sau
tests/
├── test_discovery_simulation.py
└── fixtures/discovery_scenarios.json  # Sản phẩm thật, chọn trước khi xem ranking
```

Không thêm API công khai, bảng dữ liệu, model hoặc thuật toán xếp hạng mới. `client.py` giữ token/email tài khoản giả lập trong RAM; báo cáo không lưu mật khẩu, token, email hoặc raw vector.

`measurement.py` mở kết nối DB với `default_transaction_read_only=on`. Test xác nhận PostgreSQL từ chối cả một lệnh UPDATE không tác động dòng nào. Observer đối chiếu đúng ID và email của buyer vừa được API tạo để phát hiện cấu hình sai DB.

## 3. Dữ liệu và môi trường đo

- Seed hiện tại của E-Market: **3.000 sản phẩm**, 3.000 sản phẩm hợp lệ/còn hàng và **3.000 embedding MiniLM dùng được** tại preflight.
- Model có sẵn: `sentence-transformers/all-MiniLM-L6-v2`, revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, mean pooling tối đa 256 tokens, 384 chiều. Chỉ chạy inference/chuẩn bị embedding; không training/fine-tuning.
- Compose project riêng `emarket-simulation`; PostgreSQL `emarket_simulation_test` tại port **55439**; RabbitMQ port **5679**, vhost `discovery-simulation`.
- API **58000**, search service **58001**; relay, search worker và homepage worker chạy riêng với cùng cấu hình giả lập.
- Khi bắt đầu: pending outbox = 0; hai queue không có message ready. Worker dùng polling `basic_get`, nên `consumer_count=0` không tự chứng minh worker đang dừng.
- Không thay chu kỳ 5 phút của Popular hoặc chu kỳ kiểm tra profile khoảng 5 giây. Không reset DB dùng chung.

Fixture dùng source ID từ seed và kiểm tra chính xác tên/stock/embedding trước khi chạy. Các laptop mục tiêu là Lenovo Legion, GIGABYTE AERO, HP 15.6, ASUS ZenBook và Acer Aspire. LCD thay thế được ghi riêng là phụ kiện. Popular dùng Acer, khác sản phẩm được phát sinh view/cart trong kịch bản Recommended, để hai phép đo không làm nhiễu counts mục tiêu.

Đây là dữ liệu seed của repo mới, không phải thử nghiệm trên toàn bộ dữ liệu Tiki đã thu thập trước đây.

## 4. Kịch bản và kết quả đã chạy

### Recommended

Mỗi lượt tạo buyer mới rồi thực hiện: baseline → search → xem một món → lặp xem món đó → xem món thứ hai → thêm một món phù hợp vào giỏ. Một buyer mới khác kiểm tra trường hợp chỉ thêm giỏ; đồng thời đối chiếu profile của buyer trước không bị thay đổi. Lặp cart cũng không tăng thêm daily unique count của cùng buyer/sản phẩm/ngày.

| Run ID (UTC) | Event được xử lý (s) | Profile xong (s) | API personalized (s) | Laptop mục tiêu trong top 24 |
| --- | ---: | ---: | ---: | --- |
| `20261209T021445Z-5b4764db` | 2.020 | 6.041 | 6.761 | 0 -> 5 |
| `20261209T021529Z-ca203651` | 2.019 | 6.040 | 6.739 | 0 -> 5 |
| `20261209T021608Z-5c02ae0a` | 2.022 | 4.035 | 4.825 | 0 -> 5 |
| `20261209T022405Z-c7993064` | 2.020 | 4.033 | 4.780 | 0 -> 5 |

Các cột thời gian đo từ **HTTP ack của view thứ hai** đến lúc runner nhìn thấy trạng thái tương ứng. Event receipt được đối chiếu bằng event ID; profile phải xây xong revision đã yêu cầu. Cột API gồm cả thời gian request đọc/xếp hạng sản phẩm.

Ở cả bốn lượt, 5 laptop mục tiêu đã chọn trước tăng từ **0 lên 5 trong top 24**. Đây là số lượng trong tập mục tiêu nhỏ, không phải Precision/Recall trên toàn catalog. Những laptop khác ngoài tập mục tiêu vẫn có thể phù hợp.

Lượt đầu còn quan sát được query encoder trả 503 khi chưa sẵn sàng, sau đó worker retry và lấy embedding truy vấn thành công. Ba lượt đầu và lượt smoke cuối có điều kiện cache khác nhau; không coi chênh lệch vài giây là so sánh tốc độ mô hình.

### Popular

Mỗi lượt tạo 3 buyer mới. Mỗi buyer view Acer một lần và thêm Acer vào giỏ một lần: tổng cộng +3 unique viewers và +3 unique cart adders, tức **+12 điểm** khi cùng ngày UTC. Không có paid order trong kịch bản này.

| Run ID (UTC) | Counts cập nhật (s) | Ranking và API cập nhật (s) | Điểm sau publish | Vị trí Acer |
| --- | ---: | ---: | ---: | ---: |
| `20261209T021432Z-2b679805` | 2.042 | 32.266 | 12 | 1 |
| `20261209T021505Z-16c0efdf` | 2.047 | 294.430 | 24 | 1 |
| `20261209T022001Z-f0de9691` | 2.044 | 298.879 | 36 | 1 |

Điểm nền được giữ giữa các lượt, vì Popular là dữ liệu toàn hệ thống: 0 → 12 → 24 → 36. Baseline đầu chưa có hoạt động trả sản phẩm theo ID. Lượt đầu Acer vào top 24, vị trí 1; các lượt sau điểm tăng nhưng vẫn ở vị trí 1. Kết quả vị trí 1 là quan sát thực tế, không phải điều kiện hard-code của runner.

Counts được nhìn thấy sau khoảng 2 giây, trong khi ranking phải chờ publication. Lượt đầu chạy gần mốc công bố nên chờ ngắn; hai lượt sau gần một chu kỳ 5 phút. Runner kiểm tra cả điểm bằng công thức hiện tại, generation mới và `ranking_at` của API; không chỉ dựa vào timestamp đổi.

### Dừng và khôi phục worker

Ca `20261209T021722Z-9b1533ba` dừng đúng homepage worker của stack giả lập, tạo buyer mới và gửi search. Với timeout 5 giây, runner ghi **failed: timeout chờ homepage event**, thay vì coi `catalog` là thành công khi event chưa được xử lý.

Sau khi khởi động lại worker, cùng event `73043a2a-445d-4e79-9615-3f4a95afb91a` có processed receipt và profile được xây xong. Bằng chứng ở `fault-injection/<run_id>/recovery.json`.

Ca này chạy sau khi counts Popular lượt 2 đã được xử lý, trước mốc publish tiếp theo. Worker khôi phục khoảng 09:17 giờ Việt Nam và vẫn công bố ranking lúc 09:20. Cần lưu ý điều kiện này khi đọc lượt 2.

Hết hạn profile, hủy paid-order, vector lỗi và xử lý lại event còn được xác nhận bằng integration fixture trong các test hiện có. Không thay đồng hồ hoặc xóa cart evidence của buyer thật để tạo ca “chỉ còn order”.

## 5. Cách chạy lại

### Trên stack giả lập đã được chuẩn bị ở máy này

Sau khi đo xong, các service/container của stack này đã được dừng để giải phóng RAM. Database, model cache và artifacts vẫn giữ nguyên. Khi cần sinh hành vi mới, khởi động lại project `emarket-simulation` và 5 process ở hướng dẫn bên dưới với cùng `.env.simulation`. Xem HTML đã có không cần bật các service.

Mở PowerShell tại thư mục `E-Market`:

```powershell
# Nạp cấu hình local đã tạo và bị gitignore; không in nội dung file ra log.
Get-Content .env.simulation | ForEach-Object {
    $kv = $_ -split '=', 2
    [Environment]::SetEnvironmentVariable($kv[0], $kv[1], 'Process')
}

# Chỉ đọc: không tạo account, không sinh hành vi.
.\.venv\Scripts\python.exe -m scripts.simulate_discovery --dry-run

# Chạy từng phần; chỉ dùng khi API cũng trỏ đúng DB/broker riêng.
.\.venv\Scripts\python.exe -m scripts.simulate_discovery --scenario recommended --confirm-isolated
.\.venv\Scripts\python.exe -m scripts.simulate_discovery --scenario popular --confirm-isolated

# Chạy lần lượt hai phần, lặp 3 lượt.
.\.venv\Scripts\python.exe -m scripts.simulate_discovery --scenario all --runs 3 --confirm-isolated
```

Mỗi run tạo buyer mới. Không chạy đồng thời nhiều Popular runner tác động cùng sản phẩm: kiểm tra delta counts sẽ phát hiện hoạt động ngoài kịch bản. Tôn trọng giới hạn đăng ký 10 lượt/phút/IP; lỗi ghi không được tự động retry vì request có thể đã commit.

`--budget` là bộ lọc **giá từng sản phẩm** theo API Recommended, không phải tổng ngân sách giỏ hàng. Chọn budget còn bao phủ tập mục tiêu nếu muốn dùng phép kiểm tra cải thiện top K của fixture mặc định.

### Chuẩn bị trên máy khác

1. `uv sync --locked`. Dùng Docker Compose với project riêng và các biến port `EMARKET_DB_PORT=55439`, `EMARKET_AMQP_PORT=5679`, `EMARKET_RABBITMQ_UI_PORT=15679`; chạy `docker compose -p emarket-simulation up -d --wait`.
2. Tạo DB mới `emarket_simulation_test`. Áp lần lượt toàn bộ file trong `database/migrations/`, rồi seed `database/seeds/demo_product_catalog.sql` vào **DB mới này**. Không dùng script reset trên DB dùng chung.
3. Tạo vhost `discovery-simulation`, cấp quyền cho user RabbitMQ dùng trong `.env.simulation`.
4. Tạo `.env.simulation` theo `.env.example`, đổi DB/vhost/port đúng như mục 3; đặt `SEARCH_SERVICE_URL=http://127.0.0.1:58001` và JWT signing key ngẫu nhiên. File này bị gitignore.
5. Dùng cấu hình đó chạy `python -m scripts.rebuild_search_index --embeddings` để chuẩn bị MiniLM cùng product vectors. Chờ hoàn tất trước khi đo; lần tải model đầu cần mạng.
6. Khởi động các process dưới đây ở terminal riêng, đều nạp cùng `.env.simulation` bằng `uv run --locked --env-file .env.simulation ...`:

```text
uvicorn backend.app.main:app --host 127.0.0.1 --port 58000 --no-access-log
uvicorn backend.discovery.search.main:app --host 127.0.0.1 --port 58001 --no-access-log
python -m backend.messaging.relay
python -m backend.discovery.search.worker
python -m backend.discovery.homepage.worker
```

Sau đó chạy dry-run rồi mới sinh hành vi. Runner mặc định từ chối URL ngoài local, DB không có hậu tố `_simulation_test` hoặc vhost không đúng. Flag `--confirm-isolated` xác nhận người chạy đã kiểm tra cấu hình API/broker; không bỏ qua các kiểm tra local.

## 6. Đọc artifact

```text
artifacts/discovery-simulation/<run_id>/
├── manifest.json       # Phiên bản, cấu hình không bí mật, model và preflight
├── actions.jsonl       # Action, event ID, t_send/t_ack, thời gian request
├── before.json         # Baseline
├── after.json          # Các mốc sau hành vi và diagnostics
├── timings.csv         # Thời gian quan sát + cờ timeout
├── rank_changes.csv    # Thứ hạng trong trang trước/sau; trống nếu ngoài trang
├── comparisons.json    # Top-K overlap và số sản phẩm thuộc tập mục tiêu
├── checks.json
├── result.json
└── report.html         # Mở trực tiếp để xem hai cột và ảnh catalog
```

`report.html` hiển thị 8 vị trí đầu cho dễ trình bày; JSON/CSV giữ đầy đủ top 24 mặc định. Ảnh tải từ URL catalog nên cần mạng. Raw artifacts bị gitignore; giữ thư mục này nếu cần nộp bằng chứng. Có thể tạo lại HTML từ snapshot mà không gọi API hay sinh hành vi mới.

Run ID/timestamp server dùng UTC. Độ trễ dùng monotonic clock trong từng process runner; không trừ lẫn UTC và monotonic, hoặc giữa hai runner. HTTP ack không phải timestamp commit chính xác. Polling 2 giây cho profile/counts và 5 giây cho Popular khiến số đo là độ trễ **quan sát được**, không phải thời gian xử lý nội bộ chính xác. Code cuối dùng deadline chung từ ack cho các bước event/profile/API và không chấp nhận quan sát thành công sau deadline.

## 7. Kiểm thử và giới hạn

Đã chạy bộ kiểm thử mục tiêu với DB và vhost test riêng: **34 passed**. Có một cảnh báo deprecation từ FastAPI/Starlette test client; không làm test thất bại.

```powershell
python -m pytest tests/test_discovery_simulation.py tests/test_interest_profiles.py tests/test_recommended_api.py tests/test_popular_api.py tests/test_popularity_events.py -q
```

Để chạy các integration case, đặt `TEST_DATABASE_URL` tới DB riêng có hậu tố `_test`, khác `DATABASE_URL`, và `TEST_AMQP_URL` tới vhost test riêng có hậu tố `_test`, khác `AMQP_URL`. Test read-only riêng của runner yêu cầu DB có hậu tố `_simulation_test`; các fixture dùng schema tạm để cách ly.

Demo này chứng minh luồng hành vi, điều kiện fallback/personalized, tránh tính trùng, cập nhật độc lập và khả năng quan sát độ trễ. Tập laptop nhỏ, các buyer giả lập và vài lượt chạy chưa đủ kết luận độ phù hợp với mọi nhu cầu hoặc xây dựng p95/SLO. Popular còn giữ lịch sử giữa các lượt; không coi chúng là ba thí nghiệm dữ liệu nền bằng nhau.

Kịch bản chưa đo lượt mua qua API end-to-end; các ca paid-order/hủy đơn/hết hạn được kiểm chứng bằng fixture. Việc tối ưu search, huấn luyện mô hình, chất lượng tư vấn bundle hoặc sinh ảnh không nằm trong thay đổi này.

Tham chiếu: [plan](../../plan/feature-discovery-simulation-1.md), [Recommended](features.md), [RabbitMQ](Rabbit.md), [defer](defer.md).
