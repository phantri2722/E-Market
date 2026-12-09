---
goal: 'Giả lập hành vi để quan sát Popular và Recommended trước–sau, đo độ trễ cập nhật'
version: '1.0'
date_created: '2026-12-09'
last_updated: '2026-12-09'
owner: 'Nhung'
status: 'Complete'
tags: ['simulation', 'popular', 'recommended', 'discovery']
---

# Introduction

Thực hiện trên nhánh `feature/discovery-simulation`, tạo từ `main` tại `d6a4f11`.
Kế hoạch xử lý mục **Buyer activity simulation for the first-release demo** trong
[defer.md](../docs/e-market/defer.md), mở rộng thành hai kịch bản quan sát độc lập:

1. **Popular:** hành vi của nhiều người dùng làm thay đổi thứ hạng phổ biến toàn hệ thống.
2. **Recommended:** hành vi của một người dùng làm thay đổi interest vector và thứ tự gợi ý của riêng họ.

Đã triển khai và đo xong ngày 09/12/2026: 4 lượt Recommended, 3 lượt Popular và một ca dừng/khôi phục worker.
Tài liệu giải thích và số đo được viết sau khi chạy, tại [discovery-simulation.md](../docs/e-market/discovery-simulation.md).
Không lặp lại công việc đánh giá chất lượng search mà thành viên khác đang phụ trách.

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

## 1. Requirements & Constraints

- **REQ-SIM-01:** Ghi lại Popular và Recommended trước–sau cùng thông tin sản phẩm, thứ hạng và chế độ `catalog`/`personalized`.
- **REQ-SIM-02:** Giả lập bằng API nghiệp vụ hiện có. Không ghi trực tiếp điểm Popular hoặc interest vector để tạo kết quả đẹp.
- **REQ-SIM-03:** Chứng minh người dùng không có hoặc chưa đủ hoạt động nhận `mode="catalog"`; khi đủ điều kiện và profile đã cập nhật, nhận `mode="personalized"`.
- **REQ-SIM-04:** Đo riêng thời gian ghi nhận hành vi, xử lý event, cập nhật profile, xuất bản Popular và kết quả nhìn thấy qua API.
- **REQ-SIM-05:** Chạy lặp lại được với tài khoản mới, dữ liệu đầu vào cố định và báo cáo có `run_id`.
- **CON-01:** Không thay thuật toán, ngưỡng đủ điều kiện hoặc chu kỳ cập nhật chỉ để demo nhanh hơn. Lỗi phát hiện được ghi riêng trước khi sửa.
- **CON-02:** Dùng database/broker local dành riêng cho giả lập; từ chối chạy mặc định khi địa chỉ không phải local. Không reset, xóa dữ liệu dùng chung hoặc sửa đồng hồ hệ thống.
- **CON-03:** Không train/fine-tune model mới. Tái sử dụng MiniLM và product embeddings của hệ thống; ghi rõ model/version và độ phủ embedding trước khi chạy.
- **CON-04:** Không lưu mật khẩu, bearer token, raw interest vector hoặc thông tin người dùng thật trong báo cáo được commit.

### Các quy tắc cần giữ đúng

| Nội dung | Hành vi hiện tại làm cơ sở kiểm tra |
| --- | --- |
| Popular và interest | Cùng nhận sự kiện hành vi nhưng tính riêng. Không lấy điểm Popular để xây interest vector. |
| Chưa đủ hoạt động | Chưa có hoạt động, chỉ search, hoặc chỉ xem một sản phẩm khác nhau: Recommended còn ở catalog nếu chưa có tín hiệu đủ điều kiện khác. |
| Đủ điều kiện | Trong 60 ngày UTC: xem hai sản phẩm khác nhau có embedding dùng được, hoặc một lần thêm giỏ, hoặc một shop order đã thanh toán hợp lệ. |
| Lặp hành động | Mỗi loại hành động xem/thêm giỏ chỉ được tính một lần cho cùng người dùng và sản phẩm trong cùng ngày UTC. Xem cùng một món nhiều lần không thành hai sản phẩm khác nhau. |
| Interest vector | View = 1; search = 2; cart = 3; một shop order có tổng trọng số 5. Half-life 14 ngày; chỉ dùng bằng chứng trong cửa sổ 60 ngày. |
| Popular | Unique views + 3 × unique cart adders + 10 × valid paid orders, suy giảm half-life 7 ngày trên cửa sổ 30 ngày. Công bố ranking theo mốc 5 phút UTC. |
| Tần suất profile | Worker kiểm tra profile đến hạn khoảng mỗi 5 giây; kế hoạch Recommended đặt mục tiêu cập nhật trong 1 phút khi các phụ thuộc khỏe. Đây là mục tiêu, chưa phải số đo của giả lập. |
| “= 0 / quá hành động” | Tách rõ 0 hành động, chưa đủ bằng chứng và vector có norm bằng 0. Hiện không có quy tắc quá nhiều hành động thì về catalog. Nếu ý leader là hành vi quá cũ, kiểm tra hết hạn ở ca riêng. |

## 2. Implementation Steps

| Task | Công việc và đầu ra | Trạng thái |
| --- | --- | --- |
| TASK-001 | Kiểm tra API, DB, RabbitMQ, relay, search service, search worker và homepage worker. Ghi phiên bản code, cấu hình, số sản phẩm hợp lệ/có embedding, queue backlog và dữ liệu Popular đang tồn tại. | Hoàn thành |
| TASK-002 | Chọn trước một nhu cầu có sản phẩm thật trong seed, ví dụ laptop nếu đủ dữ liệu. Lưu query tiếng Anh, ID sản phẩm thật, nhóm sản phẩm phù hợp và phụ kiện không phải máy vào scenario cố định. Không xem ranking rồi mới chọn bộ kỳ vọng. | Hoàn thành |
| TASK-003 | Tạo runner `scripts/simulate_discovery.py`: mỗi run có tài khoản mới, baseline, lịch hành động, polling có timeout, xuất JSON/CSV. Có chế độ kiểm tra cấu hình/dry-run trước khi ghi dữ liệu. | Hoàn thành |
| TASK-004 | Chạy kịch bản Recommended: baseline → search → xem một món/lặp view → xem món thứ hai → thêm giỏ. Chụp kết quả từng mốc, profile revision và thời điểm cập nhật. | Hoàn thành |
| TASK-005 | Chạy kịch bản Popular bằng nhóm tài khoản giả lập mới và số hành động hữu hạn. Ghi daily counts sau xử lý event; chờ lần công bố ranking theo lịch và so thứ tự mới. | Hoàn thành |
| TASK-006 | Kiểm tra các ca biên bên dưới, tách khỏi số đo đường chạy bình thường. Thêm test cho runner, không viết lại toàn bộ test search/recommendation sẵn có. | Hoàn thành |
| TASK-007 | Chạy lại tối thiểu 3 run cho mỗi kịch bản, lưu cả thành công/thất bại và báo cáo độ trễ. Không đổi thành p95/SLO tổng quát từ vài mẫu demo. | Hoàn thành |
| TASK-008 | Sau khi có bằng chứng, viết `docs/e-market/discovery-simulation.md`: cách chạy, luồng dữ liệu, số liệu, ảnh trước–sau, lỗi và giới hạn. Cập nhật trạng thái kế hoạch và defer khi đủ điều kiện nghiệm thu. | Hoàn thành |

## 3. Scenarios & Acceptance Checks

| Ca | Thao tác | Điều cần xác nhận |
| --- | --- | --- |
| R0 — Không hoạt động | Tạo buyer mới, đọc Recommended. | `mode=catalog`; thứ tự các sản phẩm hợp lệ theo ID tăng dần; không nhầm với Popular. |
| R1 — Chưa đủ hoạt động | Chỉ submit search, hoặc chỉ xem một sản phẩm nhiều lần. | Vẫn catalog. Phân biệt thiếu ngưỡng với worker chưa chạy hoặc thiếu embedding. |
| R2 — Đủ hai view | Xem hai sản phẩm khác nhau thuộc nhu cầu đã chọn. | Sau xử lý, profile dùng được và `mode=personalized`. So vị trí các sản phẩm kỳ vọng với baseline. |
| R3 — Một cart addition | Buyer mới thêm một món có embedding vào giỏ. | Đủ điều kiện mà không cần hai view trước đó; không để ca R2 làm nhiễu. |
| R4 — Khác sở thích | Hai buyer mới tương tác với hai nhu cầu khác nhau. | Hồ sơ tách biệt; kiểm tra mức phù hợp/thứ hạng, không bắt buộc hai danh sách luôn khác nhau. |
| R5 — Hành động lặp | Buyer lặp view/cart cùng món, cùng ngày. | Không tăng lặp daily counts/contribution đã được tính trước đó. Không kỳ vọng về catalog do “quá nhiều”. |
| R6 — Mua rồi hủy | Buyer chỉ đủ điều kiện nhờ một đơn thanh toán; sau đó hủy đơn hợp lệ. | Tín hiệu mua bị gỡ. Sau cập nhật ổn định, quay về catalog nếu không còn bằng chứng đủ điều kiện; Popular cập nhật theo lịch riêng. |
| R7 — Bằng chứng quá cũ/vector lỗi | Fixture độc lập cho bằng chứng ngoài 60 ngày, thiếu/sai model embedding hoặc vector không dùng được. | Kiểm tra fallback theo code; không đổi timestamp dữ liệu demo thật hoặc giả kết quả này là hành động UI. |
| P0 — Chưa có điểm | Database giả lập sạch hoặc fixture không có hoạt động. | Popular dùng catalog order. Nếu DB đã có điểm, ghi baseline thực tế, không gắn nhãn “0”. |
| P1 — Có hoạt động mới | Nhiều buyer giả lập tương tác với sản phẩm đã chọn, số lượng xác định trước. | Counts thay đổi trước; ranking mới xuất hiện sau publish. Tính điểm kỳ vọng và thứ hạng theo dữ liệu toàn bộ baseline, không bắt buộc món mục tiêu đứng đầu. |
| F1 — Worker dừng/khôi phục | Tạm dừng consumer trong môi trường riêng rồi khôi phục. | Sự kiện được giữ và xử lý tiếp. Timeout phải được báo, không ghi thành “không có sở thích”. |

Mọi ca giữ cùng bộ lọc, page size và ngân sách khi so trước–sau; kiểm tra giá/stock/status hiện tại.
Với Popular, luôn đọc trang đầu không kèm cursor cũ để thấy ranking mới.
Không kết luận đúng nhu cầu chỉ vì `mode=personalized`: cần kiểm tra sản phẩm thật và vị trí trong top K.

## 4. Measurement

- Dùng monotonic clock cho thời gian ở runner, UTC cho timestamp server; không trừ lẫn hai loại đồng hồ.
- Ghi `t_send`, `t_ack`, `t_profile_seen`, `t_personalized_seen`, `t_counts_seen`, `t_popular_seen`.
- Báo riêng thời gian request ghi và độ trễ quan sát sau `t_ack`. HTTP response không phải timestamp commit chính xác; worker có thể đã xử lý trước khi response về.
- Đối chiếu event ID, processed receipt, profile `requested_revision`/`built_revision`/`calculated_at` và ranking generation bằng chẩn đoán DB chỉ đọc trong môi trường giả lập. Timestamp mới một mình chưa chứng minh event mục tiêu đã được áp.
- Profile: poll khoảng 2 giây, timeout mặc định 60 giây. Popular: poll khoảng 5 giây, timeout 360 giây để bao phủ chu kỳ 5 phút và biên xử lý. Ghi timeout là chưa đạt/không quan sát được, không bỏ mẫu.
- Ghi rank trước/sau, top-K overlap, số món phù hợp trong top K với danh sách kỳ vọng đã chọn trước. Đây là bằng chứng demo nhỏ, không thay benchmark relevance độc lập.
- Báo cold/warm, thời gian chờ lịch Popular, backlog và điều kiện môi trường. Không so trực tiếp Popular với interest vector như cùng một chu kỳ.

## 5. Proposed Files & Outputs

- `scripts/simulate_discovery.py`: điều khiển API, polling, báo cáo; đã triển khai.
- `tests/test_discovery_simulation.py`: kiểm tra dry-run, ngưỡng, so thứ hạng, polling/timeout và chống lộ token.
- `artifacts/discovery-simulation/<run_id>/`: manifest cấu hình không bí mật, actions, before/after, timings và kết quả kiểm tra. Xác định ignore cho artifact thô trước khi triển khai.
- `docs/e-market/discovery-simulation.md`: đã tạo sau khi có kết quả đã kiểm chứng.

Runner dùng các endpoint hiện có cho account, search submission, product view, cart, checkout/cancel, Popular và Recommended.
Giữ đúng Origin, bearer/cookie và kiểu ID theo OpenAPI; mở chi tiết qua GET không được tự coi là đã ghi event view.

## 6. Cấu trúc code dự kiến

Đặt phần giả lập trong `scripts/`, vì đây là công cụ chạy demo/đo đạc, không phải một nghiệp vụ hay dịch vụ mới. Tái sử dụng API và worker hiện có; không tạo thêm API public, RabbitMQ queue, model AI hoặc bảng database chỉ cho giả lập.

```text
scripts/
├── simulate_discovery.py              # CLI, cấu hình, preflight, điều phối một run
└── discovery_simulation/
    ├── __init__.py
    ├── client.py                     # Gọi API nghiệp vụ, quản lý session/bearer
    ├── scenarios.py                  # Các bước của Popular và Recommended
    ├── measurement.py                # Snapshot, polling, đo thời gian, đối chiếu DB
    └── reports.py                    # Tính chênh lệch thứ hạng, ghi JSON/CSV

tests/
├── test_discovery_simulation.py       # Unit test với HTTP/clock/observer giả lập
└── fixtures/
    └── discovery_scenarios.json       # Nhu cầu, sản phẩm mục tiêu và kỳ vọng cố định

artifacts/discovery-simulation/<run_id>/
├── manifest.json                     # Commit, model version, cấu hình không bí mật
├── actions.jsonl                     # Hành động, ID tương quan, thời gian và kết quả
├── before.json                       # Popular/Recommended trước hành động
├── after.json                        # Kết quả sau khi đã quan sát cập nhật hoặc timeout
├── timings.csv                       # Thời gian từng run và trạng thái đạt/chưa đạt
└── rank_changes.csv                  # ID, tên, thứ hạng trước–sau, mức phù hợp đã định
```

Các đường dẫn trên là dự kiến; chưa tạo code hay artifact trong bước lập kế hoạch.

### Trách nhiệm và giao diện giữa các file

| File | Trách nhiệm | Đầu vào/đầu ra dự kiến |
| --- | --- | --- |
| `simulate_discovery.py` | Đọc CLI và biến môi trường, kiểm tra môi trường local, tạo run ID, chọn scenario và gọi các module. Không chứa thuật toán ranking. | `--scenario recommended/popular/all`, `--dry-run`, `--runs`, `--output-dir`; trả exit code khác 0 nếu ca bắt buộc thất bại hoặc timeout. |
| `client.py` | Một HTTP client có timeout và Origin đúng; đăng ký/đăng nhập buyer giả lập, submit search, ghi view, thêm giỏ, checkout/hủy đơn và đọc hai danh sách. Token chỉ giữ trong bộ nhớ. | Hành động có cấu trúc → response đã kiểm tra và thời gian request; lỗi không bị đổi thành kết quả catalog giả. Không retry mù các lệnh ghi; giữ ID/key gốc khi nghiệp vụ hỗ trợ idempotency. |
| `scenarios.py` | Tổ chức lịch hành động theo ca R0–R7, P0–P1, F1. Mỗi ca dùng đúng buyer và baseline, tránh lịch sử của ca trước làm sai điều kiện. | Scenario cố định + client + observer → kết quả từng giai đoạn và danh sách kiểm tra. |
| `measurement.py` | Chụp snapshot, đọc trạng thái chẩn đoán DB theo quyền chỉ đọc, chờ điều kiện có deadline, đo riêng profile và Popular. Đồng hồ/sleep có thể thay bằng fake trong test. | Điều kiện profile/revision hoặc ranking/counts → thời điểm nhìn thấy, snapshot cuối và nguyên nhân timeout. Không coi timestamp mới là đủ bằng chứng. |
| `reports.py` | Tính rank delta, top-K overlap và số sản phẩm phù hợp; ghi artifact sau khi loại thông tin nhạy cảm. | Snapshot và measurements → JSON/CSV; giữ cả ca lỗi, không bịa kết quả cho ca chưa hoàn thành. |
| `discovery_scenarios.json` | Lưu query tiếng Anh, ID sản phẩm thật, sản phẩm phù hợp/không phù hợp và lịch hành động được chốt trước. Có kiểm tra seed/model trước khi dùng. | Dữ liệu cấu hình thuần; không có code chạy, tài khoản thật hoặc secret. |

### Luồng điều phối

```text
CLI → kiểm tra môi trường và input → tài khoản mới → snapshot trước
    → scenario gọi API → outbox/relay/RabbitMQ/worker hiện có xử lý
    → observer chờ profile hoặc ranking mới → snapshot sau
    → tính chênh lệch và xuất báo cáo
```

Observer DB chỉ phục vụ kiểm chứng local; không đưa trường profile nội bộ ra API công khai. File báo cáo không nhận HTTP client hoặc session DB, nên có thể kiểm tra độc lập bằng snapshot nhỏ.

### Thứ tự code và kiểm thử

1. Làm CLI/dry-run và `client.py`; xác nhận đúng hợp đồng API trước khi sinh hành vi.
2. Làm `measurement.py`, gồm timeout và phân biệt cập nhật counts/profile/ranking.
3. Làm Recommended trước, rồi Popular; tái sử dụng client và observer, không nhân đôi mã điều khiển.
4. Làm `reports.py` và kiểm tra che secret; thêm ca unit test cho rank delta, polling hết hạn, lỗi HTTP và hành động lặp.
5. Chạy tích hợp trong môi trường riêng; thêm ca tích hợp vào cùng test file bằng fixture DB/broker hiện có, đánh dấu rõ điều kiện phụ thuộc. Chạy unit test không cần tải model hoặc bật toàn bộ hệ thống.
6. Chỉ khi giả lập và bằng chứng hoàn tất mới viết `docs/e-market/discovery-simulation.md`.

Nếu thực tế cần thêm instrumentation vào backend, ghi rõ file, lý do và ảnh hưởng trong plan trước khi sửa. Ưu tiên tận dụng dữ liệu/log có sẵn, không thay đổi hành vi nghiệp vụ để phục vụ phép đo.

## 7. Dependencies & References

- [Deferred simulation](../docs/e-market/defer.md#buyer-activity-simulation-for-the-first-release-demo)
- [Recommended plan](feature-recommended-1.md) · [Popular plan](feature-popular-1.md)
- [Discovery features](../docs/e-market/features.md) · [RabbitMQ](../docs/e-market/Rabbit.md)
- [Requirements](../docs/e-market/Requirements.md): REQ-08, REQ-09, REQ-23, REQ-27–31.
- API: [public OpenAPI](../docs/e-market/openapi.yaml).

## 8. Completion Criteria

- Hai kịch bản chạy lặp lại được trên môi trường riêng và có bằng chứng trước–sau.
- Giải thích được catalog fallback, điều kiện personalized, và sự độc lập của Popular/profile.
- Có thời gian cập nhật đo được hoặc nguyên nhân timeout rõ ràng; không có số đo bịa hoặc bỏ ca thất bại.
- Không thay đổi dữ liệu người dùng thật, thuật toán hoặc chu kỳ mặc định để che lỗi.
- Chỉ sau đó hoàn thành tài liệu docs và đánh dấu hạng mục defer tương ứng.

## 9. Kết quả triển khai — 09/12/2026

- TASK-001–008 đã hoàn thành. Bộ kiểm thử mục tiêu có **34 tests passed**; bốn lượt Recommended và ba lượt Popular đều thành công.
- Runner/client/observer/report/scenario fixture theo đúng cấu trúc mục 6. Observer bị PostgreSQL bắt buộc read-only, có test xác nhận lệnh ghi bị chặn.
- Thêm `report.html` trong mỗi thư mục run: hiển thị hai cột trước–sau, ảnh catalog, giá và kết quả kiểm tra. `reports.py` tạo HTML từ snapshot đã loại secret; không thêm API hay frontend production. Có test escape HTML/chặn image URL ngoài HTTP(S).
- Stack riêng: Compose project `emarket-simulation`, DB `emarket_simulation_test`, vhost `discovery-simulation`, ports 55439/5679/58000/58001. Dùng seed 3.000 sản phẩm và đủ 3.000 embedding MiniLM hợp lệ. Không training hoặc thay thuật toán.
- R0–R5 và P1 chạy bằng API thật. P0 được quan sát ở baseline đầu chưa có hoạt động, đồng thời có test Popular fallback hiện có.
- R6 không tạo buyer “chỉ có order” qua checkout thông thường vì thêm giỏ đã tạo cart evidence. Việc loại bỏ tín hiệu order/hết hạn được kiểm chứng bằng integration fixture hiện có trong `test_interest_profiles.py`, không xóa lịch sử buyer demo.
- R7 được kiểm chứng bằng fixture vector/hết hạn. F1 được kiểm chứng cả bằng broker test và dừng/khởi động lại homepage worker thật: runner ghi timeout, event vẫn được xử lý sau khi khôi phục.
- Ca F1 diễn ra sau khi counts Popular lượt 2 đã được xử lý, trước mốc công bố tiếp theo; worker khôi phục lúc 09:17, ranking tiếp tục công bố lúc 09:20. Tài liệu kết quả ghi rõ điều kiện này.
- Raw artifacts, HTML và cấu hình local bị gitignore; docs giữ số liệu tóm tắt và run IDs. Không có token, mật khẩu hoặc raw interest vector trong báo cáo.

Xem [hướng dẫn chạy và kết quả](../docs/e-market/discovery-simulation.md) để đọc số đo, giới hạn và cách tái hiện.
