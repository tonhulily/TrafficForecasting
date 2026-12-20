# Thống kê giao thông Hà Nội — dữ liệu TV4

**Giai đoạn:** 05/11 – 19/12/2026 (43 ngày trọn vẹn)
**Loại trừ:** 04/11 (chỉ vài lượt crawl), 07/11 & 09/11 (thiếu mốc) — loại thủ công; hôm nay 20/12 (chưa trọn — chỉ có dữ liệu ban đêm, lọc tự động).  

**Nguồn:** dataset `traffic_viz` + `traffic_gold` (BigQuery), xuất ngày 20/12/2026. Chỉ số tắc 0–1: 0 thông thoáng, 1 tắc hẳn.  

## 1. Tổng quan giai đoạn

| Chỉ số | Giá trị |
|---|---|
| Tắc trung bình cả ngày | **0,212** |
| Tỉ lệ lúc tắc (congestion ≥ 0,6) | **4,8%** số ô 15 phút |
| Số tuyến có dữ liệu mỗi ngày | 5.824 tuyến |
| Ngày tắc nhất | 20/11 (tắc tb 0,233) |
| Ngày thoáng nhất | 08/11 (tắc tb 0,182) |
| Giờ tắc nhất (trung bình mọi ngày) | 17h–18h (0,325) |
| Giờ thoáng nhất | 3h–4h (0,060) |

## 2. Giờ cao điểm thực tế

| Khung | Chỉ số tắc trung bình | So với cả ngày |
|---|---|---|
| Cao điểm sáng (7–9h) | **0,252** | x1,2 |
| Cao điểm chiều (17–19h) | **0,318** | x1,5 |
| Cả ngày | 0,212 | — |

Cao điểm chiều tắc hơn cao điểm sáng 26%. Lưu ý: khung 7–9h và 17–19h là khung riêng của bảng này; định nghĩa `is_peak` dùng cho các số liệu khác của nhóm là 06:30–09:30 và 16:30–19:30.

![Heatmap thứ × giờ](bieu_do_2_heatmap.png)

## 3. Top 10 đường tắc nhất giờ cao điểm

*Trung bình ngày thường, 14 ngày gần nhất; chỉ tính đường có tên trong OSM (tổng 486 đường, mỗi đường ít nhất 500 ô dữ liệu).*

| # | Đường | Tắc cao điểm | Mức | Số ô |
|---|---|---|---|---|
| 1 | Phố Hàng Đậu | 0,594 | Ùn | 721 |
| 2 | Phố Nguyễn Quốc Trị | 0,570 | Ùn | 1.168 |
| 3 | Phố Tôn Thất Tùng | 0,557 | Ùn | 3.725 |
| 4 | Phố Hoàng Minh Giám | 0,548 | Ùn | 2.025 |
| 5 | Đường Nguyễn Tuân | 0,548 | Ùn | 3.294 |
| 6 | Phố Cửa Nam | 0,545 | Ùn | 1.208 |
| 7 | Phố Đội Cấn | 0,544 | Ùn | 3.311 |
| 8 | Đường Cầu Bươu | 0,544 | Ùn | 823 |
| 9 | Vòng xoay Cầu Chương Dương | 0,542 | Ùn | 906 |
| 10 | Đường Lê Trọng Tấn | 0,538 | Ùn | 1.680 |

![Top 10](bieu_do_3_top10.png)

## 4. Tỉ lệ 4 mức

*Trên toàn bộ ô 15 phút giai đoạn 05/11 – 19/12 (20.254.676 ô theo dõi).*

| Mức | Ngưỡng | Tỉ lệ |
|---|---|---|
| Thoảng | < 0,2 | **53,1%** |
| Đông | 0,2–0,4 | **28,2%** |
| Ùn | 0,4–0,6 | **13,9%** |
| Tắc | ≥ 0,6 | **4,8%** |

![Phân bố 4 mức](bieu_do_4_ti_le_4_muc.png)

## 5. Ngày thường so với cuối tuần

| Chỉ số | Ngày thường (T2–T6) | Cuối tuần (T7, CN) | Chênh |
|---|---|---|---|
| Tắc trung bình cả ngày | 0,217 | 0,202 | x1,1 |
| Tắc giờ cao điểm | 0,287 | 0,235 | x1,2 |
| Tỉ lệ tắc (%) | 5,1% | 4,2% | x1,2 |

Số ngày tính: 31 ngày thường, 12 ngày cuối tuần. Nền xám trong biểu đồ xu hướng đánh dấu cuối tuần.

![Xu hướng theo ngày](bieu_do_1_xu_huong_ngay.png)

## 6. Mức độ khớp giữa hai nguồn TomTom và HERE

*HERE đã hiệu chỉnh về thang TomTom (TV2); chỉ tính các ô có cả 2 nguồn (n_sources = 2), 7 ngày gần nhất.*

| Chỉ số | Giá trị |
|---|---|
| Tương quan **từng ô** 5 phút | **0,732** |
| — ban ngày (6–23h) | 0,744 |
| — ban đêm (0–5h) | 0,293 |
| Lệch trung bình từng ô | 0,121 |
| Tương quan của 24 số trung bình theo giờ | 0,989 *(tham khảo — trung bình theo giờ làm mượt nên cao hơn thực tế)* |
| Chênh lệch trung bình (tính theo giờ) | 0,067 |
| Giờ lệch nhiều nhất (theo giờ) | 5h (TomTom 0,016 vs HERE 0,180) |

Ở mức **từng ô**, hai nguồn chỉ khớp ở mức vừa phải (tương quan ≈ 0,73, lệch trung bình 0,121), thấp nhất ban đêm (0,29). Hiện tượng quan sát được: ban đêm HERE báo trung bình 0,168 trong khi TomTom gần như bằng 0 (0,013) — hai nguồn đo khác nhau rõ nhất vào giờ đường vắng; báo cáo này chỉ nêu hiện tượng, chưa kết luận nguyên nhân. Khi xem trung bình theo giờ, hai đường rất sát nhau (biểu đồ dưới) vì trung bình đã làm mượt khác biệt từng ô.

![So sánh nguồn](bieu_do_5_so_sanh_nguon.png)

## 7. Bản đồ tắc giờ cao điểm (kèm báo cáo/slide)

*Trung bình ngày thường, 14 ngày gần nhất; màu theo thang 4 mức chung nhóm; khung nhìn cố định nội thành để so sánh sáng – chiều. Độ phân giải 300 dpi.*

Cao điểm sáng **0,295** — các trục chính phía tây và vành đai vào trung tâm ùn nhiều, tắc cục bộ ít; đường vành ngoài còn thoáng.

Cao điểm chiều **0,351** — đỏ lan rộng trong nội thành, đặc biệt phía tây nam (Nguyễn Trãi – Trường Chinh) và khu Gia Lâm – Long Biên.

![Cao điểm sáng](ban_do_cao_diem_sang.png)

![Cao điểm chiều](ban_do_cao_diem_chieu.png)

---
*Biểu đồ dùng thang màu 4 mức chung nhóm: thoảng #1F9D55 · đông #C9A000 · ùn #E07A00 · tắc #C00000. Sinh tự động bởi `dashboard/thong_ke_bao_cao.py`.*