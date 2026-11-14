# Đánh giá cách hợp nhất TomTom + HERE

Học tham số trên 2026-11-04 → 2026-11-10, kiểm tra trên **2026-11-11** (không dùng để học).

## A. TomTom: suy congestion từ tốc độ

Trên các ô có cả 2 layer (biết congestion thật), suy congestion = 1 − tốc độ / free-flow tham chiếu.

| Số ô | MAE | Sai < 0.1 | Tương quan |
|---|---|---|---|
| 635,188 | 0.022 | 95.1% | 0.976 |

## B. Hiệu chỉnh HERE về thang TomTom (ô có cả 2 nguồn, HERE real-time)

| Cách | MAE so với TomTom | Cùng mức 4 bậc |
|---|---|---|
| HERE thô | 0.176 | 43.1% |
| Trừ độ lệch từng tuyến (cách cũ) | 0.119 | 58.9% |
| Tuyến tính theo loại đường | 0.165 | 45.4% |
| Tuyến tính + phần dư tuyến (cách mới) | 0.116 | 58.7% |

## C. Dự báo baseline giữ nguyên (persistence)

Mục tiêu: congestion TomTom đo trực tiếp (trung bình 15 phút) sau h phút. Dự báo = giá trị hiện tại của chuỗi.
**Độ phủ** = tỉ lệ ô mục tiêu mà chuỗi có giá trị để dự báo. **MAE chung** tính trên các ô mọi chuỗi đều có.

### Dự báo 15 phút (398,554 ô mục tiêu)

| Chuỗi dùng để dự báo | Độ phủ | MAE (ô có giá trị) | MAE chung | RMSE chung |
|---|---|---|---|---|
| Chỉ TomTom (đo trực tiếp) | 75.8% | 0.0839 | 0.0833 | 0.1311 |
| Chỉ TomTom + suy từ tốc độ | 75.8% | 0.0839 | 0.0833 | 0.1311 |
| Chỉ HERE (thô) | 37.6% | 0.1770 | 0.1766 | 0.2272 |
| Gộp cũ (trọng số, HERE lịch sử 0.3, trừ độ lệch) | 76.3% | 0.0853 | 0.0853 | 0.1203 |
| Gộp mới – trọng số | 76.3% | 0.0838 | 0.0825 | 0.1179 |
| Gộp mới – ưu tiên TomTom | 76.3% | 0.0842 | 0.0833 | 0.1309 |

### Dự báo 30 phút (398,554 ô mục tiêu)

| Chuỗi dùng để dự báo | Độ phủ | MAE (ô có giá trị) | MAE chung | RMSE chung |
|---|---|---|---|---|
| Chỉ TomTom (đo trực tiếp) | 95.0% | 0.0870 | 0.0855 | 0.1421 |
| Chỉ TomTom + suy từ tốc độ | 95.0% | 0.0870 | 0.0855 | 0.1421 |
| Chỉ HERE (thô) | 47.4% | 0.1678 | 0.1672 | 0.2207 |
| Gộp cũ (trọng số, HERE lịch sử 0.3, trừ độ lệch) | 95.5% | 0.0896 | 0.0901 | 0.1295 |
| Gộp mới – trọng số | 95.5% | 0.0893 | 0.0896 | 0.1287 |
| Gộp mới – ưu tiên TomTom | 95.5% | 0.0872 | 0.0854 | 0.1419 |

### Dự báo 60 phút (398,554 ô mục tiêu)

| Chuỗi dùng để dự báo | Độ phủ | MAE (ô có giá trị) | MAE chung | RMSE chung |
|---|---|---|---|---|
| Chỉ TomTom (đo trực tiếp) | 92.2% | 0.1015 | 0.1010 | 0.1632 |
| Chỉ TomTom + suy từ tốc độ | 92.2% | 0.1015 | 0.1010 | 0.1632 |
| Chỉ HERE (thô) | 46.2% | 0.1729 | 0.1721 | 0.2270 |
| Gộp cũ (trọng số, HERE lịch sử 0.3, trừ độ lệch) | 92.8% | 0.1023 | 0.1017 | 0.1466 |
| Gộp mới – trọng số | 92.8% | 0.1015 | 0.1005 | 0.1444 |
| Gộp mới – ưu tiên TomTom | 92.8% | 0.1017 | 0.1009 | 0.1630 |

## Đọc kết quả

- Mục tiêu là TomTom đo trực tiếp nên chuỗi "Chỉ TomTom" có lợi thế tự nhiên trên tập ô chung; giá trị của hợp nhất nằm ở **độ phủ** (dự báo được cả những ô TomTom vắng mặt ở thời điểm hiện tại).
- Cách gộp nên chọn: MAE chung gần với "Chỉ TomTom" nhất trong khi độ phủ cao nhất.
