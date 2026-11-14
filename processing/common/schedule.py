"""Lịch crawl mặc định (giống hàm interval_at trong crawler) – dùng cho báo cáo chất lượng và cờ giờ cao điểm."""
from datetime import datetime, timedelta
from processing.config import DAY_WINDOW_MIN, PEAK_WINDOWS_MIN

def interval_at(t: datetime) -> int:
    m = t.hour * 60 + t.minute
    if any(a <= m < b for a, b in PEAK_WINDOWS_MIN):
        return 5
    if DAY_WINDOW_MIN[0] <= m < DAY_WINDOW_MIN[1]:
        return 15
    return 30

def expected_slots(start: datetime, end: datetime) -> int:
    """Số mốc crawl theo lịch mặc định trong [start, end] (cả hai đầu), start/end là mốc phút tròn."""
    n, t = 0, start.replace(second=0, microsecond=0)
    while t <= end:
        if (t.hour * 60 + t.minute) % interval_at(t) == 0:
            n += 1
        t += timedelta(minutes=1)
    return n