# Thống kê giao thông Hà Nội — dữ liệu TV4

**Giai đoạn:** 05/11 – 12/12/2026 (36 ngày trọn vẹn)
**Loại trừ:** 04/11 (chỉ vài lượt crawl), 07/11 & 09/11 (thiếu mốc), 13/12 (ngày chưa trọn — batch nạp ~04:00).  

**Nguồn:** dataset `traffic_viz` + `traffic_gold` (BigQuery), xuất ngày 13/12/2026. Chỉ số tắc 0–1: 0 thông thoáng, 1 tắc hẳn.  

## 1. Tổng quan giai đoạn

| Chỉ số | Giá trị |
|---|---|
| Tắc trung bình cả ngày | **0,212** |
| Tỉ lệ lúc tắc (congestion ≥ 0,6) | **4,8%** số ô 15 phút |
| Số tuyến có dữ liệu mỗi ngày | 5.819 tuyến |
| Ngày tắc nhất | 20/11 (tắc tb 0,233) |
| Ngày thoáng nhất | 08/11 (tắc tb 0,182) |
| Giờ tắc nhất (trung bình mọi ngày) | 17h–18h (0,324) |
| Giờ thoáng nhất | 3h–4h (0,060) |

## 2. Giờ cao điểm thực tế

| Khung | Chỉ số tắc trung bình | So với cả ngày |
|---|---|---|
| Cao điểm sáng (7–9h) | **0,250** | x1,2 |
| Cao điểm chiều (17–19h) | **0,317** | x1,5 |
| Cả ngày | 0,212 | — |

Cao điểm chiều tắc hơn cao điểm sáng 27%. Vùng xám nhạt trên biểu đồ heatmap (7–9h, 17–19h) khớp định nghĩa `is_peak` của nhóm.

![Heatmap thứ × giờ](bieu_do_2_heatmap.png)

## 3. Top 10 đường tắc nhất giờ cao điểm

*Trung bình ngày thường, 14 ngày gần nhất; chỉ tính đường có tên trong OSM (tổng 487 đường, mỗi đường ít nhất 500 ô dữ liệu).*

| # | Đường | Tắc cao điểm | Mức | Số ô |
|---|---|---|---|---|
| 1 | Phố Hàng Đậu | 0,599 | Ùn | 721 |
| 2 | Phố Nguyễn Quốc Trị | 0,569 | Ùn | 1.168 |
| 3 | Phố Tôn Thất Tùng | 0,552 | Ùn | 3.700 |
| 4 | Đường Nguyễn Tuân | 0,538 | Ùn | 3.271 |
| 5 | Vòng xoay Cầu vượt Nút giao Long Biên | 0,535 | Ùn | 1.200 |
| 6 | Vòng xoay Cầu Chương Dương | 0,534 | Ùn | 889 |
| 7 | Phố Cửa Nam | 0,531 | Ùn | 1.208 |
| 8 | Phố Hoàng Minh Giám | 0,531 | Ùn | 2.048 |
| 9 | Phố Đội Cấn | 0,528 | Ùn | 3.293 |
| 10 | Phố Mạc Thái Tông | 0,528 | Ùn | 5.440 |

![Top 10](bieu_do_3_top10.png)

## 4. Tỉ lệ 4 mức

*Trên toàn bộ ô 15 phút giai đoạn 05/11 – 12/12 (16.945.712 ô theo dõi).*

| Mức | Ngưỡng | Tỉ lệ |
|---|---|---|
| Thoảng | < 0,2 | **53,3%** |
| Đông | 0,2–0,4 | **28,1%** |
| Ùn | 0,4–0,6 | **13,8%** |
| Tắc | ≥ 0,6 | **4,8%** |

![Phân bố 4 mức](bieu_do_4_ti_le_4_muc.png)

## 5. Ngày thường so với cuối tuần

| Chỉ số | Ngày thường (T2–T6) | Cuối tuần (T7, CN) | Chênh |
|---|---|---|---|
| Tắc trung bình cả ngày | 0,216 | 0,201 | x1,1 |
| Tắc giờ cao điểm | 0,285 | 0,235 | x1,2 |
| Tỉ lệ tắc (%) | 5,0% | 4,2% | x1,2 |

Số ngày tính: 26 ngày thường, 10 ngày cuối tuần. Nền xám trong biểu đồ xu hướng đánh dấu cuối tuần.

![Xu hướng theo ngày](bieu_do_1_xu_huong_ngay.png)

## 6. Mức độ khớp giữa hai nguồn TomTom và HERE

*HERE đã hiệu chỉnh về thang TomTom (TV2); chỉ tính các ô có cả 2 nguồn (n_sources = 2), trung bình 7 ngày gần nhất.*

| Chỉ số | Giá trị |
|---|---|
| Chênh lệch trung bình mỗi giờ | 0,064 |
| Tương quan tuyến tính (Pearson) | 0,992 |
| Giờ lệch nhiều nhất | 5h (TomTom 0,016 vs HERE 0,181) |

Hai nguồn đi rất sát nhau (tương quan > 0,95) → việc hợp nhất hai nguồn là hợp lý. Lệch nhiều nhất vào giờ đường vắng (đêm) do mẫu đo thưa.

![So sánh nguồn](bieu_do_5_so_sanh_nguon.png)

## 7. Bản đồ tắc giờ cao điểm (kèm báo cáo/slide)

*Trung bình ngày thường, 14 ngày gần nhất; màu theo thang 4 mức chung nhóm; khung nhìn cố định nội thành để so sánh sáng – chiều. Độ phân giải 300 dpi.*

Cao điểm sáng **0,250** — các trục chính phía tây và vành đai vào trung tâm ùn nhiều, tắc cục bộ ít; đường vành ngoài còn thoáng.

Cao điểm chiều **0,317** — đỏ lan rộng trong nội thành, đặc biệt phía tây nam (Nguyễn Trãi – Trường Chinh) và khu Gia Lâm – Long Biên.

![Cao điểm sáng](ban_do_cao_diem_sang.png)

![Cao điểm chiều](ban_do_cao_diem_chieu.png)

---
*Biểu đồ dùng thang màu 4 mức chung nhóm: thoảng #1F9D55 · đông #C9A000 · ùn #E07A00 · tắc #C00000. Sinh tự động bởi `dashboard/thong_ke_bao_cao.py`.*