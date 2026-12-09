# Search: hạ điểm phụ kiện của sản phẩm đang tìm

## Vấn đề

Khi người dùng gõ tên một loại sản phẩm (`laptop`, `pencil`, `earbuds`), search trả về chủ yếu **phụ kiện** của nó.
Với `laptop`: catalog có 8 laptop, nhưng top 10 chỉ có 1 chiếc. Chín vị trí còn lại là giá đỡ, màn hình thay thế,
túi chống sốc, miếng dán, balo laptop. Tương tự: `pencil` có gọt bút chì đứng hạng 1, `earbuds` có núm tai nghe thay
thế đứng hạng 1, `pen` có bút cảm ứng S Pen đứng hạng 1.

**Nguyên nhân:** BM25 cho điểm cao những tên lặp từ khóa nhiều lần, và tên phụ kiện luôn nhắc tên thiết bị
("Laptop Stand, Laptop Stand Cooling Pad for Laptop"). MiniLM thật ra hiểu đúng: 4/5 kết quả đầu là laptop thật.
Nhưng khi gộp hai bảng xếp hạng (RRF) với trọng số ngang nhau, danh sách phụ kiện của BM25 vẫn chiếm phần lớn top 10.

## Vì sao cần sửa

Bộ đánh giá cũ (30 câu, NDCG@5 = 0,895) phần lớn là câu chép gần nguyên tên sản phẩm, nên không lộ ra lỗi này.
Lỗi rơi đúng vào những câu ngắn phổ biến nhất của nhóm hàng điện tử và văn phòng phẩm, nên người dùng sẽ gặp ngay.

## Quá trình thử nghiệm

Bước 1 dùng script riêng mô phỏng xếp hạng. Bước 2 và 3 chạy trên code thật của search service.

| Bước | Thử gì | Kết quả |
|---|---|---|
| 1 | Tăng trọng số MiniLM lên 0,7 | `laptop` 1 → 4/10, nhưng xáo trộn 43/50 câu, làm tệ đi `usb cable`, `bluetooth speaker`, `notebook`. **Loại** |
| 1 | Giữ trọng số cũ, **hạ điểm phụ kiện** | `laptop` 1 → 7/10, nhóm thời trang không đổi. **Chọn** |
| 1 | Thêm ngưỡng cosine để báo "không tìm thấy" | Không tách được "có hàng" với "không có hàng" (`book` 0,41 so với `toys` 0,43). **Để sau** |
| 2 | Chạy bản sửa trên bộ 42 câu | Lộ lỗi: mất hết balo ở `bakcpack for school` ("Backpack **for** Girls" bị coi là phụ kiện), mất "Crossbody **Bag**" ở `crossbody pruse`, hạ "Phone **Stand**" dù người dùng hỏi đúng giá đỡ điện thoại |
| 3 | Chỉ áp dụng cho câu ≤ 2 từ có nghĩa; chỉ xét danh từ chính của câu và 10 từ đầu của tên sản phẩm | Hết các lỗi trên, `laptop` lên lại 6/10 |

## Thay đổi

- `backend/discovery/search/accessories.py` (mới). Một sản phẩm bị coi là phụ kiện khi thỏa một trong ba điều:
  - ngay sau **danh từ chính** của câu tìm là một danh từ phụ kiện, trong khoảng 10 từ đầu của tên
    ("**Laptop Stand**", "**Pencil Sharpener**");
  - có dạng "Case for …" / "Holder for …" mà từ khóa chưa xuất hiện trước đó;
  - tên ghi "compatible with" hoặc "replacement".
- Không áp dụng khi:
  - câu tìm có hơn 2 từ có nghĩa (câu mô tả nhu cầu);
  - câu tìm chính là phụ kiện (`phone case`);
  - 30 kết quả đầu còn ít hơn 8 sản phẩm không phải phụ kiện (ví dụ `watch`, vì catalog chỉ có dây đồng hồ).
- `ranking.py`: điểm RRF của phụ kiện nhân 0,5 rồi mới sắp xếp. Gợi ý khi đang gõ giữ nguyên.
- `index.py`: snapshot lưu thêm tên sản phẩm.
- Cấu hình `EMARKET_SEARCH_ACCESSORY_PENALTY`: mặc định 0,5; đặt `1` để tắt.
- Test: `tests/test_search_accessories.py`, 28 ca, không cần database.

## Kết quả (bản cuối, chạy trên code thật, so với trước khi sửa)

| Bộ câu | Số câu đổi top 10 | Trong các câu đổi có hàng phù hợp: Precision@10 | NDCG@10 | Tốt hơn / tệ hơn |
|---|---:|---:|---:|---:|
| 42 câu (`search-eval/queries-en.json`) | 7/42 | 6,8 → **7,4** | 0,885 → **0,944** | 5 / 0 |
| 50 câu phổ biến | 16/50 | 6,1 → **7,1** | 0,809 → **0,946** | 10 / 2 |

Các thay đổi rõ nhất:

| Câu | Precision@10 | Kết quả đứng đầu |
|---|---:|---|
| `laptop` | 1 → **6** | Giá đỡ laptop → Acer Aspire 3 |
| `pencil` | 6 → **9** | Gọt bút chì → bộ bút chì than |
| `pen` | 8 → **10** | Bút cảm ứng S Pen → bút bi |
| `earbuds` | 7 → 8 | Núm tai nghe → tai nghe không dây |

Hai câu tệ đi chỉ ở phần lấp chỗ cuối danh sách (NDCG giảm khoảng 0,02):
- `tablet`: ốp máy tính bảng bị thay bằng giá đỡ điện thoại;
- `keyboard`: miếng phủ bàn phím bị thay bằng đồ không liên quan.

Toàn bộ nhóm thời trang, túi, đồ nhà cửa và mọi câu mô tả nhu cầu đều không đổi.

*Điểm 0–3 cho từng sản phẩm do AI chấm theo ý định của câu, chỉ chấm các câu có thay đổi. Cần người chấm theo quy
trình Excel trong `search-eval/HUONG-DAN.md` để có số liệu chính thức.*

## Hạn chế và hướng tiếp theo

- Quy tắc viết cho tên sản phẩm tiếng Anh; catalog tiếng Việt cần bổ sung danh từ phụ kiện.
- Phần lấp chỗ khi catalog ít hàng (`tablet`, `mouse`) vẫn là hàng không liên quan. Cần cách hiện "không tìm thấy"
  hoặc cắt bớt kết quả kém, kết hợp cosine với việc từ khóa có trong tên sản phẩm hay không.
- Cộng điểm khi từ khóa trùng tên danh mục (sửa được `book`) đã thử nhưng chưa đưa vào.
