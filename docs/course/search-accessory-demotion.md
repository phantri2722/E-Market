# Search: hạ điểm phụ kiện của sản phẩm đang tìm

## Vấn đề

Khi người dùng gõ tên một loại sản phẩm (`laptop`, `monitor`, `pencil`), search trả về chủ yếu **phụ kiện** của nó.
Ví dụ với `laptop`: catalog có 8 laptop, nhưng top 10 chỉ có 1 chiếc. Chín vị trí còn lại là giá đỡ, màn hình thay
thế, túi chống sốc, miếng dán, balo laptop. Tương tự: `pencil` có gọt bút chì đứng hạng 1, `monitor` có giá treo,
`earbuds` có núm tai nghe thay thế.

**Nguyên nhân:** BM25 cho điểm cao những tên lặp từ khóa nhiều lần, và tên phụ kiện luôn nhắc tên thiết bị
("Laptop Stand, Laptop Stand Cooling Pad for Laptop"). MiniLM thật ra hiểu đúng: 4/5 kết quả đầu là laptop thật.
Nhưng khi gộp hai bảng xếp hạng (RRF) với trọng số ngang nhau, danh sách phụ kiện của BM25 vẫn chiếm phần lớn top 10.

## Vì sao cần sửa

Bộ đánh giá cũ (30 câu, NDCG@5 = 0,895) phần lớn là câu chép gần nguyên tên sản phẩm, nên không lộ ra lỗi này.
Thử với 50 câu ngắn kiểu người dùng hay gõ, có 28 câu tốt, còn 3 câu kém dù catalog có đủ hàng (`laptop`, `monitor`,
`bluetooth speaker`). Lỗi rơi đúng vào những câu ngắn phổ biến nhất của nhóm hàng điện tử, nên người dùng sẽ gặp ngay.

## Đã thử nghiệm

Không sửa code dự án; dùng script riêng chạy đúng chỉ mục và model của search service trên 50 câu phổ biến.

| Phương án | Kết quả |
|---|---|
| **W**: tăng trọng số MiniLM lên 0,7 | `laptop` 1 → 4/10, nhưng làm xáo trộn 43/50 câu và làm tệ đi `usb cable`, `bluetooth speaker`, `notebook` |
| **WA**: giữ trọng số cũ, **hạ điểm phụ kiện** | `laptop` 1 → 7/10, `pencil` hết gọt bút chì, `pen`/`earbuds`/`poster`/`towel` bớt phụ kiện. **33/50 câu giữ nguyên**, nhóm thời trang không đổi |
| WA lần đầu, chưa có điều kiện bảo vệ | `watch` tệ đi: catalog chỉ có dây đồng hồ, hạ hết thì rác lấp chỗ. Đã thêm điều kiện bảo vệ |
| **WAT**: WA + ngưỡng cosine + cộng điểm danh mục | `book` có thêm sách thật, `lamp` (không có hàng) từ 201 xuống 2 kết quả. Nhưng ngưỡng cosine không tách được "có hàng" với "không có hàng" (`book` 0,41 so với `toys` 0,43) |

## Thay đổi đã chọn: WA

- `backend/discovery/search/accessories.py` (mới): nhận diện phụ kiện của sản phẩm đang tìm và hạ điểm.
  - Một sản phẩm là phụ kiện khi: ngay sau từ khóa là danh từ phụ kiện ("**Laptop Stand**", "**Pencil Sharpener**"),
    hoặc có dạng "Case for …" mà từ khóa chưa xuất hiện trước đó, hoặc tên ghi "compatible with" / "replacement".
  - Không áp dụng khi chính câu tìm là phụ kiện (`phone case`, `laptop stand`).
  - **Điều kiện bảo vệ:** chỉ hạ khi trong 30 kết quả đầu còn ít nhất 8 sản phẩm không phải phụ kiện.
  - Bỏ qua các cụm từ quần áo như "short sleeve", "cover up", "stand collar".
- `ranking.py`: điểm RRF của phụ kiện nhân 0,5 rồi mới sắp xếp. Gợi ý khi đang gõ (preview) giữ nguyên.
- `index.py`: snapshot lưu thêm tên sản phẩm.
- Cấu hình bằng `EMARKET_SEARCH_ACCESSORY_PENALTY`: mặc định 0,5; đặt 1 để tắt.
- Test: `tests/test_search_accessories.py` (22 ca, không cần database).

## Kết quả

**50 câu phổ biến:** `laptop` 1 → 7 laptop thật trong top 10, `pencil` 6 → ~9, `pen`/`earbuds` +1–2.
33/50 câu không đổi. Chỉ ghi nhận 1 trường hợp nhận nhầm (một hộp đựng đồ ở câu `storage box`).

**Bộ 42 câu (`search-eval/queries-en.json`):** _đang cập nhật._

## Hạn chế và hướng tiếp theo

- Quy tắc viết cho tên sản phẩm tiếng Anh; catalog tiếng Việt cần bổ sung danh từ phụ kiện.
- Cộng điểm khi từ khóa trùng tên danh mục (sửa `book`) và hiện "Không tìm thấy" khi không có hàng: chưa đưa vào.
  Bước sau nên kết hợp cosine với việc từ khóa có xuất hiện trong tên sản phẩm hay không.
- Đánh giá ở trên do AI xem nhanh; cần người chấm theo quy trình Excel để có số liệu chính thức.
