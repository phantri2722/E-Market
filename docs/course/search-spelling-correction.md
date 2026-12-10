# Search: sửa lỗi chính tả trong câu tìm kiếm

## Vấn đề

Khi người dùng gõ sai một chữ (`aptop`, `sneekers`, `keybord`), search trả về hàng không liên quan. Ví dụ
`aptop` không ra chiếc laptop nào. Lỗi đến từ cả hai nửa của search:

- **BM25** chỉ khớp đúng từng từ. Từ gõ sai không có trong catalog nên BM25 không trả về gì.
- **MiniLM** cắt từ lạ thành nhiều mảnh (`ap` + `##top`…), và các mảnh này mang nghĩa khác hẳn. Có lúc MiniLM
  vẫn đoán đúng (`hoodi`, `earbds`), nhưng phần lớn là không.

Cả 28 từ gõ sai thường gặp mà mình kiểm tra (`aptop`, `labtop`, `moniter`, `walet`, `jeens`…) đều không có trong
catalog. Bộ 42 câu cũng có 6 câu gõ sai kiểu này.

## Cách sửa

Trước khi tìm, mỗi từ trong câu được so với **các từ có trong tên sản phẩm**:

- Chỉ sửa một từ khi nó không có ở đâu trong catalog (tên, thương hiệu, danh mục, mô tả). Từ có thật thì giữ nguyên.
- Độ lệch tối đa: 1 lỗi với từ dài tối đa 5 chữ, 2 lỗi với từ dài hơn. Một lỗi có thể là thêm, bớt hay thay một
  chữ, hoặc đảo hai chữ cạnh nhau (`bakcpack`).
- Thay chữ cái đầu tính là 2 lỗi, vì người dùng hiếm khi gõ sai chữ đầu. Nếu không có quy tắc này, `sandles` bị
  sửa thành **handles** (1 lỗi) thay vì sandals (2 lỗi). Quên gõ chữ đầu (`aptop`) vẫn chỉ tính 1 lỗi.
- Nếu có nhiều từ gần như nhau, chọn từ xuất hiện trong nhiều tên sản phẩm nhất. Từ chỉ xuất hiện trong một tên
  sản phẩm thì không được dùng để sửa.
- Không sửa: từ ngắn dưới 4 chữ và số.

Thay đổi trong code:

- `backend/discovery/search/spelling.py` (mới).
- `ranking.py`: câu đã sửa được dùng cho cả BM25, MiniLM và bước hạ điểm phụ kiện. Gợi ý khi đang gõ giữ nguyên.
- Cấu hình `EMARKET_SEARCH_SPELLING`: mặc định bật, đặt `0` để tắt.
- Test: `tests/test_search_spelling.py`, không cần database.
- Thời gian: không tốn thêm với câu viết đúng; khoảng 10 ms cho mỗi từ phải sửa.

## Kết quả (chạy trên code thật, `search-eval/compare_spelling_fix.py`)

| Bộ câu | Câu được sửa | Câu đổi top 10 | Kết quả |
|---|---:|---:|---|
| 24 câu gõ sai (`search-eval/typos-en.json`) | 24/24, đều sửa đúng | 24 | Trùng top 10 với câu viết đúng: trung bình 1,6 → **10/10** |
| 42 câu (`queries-en.json`) | 6/42, đúng 6 câu gõ sai | 6 | Precision@10 của 6 câu này: 63% → **82%** |
| 50 câu phổ biến, viết đúng | 0/50 | **0** | Không đổi |

Ở bộ 24 câu, trước khi sửa có 11 câu không trùng sản phẩm nào với câu viết đúng (ví dụ `aptop`, `sneekers`,
`wireles mosue`, `jeens`). Sau khi sửa, cả 24 câu cho kết quả giống hệt câu viết đúng.

Ở bộ 42 câu:

| Câu | Precision@10 |
|---|---:|
| `bakcpack for school` | 3 → **6** (trước có poster, giấy khen, gọt bút chì) |
| `crossbody pruse` | 6 → **9** |
| `sandles for women` | 5 → **7** (trước có dép đi trong nhà, áo khoác) |
| `wireles earbuds` | 6 → 7 |
| `screen protecter` | 9 → 10 |
| `hedphones bluetooth` | 9 → 10 (bỏ được loa soundbar) |

*Precision@10 ở bộ 42 câu do AI đếm theo ý định của câu. Bộ 24 câu gõ sai được đo tự động (so với kết quả của câu
viết đúng) nên không cần chấm.*

## Hạn chế

- Bộ 24 câu gõ sai do nhóm tự viết. Lỗi gõ thật của người dùng có thể khác, nên cần lấy thêm từ log tìm kiếm
  (`search_submissions`).
- Chỉ sửa từng từ riêng lẻ. Chưa xử lý từ bị dính (`wirelessmouse`) hay bị tách (`lap top`).
- Giao diện chưa báo "Đang hiện kết quả cho *laptop*". Nên thêm để người dùng biết câu đã được sửa.
