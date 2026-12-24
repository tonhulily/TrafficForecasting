/* ============================================================
   Dashboard Giao thông Hà Nội — TV4
   Đọc dữ liệu từ các file CSV trong thư mục data/ (xuất từ BigQuery).
   Xem dashboard/README.md để biết cách xuất từng file.
   ============================================================ */
"use strict";

/* ---------- Cấu hình chung ---------- */
const COLORS = { green: "#1F9D55", yellow: "#C9A000", orange: "#E07A00", red: "#C00000", darkred: "#7A0000" };
const SCALE_STOPS = [
  [0.0, COLORS.green],
  [0.2, COLORS.yellow],
  [0.4, COLORS.orange],
  [0.6, COLORS.red],
  [1.0, COLORS.darkred],
];
const THU_ORDER = [2, 3, 4, 5, 6, 7, 1]; // T2 → CN
const THU_SO_LABEL = { 1: "CN", 2: "T2", 3: "T3", 4: "T4", 5: "T5", 6: "T6", 7: "T7" };
const HIGHWAY_VI = {
  motorway: "Cao tốc", trunk: "Đường vành đai/quốc lộ", primary: "Đường chính",
  secondary: "Đường cấp 2", tertiary: "Đường cấp 3", residential: "Đường dân cư",
  unclassified: "Đường khác", living_street: "Đường nội bộ",
  motorway_link: "Nhánh nối cao tốc", trunk_link: "Nhánh nối quốc lộ", primary_link: "Nhánh nối đường chính",
  secondary_link: "Nhánh nối đường cấp 2", tertiary_link: "Nhánh nối đường cấp 3",
};

const DATA = { daily: [], heatmap: [], top: [], map: [], nguon: [], live: [], tile: [], dubao: [], dsdubao: [], danhgia: [], khop: [] };
const FILE_NAMES = {
  daily: "daily.csv",
  heatmap: "heatmap.csv",
  top: "top_duong.csv",
  map: "ban_do_cao_diem.csv",
  nguon: "so_sanh_nguon.csv",
  live: "live.csv",
  tile: "ti_le_4_muc.csv",
  dubao: "du_bao.csv",
  dsdubao: "du_bao_ds.csv",
  danhgia: "danh_gia.csv",
  khop: "khop_2_nguon.csv",
};
/* File tuỳ chọn: thiếu thì chỉ trang tương ứng báo trống, không chặn dashboard.
   Lưu ý so đúng TÊN FILE CÓ PHẦN MỞ RỘNG ("live.csv", không phải "live"). */
const OPTIONAL_FILES = new Set(["live.csv", "ti_le_4_muc.csv", "du_bao.csv", "du_bao_ds.csv", "danh_gia.csv", "khop_2_nguon.csv"]);

/* ---------- Tiện ích ---------- */
function fmt(v, digits = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return Number(v).toLocaleString("vi-VN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
function pct(v) { return v === null || v === undefined ? "–" : (v * 100).toLocaleString("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + "%"; }
function num(s) { if (s === "" || s === null || s === undefined) return null; const v = Number(s); return Number.isNaN(v) ? null : v; }

function hexToRgb(h) { return [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)]; }
function mix(a, b, t) {
  const A = hexToRgb(a), B = hexToRgb(b);
  return `rgb(${Math.round(A[0] + (B[0] - A[0]) * t)},${Math.round(A[1] + (B[1] - A[1]) * t)},${Math.round(A[2] + (B[2] - A[2]) * t)})`;
}
/* Thang màu liên tục qua 4 mốc màu của nhóm */
function scaleColor(v) {
  if (v === null || Number.isNaN(v)) return "#e2e8f0";
  for (let i = 0; i < SCALE_STOPS.length - 1; i++) {
    const [x, cx] = SCALE_STOPS[i], [y, cy] = SCALE_STOPS[i + 1];
    if (v <= y) return mix(cx, cy, (v - x) / (y - x));
  }
  return COLORS.darkred;
}
function levelOf(v) {
  if (v === null) return { name: "–", color: "#94a3b8" };
  if (v < 0.2) return { name: "Thoáng", color: COLORS.green };
  if (v < 0.4) return { name: "Đông", color: COLORS.yellow };
  if (v < 0.6) return { name: "Ùn", color: COLORS.orange };
  return { name: "Tắc", color: COLORS.red };
}

/* ---------- Bộ đọc CSV (hỗ trợ dấu ngoặc kép) ---------- */
function parseCSV(text) {
  const rows = [];
  let row = [], field = "", inQ = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inQ) {
      if (c === '"') { if (text[i + 1] === '"') { field += '"'; i++; } else inQ = false; }
      else field += c;
    } else if (c === '"') inQ = true;
    else if (c === ",") { row.push(field); field = ""; }
    else if (c === "\n") { row.push(field); rows.push(row); row = []; field = ""; }
    else if (c !== "\r") field += c;
  }
  if (field !== "" || row.length) { row.push(field); rows.push(row); }
  if (!rows.length) return [];
  const head = rows[0].map(h => h.trim());
  return rows.slice(1)
    .filter(r => r.length > 1 || r[0] !== "")
    .map(r => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
}

/* ---------- Nạp dữ liệu ---------- */
async function loadAll() {
  const results = await Promise.allSettled(
    Object.entries(FILE_NAMES).map(async ([key, file]) => {
      let res;
      try { res = await fetch(`data/${file}`, { cache: "no-store" }); } catch { throw new Error(file); }
      if (!res.ok) throw new Error(file);
      return [key, parseCSV(await res.text())];
    })
  );
  const missing = [];
  for (const r of results) {
    if (r.status === "fulfilled") DATA[r.value[0]] = r.value[1];
    else if (!OPTIONAL_FILES.has(r.reason.message)) missing.push(r.reason.message);
  }
  return missing;
}

function normalize() {
  DATA.daily = DATA.daily.map(r => ({
    date: r.date, cuoi_tuan: String(r.cuoi_tuan).toLowerCase() === "true",
    tac_tb: num(r.tac_tb), tac_cao_diem: num(r.tac_cao_diem),
    ti_le_tac: num(r.ti_le_tac), so_tuyen: num(r.so_tuyen),
    ti_le_tac_cao_diem: num(r.ti_le_tac_cao_diem),
  })).filter(r => r.date).sort((a, b) => a.date.localeCompare(b.date));
  // Ngày chưa trọn (chỉ có dữ liệu ban đêm) không có số giờ cao điểm → bỏ,
  // nếu không biểu đồ Tổng quan sẽ tụt xuống ở ngày cuối (mục 2a việc cần làm)
  const duTron = DATA.daily.filter(r => r.tac_cao_diem !== null);
  if (duTron.length >= 3 && duTron.length >= DATA.daily.length / 2) DATA.daily = duTron;

  DATA.heatmap = DATA.heatmap.map(r => ({
    thu_so: +r.thu_so, thu: r.thu, gio: +r.gio, tac_tb: num(r.tac_tb), ti_le_un_tac: num(r.ti_le_un_tac),
  }));

  DATA.top = DATA.top.map(r => ({
    ten_duong: r.ten_duong, loai_duong: r.loai_duong || "",
    tac_cao_diem: num(r.tac_cao_diem), so_o: num(r.so_o), ti_le_tac: num(r.ti_le_tac),
  })).sort((a, b) => (b.ti_le_tac ?? -1) - (a.ti_le_tac ?? -1) || b.tac_cao_diem - a.tac_cao_diem);
  DATA.map = DATA.map.map(r => ({
    osm_way_id: r.osm_way_id, ten_duong: r.ten_duong,
    tac_sang: num(r.tac_sang), tac_chieu: num(r.tac_chieu),
    wkt: (r.wkt || "").trim(),
  })).filter(r => r.wkt);

  DATA.nguon = DATA.nguon.map(r => ({
    gio: +r.gio, tomtom: num(r.tomtom),
    here_hieu_chinh: num(r.here_hieu_chinh), hop_nhat: num(r.hop_nhat),
  })).sort((a, b) => a.gio - b.gio);

  DATA.live = DATA.live.map(r => ({
    osm_way_id: r.osm_way_id, ten_duong: r.ten_duong,
    congestion: num(r.congestion), luc: r.luc || "",
    wkt: (r.wkt || "").trim(),
  })).filter(r => r.wkt);

  DATA.tile = DATA.tile.map(r => ({
    date: r.date, level: (r.level || "").trim(), n: num(r.n),
  })).filter(r => r.date && r.level);

  DATA.dubao = DATA.dubao.map(r => ({
    ten_duong: r.ten_duong || "", ngay: r.ngay || "", gio: r.gio || "",
    horizon_min: num(r.horizon_min), thuc_te: num(r.thuc_te), du_bao: num(r.du_bao),
  })).filter(r => r.ten_duong && r.ngay);

  DATA.dsdubao = DATA.dsdubao.map(r => ({
    id: (r.id || "").trim(), ten_duong: (r.ten_duong || "").trim(), loai: r.loai || "", so_doan: num(r.so_doan),
    ti_le_tac: num(r.ti_le_tac),
  })).filter(r => r.id && r.ten_duong);

  DATA.danhgia = DATA.danhgia.map(r => ({
    granularity: r.granularity, model: r.model, horizon_min: num(r.horizon_min), scope: r.scope,
    mae: num(r.mae), trung_dung_muc: num(r.trung_dung_muc),
    bat_duoc_ca_tac: num(r.bat_duoc_ca_tac), bao_tac_la_dung: num(r.bao_tac_la_dung),
    eval_start: r.eval_start || "", eval_end: r.eval_end || "",
  })).filter(r => r.model && r.horizon_min !== null);

  DATA.khop = DATA.khop.map(r => ({
    khung: r.khung || "", tuong_quan: num(r.tuong_quan), lech_tb: num(r.lech_tb),
  }));
}

/* ---------- Overlay ---------- */
function showOverlay(title, html) {
  document.getElementById("overlay-title").textContent = title;
  document.getElementById("overlay-body").innerHTML = html;
  document.getElementById("overlay").hidden = false;
}
function hideOverlay() { document.getElementById("overlay").hidden = true; }

const MISSING_HTML = (missing) => `
  <p>Dashboard thiếu các file dữ liệu sau trong <code>dashboard/data/</code>:</p>
  <ul>${missing.map(f => `<li><code>data/${f}</code></li>`).join("")}</ul>
  <p><b>Cách nối dữ liệu:</b></p>
  <ol>
    <li>Mở <b>BigQuery Studio</b> → chạy từng file SQL trong <code>dashboard/sql/</code> (đánh số theo thứ tự).</li>
    <li>Sau khi chạy, bấm <b>Save results → CSV (local file)</b>, lưu đúng tên file như trên vào thư mục <code>dashboard/data/</code>.</li>
    <li>Chi tiết từng bước xem <code>dashboard/README.md</code>.</li>
  </ol>
  <p>Hoặc kéo-thả trực tiếp các file CSV vào khung dưới đây:</p>
  <div id="drop-zone">📥 Kéo-thả file CSV vào đây (daily.csv, heatmap.csv, top_duong.csv,<br>ban_do_cao_diem.csv, so_sanh_nguon.csv, live.csv, ti_le_4_muc.csv,<br>khop_2_nguon.csv, du_bao.csv, danh_gia.csv)</div>`;

function setupDrop() {
  const zone = document.getElementById("drop-zone");
  if (!zone) return;
  zone.addEventListener("click", () => {
    const inp = document.createElement("input");
    inp.type = "file"; inp.multiple = true; inp.accept = ".csv";
    inp.onchange = () => readFiles(inp.files);
    inp.click();
  });
  zone.addEventListener("dragover", e => { e.preventDefault(); zone.classList.add("drag"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", e => {
    e.preventDefault(); zone.classList.remove("drag");
    readFiles(e.dataTransfer.files);
  });
}
async function readFiles(fileList) {
  const jobs = [];
  for (const f of fileList) {
    const key = Object.entries(FILE_NAMES).find(([, name]) => name === f.name);
    if (key) jobs.push(f.text().then(t => [key[0], parseCSV(t)]));
  }
  if (!jobs.length) { alert("Không nhận ra file CSV nào khớp tên (daily.csv, heatmap.csv, …)."); return; }
  for (const [key, rows] of await Promise.all(jobs)) DATA[key] = rows;
  normalize();
  setupDateRange();
  hideOverlay();
  renderAll();
}

/* ---------- Điều hướng tab ---------- */
const PAGE_IDS = ["tongquan", "theogio", "toptuyen", "ban_do", "nguon", "hientai", "dubao"];
function activatePage(id) {
  if (!PAGE_IDS.includes(id)) return;
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.page === id));
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  document.getElementById("page-" + id).classList.add("active");
  window.scrollTo(0, 0); // trang mới mở từ đầu, không giữ vị trí cuộn của trang cũ
  if (id === "ban_do") {
    if (!mapObj) initMap();
    window.__map.invalidateSize();
    if (mapDirty) drawMap();
  }
  if (id === "hientai") {
    startLiveTimer();
    if (DATA.live.length) {
      initMapLive();
      mapLive.invalidateSize();
      drawLive();
    }
  }
  // Chart.js không vẽ được dữ liệu nếu được tạo lúc tab còn ẩn → vẽ lại khi mở tab
  if (id === "toptuyen") renderTop();
  if (id === "nguon") renderNguon();
  if (id === "dubao") renderDuBao();
}
function currentHash() { return location.hash.replace("#", ""); }

document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    activatePage(btn.dataset.page);
    if (currentHash() !== btn.dataset.page) history.replaceState(null, "", "#" + btn.dataset.page);
  });
});

/* ============================================================
   TRANG 1 — TỔNG QUAN
   ============================================================ */
let chartXuHuong = null;

function filteredDaily() {
  const s = document.getElementById("dr-start").value;
  const e = document.getElementById("dr-end").value;
  return DATA.daily.filter(r => (!s || r.date >= s) && (!e || r.date <= e));
}

function renderTongQuan() {
  const rows = filteredDaily();
  if (!rows.length) return;
  const mean = arr => arr.filter(v => v !== null).reduce((a, b) => a + b, 0) / Math.max(arr.filter(v => v !== null).length, 1);
  const tacTb = mean(rows.map(r => r.tac_tb));
  const tiLe = mean(rows.map(r => r.ti_le_tac));
  const soTuyen = mean(rows.map(r => r.so_tuyen));

  document.getElementById("sc-tac-tb").textContent = fmt(tacTb);
  document.getElementById("sc-tac-tb").style.color = levelOf(tacTb).color;
  document.getElementById("sc-tac-tb-note").textContent =
    `${dmy(rows[0].date)} – ${dmy(rows[rows.length - 1].date)} · ${rows.length} ngày`;
  document.getElementById("sc-ti-le-tac").textContent = pct(tiLe);
  const tiLeCd = mean(rows.map(r => r.ti_le_tac_cao_diem));
  document.getElementById("sc-ti-le-tac-note").textContent = rows.some(r => r.ti_le_tac_cao_diem !== null)
    ? `Cả ngày · Giờ cao điểm: ${pct(tiLeCd)}` : "Chỉ số ≥ 0,6 · Cả ngày";
  document.getElementById("sc-so-tuyen").textContent = Math.round(soTuyen).toLocaleString("vi-VN");
  document.getElementById("sc-so-tuyen-note").textContent = "Trung bình mỗi ngày";

  const labels = rows.map(r => ddmm(r.date)); // tự ghép: vi-VN của trình duyệt in "05-11", không thống nhất với dd/mm
  const ctx = document.getElementById("chart-xu-huong");
  if (chartXuHuong) {
    chartXuHuong.data.labels = labels;
    chartXuHuong.data.datasets[0].data = rows.map(r => r.tac_tb);
    chartXuHuong.data.datasets[1].data = rows.map(r => r.tac_cao_diem);
    chartXuHuong.update();
    return;
  }
  chartXuHuong = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "Cả ngày", data: rows.map(r => r.tac_tb), borderColor: "#C00000", backgroundColor: "#C0000022", tension: 0.25, fill: true, pointRadius: 2, borderWidth: 2 },
        { label: "Giờ cao điểm", data: rows.map(r => r.tac_cao_diem), borderColor: "#8f8f8f", borderDash: [5, 4], tension: 0.25, pointRadius: 2, borderWidth: 1.5 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        y: { suggestedMin: 0, suggestedMax: 0.6, title: { display: true, text: "Chỉ số ùn tắc (0–1)" } },
      },
    },
  });
}

/* ---------- Biểu đồ tỉ lệ 4 mức theo ngày (cột chồng, %) ---------- */
let chartTile = null;
const MUC_4 = [
  { key: "Thoang", ten: "Thoáng", mau: COLORS.green },
  { key: "Dong", ten: "Đông", mau: COLORS.yellow },
  { key: "Un", ten: "Ùn", mau: COLORS.orange },
  { key: "Tac", ten: "Tắc", mau: COLORS.red },
];

function renderTiLe4Muc() {
  if (!DATA.tile.length) return;
  const s = document.getElementById("dr-start").value;
  const e = document.getElementById("dr-end").value;
  const days = [...new Set(DATA.tile.map(r => r.date))].sort()
    .filter(d => (!s || d >= s) && (!e || d <= e));
  if (!days.length) return;
  const per = {};
  for (const r of DATA.tile) {
    if (!per[r.date]) per[r.date] = {};
    per[r.date][r.level] = r.n;
  }

  const labels = days.map(ddmm);
  const datasets = MUC_4.map(muc => ({
    label: muc.ten,
    data: days.map(d => {
      const cells = per[d] || {};
      const total = Object.values(cells).reduce((a, b) => a + b, 0);
      return total ? (cells[muc.key] || 0) / total * 100 : null;
    }),
    backgroundColor: muc.mau, stack: "muc", borderWidth: 0, barPercentage: 1,
  }));
  if (chartTile) {
    chartTile.data.labels = labels;
    chartTile.data.datasets.forEach((ds, i) => ds.data = datasets[i].data);
    chartTile.update();
    return;
  }
  chartTile = new Chart(document.getElementById("chart-ti-le-4-muc"), {
    type: "bar",
    data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: "bottom" } },
      scales: {
        x: { stacked: true },
        y: { stacked: true, max: 100, title: { display: true, text: "Tỉ lệ (%)" } },
      },
    },
  });
}

let drSetup = false;
const ddmm = d => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
const dmy = d => d ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "–";
function setupDateRange() {
  if (drSetup || !DATA.daily.length) return;
  drSetup = true;
  const start = document.getElementById("dr-start"), end = document.getElementById("dr-end");
  const dates = DATA.daily.map(r => r.date);
  const min = dates[0], max = dates[dates.length - 1];
  start.value = min; end.value = max;
  document.getElementById("dr-info").textContent = `Chỉ chọn được từ ${dmy(min)} đến ${dmy(max)}`;
  const apply = () => { veNut(); renderTongQuan(); renderTiLe4Muc(); };
  const ctx = { dates: new Set(dates), min, max, start: () => start.value, end: () => end.value };
  const veNut = datePickers([
    { host: document.getElementById("dp-start"), input: start, pick: d => { start.value = d; if (d > end.value) end.value = d; apply(); } },
    { host: document.getElementById("dp-end"), input: end, pick: d => { end.value = d; if (d < start.value) start.value = d; apply(); } },
  ], ctx);
  document.getElementById("dr-reset").addEventListener("click", () => { start.value = min; end.value = max; apply(); });
}

const LICH_ICON = '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3 10h18M8 3v4M16 3v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
function datePickers(list, ctx) {
  const pad = n => String(n).padStart(2, "0");
  const dongHet = () => list.forEach(x => { x.pop.hidden = true; x.btn.setAttribute("aria-expanded", "false"); });
  for (const x of list) {
    x.host.innerHTML = `<button type="button" class="dp-btn" aria-haspopup="dialog" aria-expanded="false"></button><div class="dp-pop" role="dialog" hidden></div>`;
    x.btn = x.host.querySelector(".dp-btn"); x.pop = x.host.querySelector(".dp-pop");
    const ve = () => {
      const [y, m] = x.thang.split("-").map(Number);
      const lech = (new Date(y, m - 1, 1).getDay() + 6) % 7, soNgay = new Date(y, m, 0).getDate();
      const s = ctx.start(), e = ctx.end();
      let h = `<div class="dp-head">
          <button type="button" class="dp-nav" data-d="-1" aria-label="Tháng trước"${x.thang <= ctx.min.slice(0, 7) ? " disabled" : ""}>‹</button>
          <b>Tháng ${m}/${y}</b>
          <button type="button" class="dp-nav" data-d="1" aria-label="Tháng sau"${x.thang >= ctx.max.slice(0, 7) ? " disabled" : ""}>›</button>
        </div><div class="dp-grid">` + ["T2", "T3", "T4", "T5", "T6", "T7", "CN"].map(t => `<span class="dp-wd">${t}</span>`).join("") +
        "<span></span>".repeat(lech);
      for (let d = 1; d <= soNgay; d++) {
        const iso = `${y}-${pad(m)}-${pad(d)}`, co = ctx.dates.has(iso);
        const cls = "dp-day" + (iso === x.input.value ? " sel" : "") + (co && iso >= s && iso <= e ? " in" : "");
        const tip = co ? dmy(iso) : iso < ctx.min ? "Dữ liệu bắt đầu từ " + dmy(ctx.min) : iso > ctx.max ? "Chưa có dữ liệu" : "Không có dữ liệu ngày này";
        h += `<button type="button" class="${cls}" data-iso="${iso}" title="${tip}"${co ? "" : " disabled"}>${d}</button>`;
      }
      x.pop.innerHTML = h + `</div><div class="dp-foot">Chỉ chọn được từ <b>${dmy(ctx.min)}</b> đến <b>${dmy(ctx.max)}</b>. Ngày mờ: không có dữ liệu.</div>`;
    };
    x.btn.addEventListener("click", () => {
      const mo = x.pop.hidden;
      dongHet();
      if (!mo) return;
      x.thang = x.input.value.slice(0, 7); ve();
      x.pop.hidden = false; x.btn.setAttribute("aria-expanded", "true");
    });
    x.pop.addEventListener("click", e => {
      const n = e.target.closest(".dp-nav");
      if (n && !n.disabled) {
        const [y, m] = x.thang.split("-").map(Number), t = new Date(y, m - 1 + +n.dataset.d, 1);
        x.thang = `${t.getFullYear()}-${pad(t.getMonth() + 1)}`; ve(); return;
      }
      const d = e.target.closest(".dp-day");
      if (d && !d.disabled) { dongHet(); x.pick(d.dataset.iso); x.btn.focus(); }
    });
  }
  document.addEventListener("mousedown", e => { if (!e.target.closest(".dp")) dongHet(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") dongHet(); });
  const veNut = () => list.forEach(x => { x.btn.innerHTML = LICH_ICON + `<span>${dmy(x.input.value)}</span>`; });
  veNut();
  return veNut;
}

const HM_MAX = 0.4;
function shareColor(s) { return mix("#FBEFEF", "#B00000", Math.min(s / HM_MAX, 1)); }

function renderTheoGio() {
  const theoTiLe = DATA.heatmap.some(r => r.ti_le_un_tac !== null);
  document.getElementById("hm-legend-tile").hidden = !theoTiLe;
  document.getElementById("hm-legend-tb").hidden = theoTiLe;
  const cell = {};
  for (const r of DATA.heatmap) cell[`${r.thu_so}|${r.gio}`] = theoTiLe ? r.ti_le_un_tac : r.tac_tb;
  const giaTri = (thu, g) => { const v = cell[`${thu}|${g}`]; return v === undefined ? null : v; };
  const mau = v => v === null ? "#f1f5f9" : theoTiLe ? shareColor(v) : scaleColor(v);
  const toi = v => v !== null && (theoTiLe ? v / HM_MAX > 0.55 : (v > 0.5 || v < 0.12));
  const chu = v => v === null ? "–" : theoTiLe ? Math.round(v * 100) + "%" : v.toFixed(2).replace(".", ",");

  // Ô không ghi số; di chuột vào ô sẽ hiện ô đó phóng to cùng 8 ô xung quanh
  const t = document.getElementById("heatmap");
  let html = "<thead><tr><th>Thứ</th>";
  for (let g = 0; g < 24; g++) html += `<th>${g}h</th>`;
  html += "</tr></thead><tbody>";
  THU_ORDER.forEach((thu, i) => {
    html += `<tr><th>${THU_SO_LABEL[thu]}</th>`;
    for (let g = 0; g < 24; g++) {
      const peak = (g === 7 || g === 8 || g === 17 || g === 18) ? ' data-peaked="1"' : "";
      html += `<td${peak} data-i="${i}" data-g="${g}" style="background:${mau(giaTri(thu, g))}"></td>`;
    }
    html += "</tr>";
  });
  t.innerHTML = html + "</tbody>";

  let zoom = document.getElementById("hm-zoom");
  if (!zoom) {
    zoom = document.createElement("div");
    zoom.id = "hm-zoom";
    zoom.hidden = true;
    document.body.appendChild(zoom);
  }
  const an = () => { zoom.hidden = true; t.querySelector("td.hm-on")?.classList.remove("hm-on"); };
  const hien = td => {
    t.querySelector("td.hm-on")?.classList.remove("hm-on");
    td.classList.add("hm-on");
    const i = +td.dataset.i, g = +td.dataset.g;
    const v = giaTri(THU_ORDER[i], g);
    const moTa = v === null ? "Không có dữ liệu"
      : theoTiLe ? `<b>${pct(v)}</b> đoạn đường ùn tắc` : `Chỉ số ùn tắc trung bình <b>${fmt(v)}</b>`;
    // Ô ở mép bảng: chỉ hiện các hàng/cột có thật (2×2 hoặc 2×3), không chèn ô trống
    const cot = [-1, 0, 1].filter(dg => g + dg >= 0 && g + dg <= 23);
    const hang = [-1, 0, 1].filter(di => THU_ORDER[i + di] !== undefined);
    let luoi = "<table><tr><th></th>" + cot.map(dg => `<th>${g + dg}h</th>`).join("") + "</tr>";
    for (const di of hang) {
      const thu = THU_ORDER[i + di];
      luoi += `<tr><th>${THU_SO_LABEL[thu]}</th>`;
      for (const dg of cot) {
        const gg = g + dg;
        const x = giaTri(thu, gg);
        luoi += `<td class="${di === 0 && dg === 0 ? "tam" : ""}" style="background:${mau(x)};${toi(x) ? "color:#fff" : ""}">${chu(x)}</td>`;
      }
      luoi += "</tr>";
    }
    zoom.innerHTML = `<div class="hm-zoom-tieu-de">${THU_FULL[THU_ORDER[i]]} · ${g}:00–${g + 1}:00</div>` +
      `<div class="hm-zoom-mo-ta">${moTa}</div>${luoi}</table>`;
    zoom.hidden = false;
    // Đặt popup bên phải ô; sát mép màn hình thì lật sang trái / lên trên
    const o = td.getBoundingClientRect(), p = zoom.getBoundingClientRect();
    let x = o.right + 10, y = o.top + o.height / 2 - p.height / 2;
    if (x + p.width > window.innerWidth - 8) x = o.left - p.width - 10;
    y = Math.max(8, Math.min(y, window.innerHeight - p.height - 8));
    zoom.style.left = x + "px";
    zoom.style.top = y + "px";
  };
  t.onmouseover = e => { const td = e.target.closest("td"); if (td) hien(td); };
  t.onmouseleave = an;
  window.addEventListener("scroll", an, { passive: true });
}
const THU_FULL = { 1: "Chủ nhật", 2: "Thứ Hai", 3: "Thứ Ba", 4: "Thứ Tư", 5: "Thứ Năm", 6: "Thứ Sáu", 7: "Thứ Bảy" };

/* ============================================================
   TRANG 3 — TOP TUYẾN
   ============================================================ */
let chartTop = null;

function renderTop() {
  const rows = DATA.top.slice(0, 15);
  const theoTiLe = rows.some(r => r.ti_le_tac !== null);   // CSV cũ chưa có cột ti_le_tac
  const ctx = document.getElementById("chart-top");
  if (chartTop) chartTop.destroy();
  chartTop = new Chart(ctx, {
    type: "bar",
    data: {
      labels: rows.map(r => r.ten_duong),
      datasets: [{
        label: theoTiLe ? "Tần suất tắc" : "Chỉ số ùn tắc trung bình giờ cao điểm",
        data: rows.map(r => theoTiLe ? (r.ti_le_tac === null ? null : r.ti_le_tac * 100) : r.tac_cao_diem),
        backgroundColor: theoTiLe ? COLORS.red : rows.map(r => levelOf(r.tac_cao_diem).color),
        borderRadius: 4,
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: c => {
              const r = rows[c.dataIndex];
              return theoTiLe ? [`Tần suất tắc: ${pct(r.ti_le_tac)}`, `Chỉ số trung bình: ${fmt(r.tac_cao_diem)}`]
                : `Chỉ số trung bình: ${fmt(r.tac_cao_diem)}`;
            },
          },
        },
      },
      scales: {
        x: theoTiLe
          ? { min: 0, max: 100, ticks: { callback: v => v + "%" }, title: { display: true, text: "Tần suất tắc giờ cao điểm (%)" } }
          : { suggestedMin: 0, suggestedMax: 0.7, title: { display: true, text: "Chỉ số ùn tắc (0–1)" } },
      },
    },
  });
  renderTopTable(theoTiLe);
}

function renderTopTable(theoTiLe) {
  const rows = DATA.top;
  let html = "<thead><tr><th>#</th><th>Tuyến đường</th><th>Loại đường</th>" +
    (theoTiLe ? "<th>Tần suất tắc</th>" : "") +
    "<th>Chỉ số trung bình</th>" + (theoTiLe ? "" : "<th>Mức độ</th>") + "<th>Số bản ghi</th></tr></thead><tbody>";
  rows.forEach((r, i) => {
    const lv = levelOf(r.tac_cao_diem);
    html += `<tr><td>${i + 1}</td><td><b>${r.ten_duong}</b></td>
      <td><span class="type-tag">${HIGHWAY_VI[r.loai_duong] || r.loai_duong || "–"}</span></td>
      ${theoTiLe ? `<td><b>${pct(r.ti_le_tac)}</b></td>` : ""}
      <td>${fmt(r.tac_cao_diem)}</td>
      ${theoTiLe ? "" : `<td><span class="pill" style="background:${lv.color}">${lv.name}</span></td>`}
      <td>${r.so_o === null ? "–" : r.so_o.toLocaleString("vi-VN")}</td></tr>`;
  });
  document.getElementById("top-table").innerHTML = html + "</tbody>";
}

/* ============================================================
   TRANG 4 — BẢN ĐỒ
   ============================================================ */
let mapObj = null, mapLayers = null, mapMode = "sang", mapDirty = false;

function parseWKT(wkt) {
  const m = wkt.match(/LINESTRING\s*\((.*)\)/i);
  if (!m) return null;
  return m[1].split(",").map(p => {
    const [lng, lat] = p.trim().split(/\s+/).map(Number);
    return [lat, lng];
  });
}

function initMap() {
  if (mapObj) return;
  mapObj = L.map("map", { preferCanvas: true }).setView([21.028, 105.834], 12);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "© OpenStreetMap",
  }).addTo(mapObj);
  mapLayers = L.layerGroup().addTo(mapObj);
  window.__map = mapObj;
  mapDirty = true;
  document.getElementById("mode-sang").addEventListener("click", () => setMapMode("sang"));
  document.getElementById("mode-chieu").addEventListener("click", () => setMapMode("chieu"));
}

function setMapMode(mode) {
  mapMode = mode;
  document.getElementById("mode-sang").classList.toggle("active", mode === "sang");
  document.getElementById("mode-chieu").classList.toggle("active", mode === "chieu");
  drawMap();
}

function drawMap() {
  if (!mapLayers) return;
  mapLayers.clearLayers();
  mapDirty = false;
  const key = mapMode === "sang" ? "tac_sang" : "tac_chieu";
  const bounds = [];
  for (const r of DATA.map) {
    const v = r[key];
    const latlngs = parseWKT(r.wkt);
    if (!latlngs) continue;
    // Màu theo 4 mức chung nhóm để khớp chú thích (không dùng thang chuyển dần)
    const col = v === null ? "#94a3b8" : levelOf(v).color;
    L.polyline(latlngs, { color: col, weight: 3.5, opacity: 0.9 })
      .bindPopup(
        `<b>${r.ten_duong || "(Chưa có tên)"}</b><br>` +
        `Cao điểm sáng: <b>${fmt(r.tac_sang)}</b> (${levelOf(r.tac_sang).name})<br>` +
        `Cao điểm chiều: <b>${fmt(r.tac_chieu)}</b> (${levelOf(r.tac_chieu).name})` +
        `<br><span style="color:#64748b">Mã OSM: ${r.osm_way_id}</span>`
      )
      .addTo(mapLayers);
    bounds.push(...latlngs);
  }
  if (bounds.length) mapObj.fitBounds(bounds, { padding: [20, 20] });
}

function renderBanDo() {
  if (mapObj) drawMap();
  else mapDirty = true; // map chưa init (tab chưa mở) — sẽ vẽ khi mở tab
}

/* ============================================================
   TRANG 5 — SO SÁNH NGUỒN
   ============================================================ */
let chartNguon = null;

function renderNguon() {
  const rows = DATA.nguon;
  const labels = rows.map(r => r.gio + "h");
  if (chartNguon) { chartNguon.destroy(); }
  chartNguon = new Chart(document.getElementById("chart-nguon"), {
    type: "line",
    data: {
      labels,
      datasets: [
        // Hợp nhất là số liệu chính → nét liền, đậm, vẽ trên cùng; hai nguồn gốc nét đứt, mảnh
        { label: "Hợp nhất", data: rows.map(r => r.hop_nhat), borderColor: "#2563EB", backgroundColor: "#2563EB",
          tension: 0.3, pointRadius: 2.5, borderWidth: 3, order: 0 },
        { label: "TomTom", data: rows.map(r => r.tomtom), borderColor: "#0D9488", backgroundColor: "#0D9488",
          borderDash: [6, 4], tension: 0.3, pointRadius: 0, borderWidth: 1.8, order: 1 },
        { label: "HERE (đã hiệu chỉnh)", data: rows.map(r => r.here_hieu_chinh), borderColor: "#D97706", backgroundColor: "#D97706",
          borderDash: [2, 3], tension: 0.3, pointRadius: 0, borderWidth: 1.8, order: 2 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { boxWidth: 34, boxHeight: 0 } }, // ô chú thích dạng đoạn thẳng, giữ nét đứt
        tooltip: { callbacks: { label: c => `${c.dataset.label}: ${fmt(c.parsed.y)}` } },
      },
      scales: { y: { suggestedMin: 0, suggestedMax: 0.7, title: { display: true, text: "Chỉ số ùn tắc (0–1)" } } },
    },
  });
  renderKhop();
}

function renderKhop() {
  const panel = document.getElementById("khop-panel");
  if (!panel) return;
  panel.hidden = !DATA.khop.length;
  if (!DATA.khop.length) return;
  const TEN = { "": "Cả ngày", "Ngay 6-23h": "Ban ngày 6–23h", "Dem 0-5h": "Ban đêm 0–5h" };
  const thuTu = ["", "Ngay 6-23h", "Dem 0-5h"];
  const rows = [...DATA.khop].sort((a, b) => thuTu.indexOf(a.khung) - thuTu.indexOf(b.khung));
  let html = "<thead><tr><th>Khung giờ</th><th>Hệ số tương quan</th><th>Chênh lệch trung bình</th></tr></thead><tbody>";
  for (const r of rows) {
    html += `<tr><td><b>${TEN[r.khung] || r.khung}</b></td><td>${fmt(r.tuong_quan)}</td><td>${fmt(r.lech_tb)}</td></tr>`;
  }
  document.getElementById("khop-table").innerHTML = html + "</tbody>";
}

/* ============================================================
   TRANG 6 — HIỆN TẠI (traffic_live)
   ============================================================ */
let mapLive = null, mapLiveLayers = null, liveFitDone = false, liveTimer = null;

function initMapLive() {
  if (mapLive) return;
  mapLive = L.map("map-live", { preferCanvas: true }).setView([21.028, 105.834], 12);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "© OpenStreetMap",
  }).addTo(mapLive);
  mapLiveLayers = L.layerGroup().addTo(mapLive);
  document.getElementById("live-refresh").addEventListener("click", refreshLive);
}

function drawLive() {
  if (!mapLiveLayers) return;
  mapLiveLayers.clearLayers();
  const bounds = [];
  for (const r of DATA.live) {
    const latlngs = parseWKT(r.wkt);
    if (!latlngs) continue;
    const v = r.congestion;
    // Màu theo 4 mức chung nhóm để khớp chú thích (như trang 4)
    L.polyline(latlngs, { color: v === null ? "#94a3b8" : levelOf(v).color, weight: 3.5, opacity: 0.9 })
      .bindPopup(
        `<b>${r.ten_duong || "(Chưa có tên)"}</b><br>` +
        `Chỉ số ùn tắc: <b>${fmt(v)}</b> (${levelOf(v).name})` +
        `<br><span style="color:#64748b">Mã OSM: ${r.osm_way_id}</span>`
      )
      .addTo(mapLiveLayers);
    bounds.push(...latlngs);
  }
  if (bounds.length && !liveFitDone) {
    mapLive.fitBounds(bounds, { padding: [20, 20] });
    liveFitDone = true;
  }
}

function renderHienTai() {
  const empty = document.getElementById("live-empty");
  const cu = document.getElementById("live-cu");
  if (!DATA.live.length) {
    empty.hidden = false;
    document.getElementById("map-live").style.display = "none";
    document.getElementById("live-time").textContent = "–";
    if (cu) cu.hidden = true;
    return;
  }
  empty.hidden = true;
  document.getElementById("map-live").style.display = "";
  document.getElementById("live-time").textContent = "⏱ " + (DATA.live[0].luc || "–");
  // Cảnh báo dữ liệu cũ: mốc mới nhất trễ quá 45 phút so với giờ hiện tại (Việt Nam)
  const tuoi = tuoiPhutLive();
  if (cu) cu.hidden = !(tuoi !== null && tuoi > 45);
  if (mapLive) drawLive(); // map chưa init thì activatePage sẽ lo khi mở tab
}

/* Số phút từ mốc live mới nhất đến bây giờ (so theo giờ Việt Nam). null = không đọc được */
function tuoiPhutLive() {
  const m = (DATA.live[0] && DATA.live[0].luc || "").match(/^(\d{1,2})\/(\d{1,2})\s+(\d{1,2}):(\d{2})$/);
  if (!m) return null;
  // "bây giờ" theo Asia/Ho_Chi_Minh (dashboard có thể mở ở máy đặt múi giờ khác)
  const parts = new Date().toLocaleString("sv-SE", { timeZone: "Asia/Ho_Chi_Minh" }); // "YYYY-MM-DD HH:MM:SS"
  const bay = new Date(parts.replace(" ", "T"));
  const luc = new Date(bay.getFullYear(), m[2] - 1, +m[1], +m[3], +m[4]);
  if (bay - luc < -12 * 3600e3) luc.setFullYear(luc.getFullYear() - 1); // mốc cuối năm, máy qua năm mới
  return Math.round((bay - luc) / 60000);
}

/* Tự tải lại live.csv mỗi 5 phút + nút làm mới */
async function refreshLive() {
  try {
    const res = await fetch(`data/${FILE_NAMES.live}`, { cache: "no-store" });
    if (!res.ok) return;
    const rows = parseCSV(await res.text());
    if (!rows.length) return;
    DATA.live = rows;
    normalize();
    renderHienTai();
  } catch { /* file:// hoặc lỗi mạng — bỏ qua lượt này */ }
}

function startLiveTimer() {
  if (liveTimer) return;
  liveTimer = setInterval(refreshLive, 5 * 60 * 1000);
}

/* ============================================================
   TRANG 7 — DỰ BÁO
   Dữ liệu thật (export_bigquery.py --dubao): data/du_bao_ds.csv = danh sách ~750 tuyến,
   data/du_bao/<id>.csv = dự báo của từng tuyến, chỉ tải khi người dùng chọn tuyến đó.
   Chưa có danh sách thì dùng file mẫu data/du_bao.csv (gộp mọi tuyến trong một file).
   ============================================================ */
let chartDuBao = null, dubaoSetup = false;
const DB = { tach: false, ds: [], ten: "", tam: null, ngay: "", rows: [], cache: new Map(), goiY: [], chon: -1 };

const DB_SLOT = r => r.ngay + " " + r.gio; // khoá sắp xếp theo thời gian
const THU_VN = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];
const boDau = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
const boTienTo = s => s.replace(/^(duong|pho|ngo|quoc lo|dai lo|cau)\s+/, "");

function renderDuBao() {
  const box = document.getElementById("dubao-empty");
  const panel = document.getElementById("dubao-noi-dung");
  DB.tach = DATA.dsdubao.length > 0;
  if (!DB.tach && !DATA.dubao.length) {
    box.hidden = false; panel.hidden = true;
    return;
  }
  box.hidden = true; panel.hidden = false;
  document.getElementById("dubao-badge").hidden = DB.tach || DATA.danhgia.length > 0;
  if (dubaoSetup) return;
  dubaoSetup = true;

  if (DB.tach) {
    DB.ds = DATA.dsdubao.map(r => ({ id: r.id, ten: r.ten_duong, loai: r.loai, so_doan: r.so_doan, ti_le_tac: r.ti_le_tac }));
  } else {
    const dem = {};
    for (const r of DATA.dubao) dem[r.ten_duong] = (dem[r.ten_duong] || 0) + 1;
    DB.ds = Object.keys(dem).sort((a, b) => dem[b] - dem[a]).map(ten => ({ id: null, ten, loai: "", so_doan: null }));
  }
  for (const t of DB.ds) t.khoa = boDau(t.ten);

  const chips = document.getElementById("db-chips");
  chips.innerHTML = DB.ds.slice(0, 8).map((t, i) =>
    `<button class="chip" data-i="${i}">${t.ten.replace(/^(Đường|Phố) (?=\p{Lu})/u, "")}</button>`).join("");
  chips.addEventListener("click", e => {
    const b = e.target.closest(".chip");
    if (b) chonTuyen(DB.ds[+b.dataset.i]);
  });

  const tim = document.getElementById("db-tim");
  const goiY = document.getElementById("db-goi-y");
  tim.addEventListener("input", () => { DB.chon = -1; veGoiY(tim.value); });
  tim.addEventListener("focus", () => veGoiY(tim.value));
  tim.addEventListener("blur", () => setTimeout(() => { goiY.hidden = true; }, 150));
  tim.addEventListener("keydown", e => {
    if (goiY.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const n = DB.goiY.length;
      if (!n) return;
      DB.chon = (DB.chon + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
      veGoiY(tim.value, true);
    } else if (e.key === "Enter") {
      const t = DB.goiY[DB.chon >= 0 ? DB.chon : 0];
      if (t) { chonTuyen(t); tim.blur(); }
    } else if (e.key === "Escape") {
      tim.blur();
    }
  });
  goiY.addEventListener("mousedown", e => {
    const d = e.target.closest(".gy");
    if (d) { e.preventDefault(); chonTuyen(DB.goiY[+d.dataset.i]); tim.blur(); }
  });

  document.getElementById("db-ngay").addEventListener("change", e => { DB.ngay = e.target.value; drawDuBao(); });
  document.getElementById("db-tam").addEventListener("click", e => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    DB.tam = +b.dataset.tam;
    for (const x of document.querySelectorAll("#db-tam .seg-btn")) x.classList.toggle("active", x === b);
    drawDuBao();
  });

  const lon = DB.ds.filter(t => (t.so_doan || 0) >= 20 && t.ti_le_tac !== null && t.ti_le_tac !== undefined);
  chonTuyen(lon.length ? lon.reduce((a, b) => (b.ti_le_tac > a.ti_le_tac ? b : a)) : DB.ds[0]);
}

function veGoiY(q, giuDanhSach = false) {
  const goiY = document.getElementById("db-goi-y");
  if (!giuDanhSach) {
    const tu = boDau(q.trim()).split(/\s+/).filter(Boolean);
    if (!tu.length) {
      DB.goiY = DB.ds.slice(0, 12);
    } else {
      const q0 = tu.join(" ");
      DB.goiY = DB.ds.filter(t => tu.every(w => t.khoa.includes(w)))
        .map(t => ({ t, dau: boTienTo(t.khoa).startsWith(q0) || t.khoa.startsWith(q0) ? 0 : 1 }))
        .sort((a, b) => a.dau - b.dau)
        .slice(0, 12).map(x => x.t);
    }
  }
  const tieuDe = q.trim() ? "" : `<div class="gy-dau">Tuyến chính · Nhập tên để tìm trong ${DB.ds.length.toLocaleString("vi-VN")} tuyến</div>`;
  goiY.innerHTML = DB.goiY.length
    ? tieuDe + DB.goiY.map((t, i) =>
        `<div class="gy${i === DB.chon ? " on" : ""}" data-i="${i}"><b>${t.ten}</b>` +
        (t.loai ? `<span class="type-tag">${HIGHWAY_VI[t.loai] || t.loai}</span>` : "") +
        (t.so_doan ? `<span class="muted">${t.so_doan} đoạn</span>` : "") + "</div>").join("")
    : `<div class="gy-trong">Không tìm thấy tuyến phù hợp với "${q.trim()}". Hãy thử nhập ngắn hơn, ví dụ chỉ tên riêng của tuyến.</div>`;
  goiY.hidden = false;
}

async function chonTuyen(t) {
  if (!t) return;
  DB.ten = t.ten;
  document.getElementById("db-goi-y").hidden = true;
  document.getElementById("db-tim").value = "";
  document.getElementById("db-ten").textContent = t.ten;
  document.getElementById("db-mota").textContent =
    [HIGHWAY_VI[t.loai] || t.loai, t.so_doan ? `${t.so_doan} đoạn đường` : ""].filter(Boolean).join(" · ");
  try {
    DB.rows = await taiTuyen(t);
  } catch {
    DB.rows = [];
    document.getElementById("db-mota").textContent = "Không tải được dữ liệu của tuyến này. Vui lòng mở dashboard qua http://localhost.";
  }
  if (DB.ten !== t.ten) return; // người dùng đã chọn tuyến khác trong lúc đang tải
  // Bỏ ngày chỉ có vài mốc lẻ (vd 16/12 00:00–00:30: dự báo tràn qua nửa đêm của ngày cuối)
  const demNgay = {};
  for (const r of DB.rows) demNgay[r.ngay] = (demNgay[r.ngay] || 0) + 1;
  const nhieuNhat = Math.max(0, ...Object.values(demNgay));
  DB.rows = DB.rows.filter(r => demNgay[r.ngay] >= nhieuNhat * 0.2);

  const tams = [...new Set(DB.rows.map(r => r.horizon_min))].filter(v => v !== null).sort((a, b) => a - b);
  if (!tams.includes(DB.tam)) DB.tam = tams[0] ?? null;
  document.getElementById("db-tam").innerHTML = tams.map(m =>
    `<button class="seg-btn${m === DB.tam ? " active" : ""}" data-tam="${m}">${m} phút</button>`).join("");
  const ngays = [...new Set(DB.rows.map(r => r.ngay))].sort();
  if (!ngays.includes(DB.ngay)) DB.ngay = "";
  document.getElementById("db-ngay").innerHTML = `<option value="">Tất cả các ngày</option>` +
    ngays.map(d => {
      const x = new Date(d + "T00:00:00");
      return `<option value="${d}"${d === DB.ngay ? " selected" : ""}>${THU_VN[x.getDay()]} ${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}</option>`;
    }).join("");
  drawDuBao();
}

async function taiTuyen(t) {
  if (!DB.tach) return DATA.dubao.filter(r => r.ten_duong === t.ten);
  if (DB.cache.has(t.id)) return DB.cache.get(t.id);
  const res = await fetch(`data/du_bao/${t.id}.csv`, { cache: "no-store" });
  if (!res.ok) throw new Error(t.id);
  const rows = parseCSV(await res.text()).map(r => ({
    ten_duong: t.ten, ngay: r.ngay || "", gio: r.gio || "",
    horizon_min: num(r.horizon_min), thuc_te: num(r.thuc_te), du_bao: num(r.du_bao),
  })).filter(r => r.ngay);
  DB.cache.set(t.id, rows);
  return rows;
}

function drawDuBao() {
  const rows = DB.rows
    .filter(r => r.horizon_min === DB.tam && (!DB.ngay || r.ngay === DB.ngay))
    .sort((a, b) => DB_SLOT(a).localeCompare(DB_SLOT(b)));
  veTheTuyen(rows);
  veBangSaiSo();
  if (chartDuBao) { chartDuBao.destroy(); chartDuBao = null; }
  if (!rows.length) return;

  // Trục ngang giữ dạng cũ (các mốc nối liền nhau), nhưng làm rõ ranh giới ngày:
  // mốc đầu mỗi ngày luôn có nhãn ngày in đậm + vạch dọc đậm; các mốc khác chỉ hiện giờ chẵn.
  const dauNgay = new Set(rows.map((r, i) => (i === 0 || r.ngay !== rows[i - 1].ngay ? i : -1)).filter(i => i >= 0));
  const motNgay = !!DB.ngay;
  // Chọn khoảng cách nhãn theo độ rộng thật của biểu đồ để nhãn không đè nhau
  const rong = Math.max(300, document.getElementById("chart-du-bao").parentElement.clientWidth - 70);
  const pxMoc = rong / rows.length;                         // số pixel cho mỗi mốc 15 phút
  const buocGio = [1, 2, 3, 4, 6, 12].find(b => b * 4 * pxMoc >= 48) || 12;
  const cachToiThieu = Math.ceil(62 / pxMoc);               // khoảng trống quanh nhãn ngày
  const ganDauNgay = i => [...dauNgay].some(d => i !== d && Math.abs(i - d) < cachToiThieu);
  const nhanNgay = r => {
    const d = new Date(r.ngay + "T00:00:00");
    return `${THU_VN[d.getDay()]} ${r.ngay.slice(8, 10)}/${r.ngay.slice(5, 7)}`;
  };
  const coNhan = i => {
    if (dauNgay.has(i) && !motNgay) return "ngay";
    const [h, m] = rows[i].gio.split(":").map(Number);
    const lech = r => { const [a, b] = r.gio.split(":").map(Number); return a * 60 + b; };
    // giờ chẵn; nếu mốc đúng giờ bị thiếu (đêm crawl 30 phút) thì lấy mốc đầu tiên sau giờ chẵn
    const dung = m === 0 || (i > 0 && rows[i - 1].ngay === rows[i].ngay && lech(rows[i - 1]) < h * 60);
    return dung && h % buocGio === 0 && (motNgay || !ganDauNgay(i)) ? "gio" : "";
  };
  const loai = rows.map((_, i) => coNhan(i));

  // Ghi chú khung giờ: trục chia đều theo mốc dữ liệu, không theo đồng hồ, nên nói rõ mỗi ngày từ mấy giờ đến mấy giờ
  const phut = r => +r.gio.slice(0, 2) * 60 + +r.gio.slice(3, 5);
  const tu = rows.reduce((a, r) => (phut(r) < phut(a) ? r : a)).gio;
  const den = rows.reduce((a, r) => (phut(r) > phut(a) ? r : a)).gio;
  const thua = rows.some((r, i) => i > 0 && r.ngay === rows[i - 1].ngay && phut(r) - phut(rows[i - 1]) > 15);
  document.getElementById("db-khung-note").textContent =
    `Mỗi ngày hiển thị từ ${tu} đến ${den} (khung giờ có dự báo). Các mốc ${thua ? "ban ngày cách nhau 15 phút, ban đêm 30 phút" : "cách nhau 15 phút"} ` +
    "và được xếp đều nhau trên trục, nên mốc 12h không nằm chính giữa ngày.";

  chartDuBao = new Chart(document.getElementById("chart-du-bao"), {
    type: "line",
    data: {
      labels: rows.map(r => r.gio),
      datasets: [
        { label: "Thực tế", data: rows.map(r => r.thuc_te), borderColor: "#171717", backgroundColor: "#17171714", tension: 0.2, pointRadius: 0, borderWidth: 2, fill: true },
        { label: `Dự báo (trước ${DB.tam} phút)`, data: rows.map(r => r.du_bao), borderColor: COLORS.red, borderDash: [6, 4], tension: 0.2, pointRadius: 0, borderWidth: 1.8 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        tooltip: {
          callbacks: {
            title: items => `${nhanNgay(rows[items[0].dataIndex])} · ${rows[items[0].dataIndex].gio}`,
            label: c => `${c.dataset.label}: ${fmt(c.parsed.y)} (${levelOf(c.parsed.y).name})`,
          },
        },
      },
      scales: {
        x: {
          ticks: {
            autoSkip: false, maxRotation: 0,
            // Chart.js bỏ các mốc có nhãn null nên chỉ số mốc bị lệch: tra theo tick.value (= chỉ số dòng)
            callback: v => loai[v] === "ngay" ? nhanNgay(rows[v]) : loai[v] === "gio" ? `${+rows[v].gio.slice(0, 2)}h` : null,
            font: c => (c.tick && loai[c.tick.value] === "ngay" ? { weight: "bold", size: 12 } : { size: 11 }),
            color: c => (c.tick && loai[c.tick.value] === "ngay" ? "#0f172a" : "#64748b"),
          },
          grid: {
            color: c => (c.tick && loai[c.tick.value] === "ngay" ? "rgba(15,23,42,.5)" : "rgba(0,0,0,.05)"),
            lineWidth: c => (c.tick && loai[c.tick.value] === "ngay" ? 1.5 : 1),
          },
        },
        y: { suggestedMin: 0, suggestedMax: 0.8, title: { display: true, text: "Chỉ số ùn tắc (0–1)" } },
      },
    },
  });
}

function veTheTuyen(rows) {
  const cap = rows.filter(r => r.thuc_te !== null && r.du_bao !== null);
  const pham_vi = `Dự báo trước ${DB.tam} phút · ${DB.ngay ? DB.ngay.slice(8, 10) + "/" + DB.ngay.slice(5, 7) : "Tất cả các ngày"}`;
  document.getElementById("db-mae").textContent = cap.length
    ? fmt(cap.reduce((a, r) => a + Math.abs(r.du_bao - r.thuc_te), 0) / cap.length) : "–";
  document.getElementById("db-mae-note").textContent = `${pham_vi}`;
  document.getElementById("db-dung").textContent = cap.length
    ? pct(cap.filter(r => levelOf(r.du_bao).name === levelOf(r.thuc_te).name).length / cap.length) : "–";
  const tac = cap.filter(r => r.thuc_te >= 0.6);
  document.getElementById("db-tac").textContent = tac.length
    ? pct(tac.filter(r => r.du_bao >= 0.6).length / tac.length) : "–";
  document.getElementById("db-tac-note").textContent = tac.length
    ? `Trên ${tac.length.toLocaleString("vi-VN")} thời điểm tắc thực tế (≥ 0,6)`
    : "Không có thời điểm tắc trong khoảng đang xem";
}

const DG_MO_HINH = "final_index", DG_GIU_NGUYEN = "giu_nguyen_hien_tai", DG_LICH_SU = "trung_binh_lich_su";
const DG_CAP = { doan: "Từng đoạn", duong: "Toàn tuyến" };

function veBangSaiSo() {
  if (DATA.danhgia.length) { veBangDanhGia(); return; }
  const tams = [...new Set(DB.rows.map(r => r.horizon_min))]
    .filter(v => v !== null).sort((a, b) => a - b);
  const hang = tams.map(tam => {
    const rows = DB.rows
      .filter(r => r.horizon_min === tam)
      .sort((a, b) => DB_SLOT(a).localeCompare(DB_SLOT(b)));
    if (!rows.length) return null;

    // (1) Giữ nguyên giá trị gần nhất: dự báo(t) = thực tế(t − tầm).
    // Tra theo giờ, không lùi theo số dòng: ban đêm crawl 30 phút/lần nên các dòng không cách đều 15 phút.
    const theoMoc = new Map(rows.map(r => [DB_SLOT(r), r.thuc_te]));
    const lui = r => {
      const d = new Date(`${r.ngay}T${r.gio}:00`);
      d.setMinutes(d.getMinutes() - tam);
      return d.toLocaleString("sv-SE").slice(0, 16); // "YYYY-MM-DD HH:MM", cùng dạng DB_SLOT
    };
    const persistence = rows.map(r => {
      const truoc = theoMoc.get(lui(r));
      return truoc === undefined || truoc === null || r.thuc_te === null ? null : Math.abs(r.thuc_te - truoc);
    });

    // (2) Trung bình cùng giờ: dự báo(t) = trung bình thực tế cùng giờ các ngày
    const theo_gio = {};
    for (const r of rows) {
      if (!theo_gio[r.gio]) theo_gio[r.gio] = [];
      theo_gio[r.gio].push(r.thuc_te);
    }
    const tb_gio = Object.fromEntries(Object.entries(theo_gio)
      .map(([g, v]) => [g, v.reduce((a, b) => a + b, 0) / v.length]));
    const cung_gio = rows.map(r => Math.abs(r.thuc_te - tb_gio[r.gio]));

    const mae = arr => {
      const hop = arr.filter(v => v !== null);
      return hop.length ? hop.reduce((a, b) => a + b, 0) / hop.length : null;
    };
    return {
      tam,
      mo_hinh: mae(rows.map(r => r.du_bao === null || r.thuc_te === null ? null : Math.abs(r.du_bao - r.thuc_te))),
      giu_nguyen: mae(persistence),
      cung_gio: mae(cung_gio),
    };
  }).filter(Boolean);

  let html = "<thead><tr><th>Dự báo trước</th><th>MAE mô hình</th><th>MAE giữ nguyên</th><th>MAE TB cùng giờ</th></tr></thead><tbody>";
  for (const r of hang) {
    html += `<tr><td><b>${r.tam} phút</b></td><td>${fmt(r.mo_hinh)}</td><td>${fmt(r.giu_nguyen)}</td><td>${fmt(r.cung_gio)}</td></tr>`;
  }
  document.getElementById("db-sai-so").innerHTML = html + "</tbody>";
}

function veBangDanhGia() {
  const tra = (cap, scope, tam, model) =>
    DATA.danhgia.find(r => r.granularity === cap && r.scope === scope && r.horizon_min === tam && r.model === model) || {};
  const tams = [...new Set(DATA.danhgia.map(r => r.horizon_min))].filter(v => v !== null).sort((a, b) => a - b);
  const th = (ten, giai) => `<th class="co-giai" title="${giai}">${ten}</th>`;
  let html = "<thead><tr>" +
    th("Cấp", "Toàn tuyến: trung bình các đoạn cùng tên đường. Từng đoạn: tính riêng từng đoạn.") +
    "<th>Khung giờ</th><th>Dự báo trước</th>" +
    th("MAE mô hình", "Sai số tuyệt đối trung bình của mô hình. Càng thấp càng tốt.") +
    th("MAE giữ nguyên", "Phương pháp so sánh: coi giá trị tương lai bằng giá trị hiện tại.") +
    th("MAE TB cùng giờ", "Phương pháp so sánh: lấy trung bình cùng khung giờ các ngày trước.") +
    th("Đúng mức độ", "Tỉ lệ dự báo đúng 1 trong 4 mức: Thoáng, Đông, Ùn, Tắc.") +
    th("Phát hiện tắc", "Trong các thời điểm thực tế tắc (≥ 0,6), tỉ lệ mô hình dự báo là tắc.") +
    th("Cảnh báo tắc đúng", "Trong các lần mô hình dự báo tắc, tỉ lệ thực tế có tắc.") +
    "</tr></thead><tbody>";
  for (const cap of ["duong", "doan"]) {
    for (const scope of ["cả ngày", "giờ cao điểm"]) {
      for (const tam of tams) {
        const m = tra(cap, scope, tam, DG_MO_HINH);
        if (m.mae === undefined) continue;
        html += `<tr><td>${DG_CAP[cap]}</td><td>${scope[0].toUpperCase() + scope.slice(1)}</td><td><b>${tam} phút</b></td>` +
          `<td><b>${fmt(m.mae)}</b></td><td>${fmt(tra(cap, scope, tam, DG_GIU_NGUYEN).mae)}</td>` +
          `<td>${fmt(tra(cap, scope, tam, DG_LICH_SU).mae)}</td><td>${pct(m.trung_dung_muc)}</td>` +
          `<td>${pct(m.bat_duoc_ca_tac)}</td><td>${pct(m.bao_tac_la_dung)}</td></tr>`;
      }
    }
  }
  document.getElementById("db-sai-so").innerHTML = html + "</tbody>";
  const r0 = DATA.danhgia[0];
  const bo1012 = r0.eval_start <= "2026-12-10" && r0.eval_end >= "2026-12-10" ? ", không tính 10/12" : "";
  document.getElementById("db-sai-so-note").innerHTML = "<b>Ghi chú:</b><ul>" +
    `<li>Đánh giá trên dữ liệu ${dmyVN(r0.eval_start)} – ${dmyVN(r0.eval_end)}${bo1012}, không dùng để huấn luyện mô hình.</li>` +
    "<li>MAE càng thấp càng tốt. Di chuột vào tiêu đề cột để xem giải thích.</li></ul>";
}
function dmyVN(s) { return s ? new Date(s + "T00:00:00").toLocaleDateString("vi-VN") : "–"; }

/* ---------- Khởi động ---------- */
function renderAll() {
  renderTongQuan();
  renderTheoGio();
  renderTop();
  renderBanDo();
  renderNguon();
  renderHienTai();
  renderTiLe4Muc();
}

async function init() {
  setupDrop();
  const missing = await loadAll();
  try {
    const meta = await (await fetch("data/_meta.json", { cache: "no-store" })).json();
    if (meta && meta.demo) document.getElementById("demo-badge").hidden = false;
  } catch { /* không có _meta.json — bỏ qua */ }

  if (missing.length) {
    showOverlay("Chưa có đủ dữ liệu", MISSING_HTML(missing));
    return;
  }
  normalize();
  setupDateRange();
  renderAll();
  activatePage(currentHash());
}

init();

for (const bar of document.querySelectorAll(".sticky-bar")) {
  const moc = bar.previousElementSibling;
  if (!moc || !moc.classList.contains("sticky-sentinel") || !("IntersectionObserver" in window)) continue;
  new IntersectionObserver(([e]) => bar.classList.toggle("is-stuck", !e.isIntersecting && e.boundingClientRect.top < 0))
    .observe(moc);
}
