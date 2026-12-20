/* ============================================================
   Dashboard Giao thông Hà Nội — TV4
   Đọc dữ liệu từ 5 file CSV trong thư mục data/ (xuất từ BigQuery).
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
};

const DATA = { daily: [], heatmap: [], top: [], map: [], nguon: [], live: [], tile: [], dubao: [] };
const FILE_NAMES = {
  daily: "daily.csv",
  heatmap: "heatmap.csv",
  top: "top_duong.csv",
  map: "ban_do_cao_diem.csv",
  nguon: "so_sanh_nguon.csv",
  live: "live.csv",
  tile: "ti_le_4_muc.csv",
  dubao: "du_bao.csv",
};
/* File tuỳ chọn: thiếu thì chỉ trang tương ứng báo trống, không chặn dashboard.
   Lưu ý so đúng TÊN FILE CÓ PHẦN MỞ RỘNG ("live.csv", không phải "live"). */
const OPTIONAL_FILES = new Set(["live.csv", "ti_le_4_muc.csv", "du_bao.csv"]);

/* ---------- Tiện ích ---------- */
function fmt(v, digits = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return Number(v).toLocaleString("vi-VN", { maximumFractionDigits: digits });
}
function pct(v) { return v === null || v === undefined ? "–" : (v * 100).toLocaleString("vi-VN", { maximumFractionDigits: 1 }) + "%"; }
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
  if (v < 0.2) return { name: "Thoảng", color: COLORS.green };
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
      const res = await fetch(`data/${file}`, { cache: "no-store" });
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
  })).filter(r => r.date).sort((a, b) => a.date.localeCompare(b.date));
  // Ngày chưa trọn (chỉ có dữ liệu ban đêm) không có số giờ cao điểm → bỏ,
  // nếu không biểu đồ Tổng quan sẽ tụt xuống ở ngày cuối (mục 2a việc cần làm)
  const duTron = DATA.daily.filter(r => r.tac_cao_diem !== null);
  if (duTron.length >= 3 && duTron.length >= DATA.daily.length / 2) DATA.daily = duTron;

  DATA.heatmap = DATA.heatmap.map(r => ({
    thu_so: +r.thu_so, thu: r.thu, gio: +r.gio, tac_tb: num(r.tac_tb),
  }));

  DATA.top = DATA.top.map(r => ({
    ten_duong: r.ten_duong, loai_duong: r.loai_duong || "",
    tac_cao_diem: num(r.tac_cao_diem), so_o: num(r.so_o),
  })).sort((a, b) => b.tac_cao_diem - a.tac_cao_diem);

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
  <div id="drop-zone">📥 Kéo-thả file CSV vào đây (daily.csv, heatmap.csv, top_duong.csv,<br>ban_do_cao_diem.csv, so_sanh_nguon.csv, live.csv, ti_le_4_muc.csv, du_bao.csv)</div>`;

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
  const d0 = new Date(rows[0].date + "T00:00:00"), d1 = new Date(rows[rows.length - 1].date + "T00:00:00");

  document.getElementById("sc-tac-tb").textContent = fmt(tacTb);
  document.getElementById("sc-tac-tb").style.color = levelOf(tacTb).color;
  document.getElementById("sc-tac-tb-note").textContent =
    `từ ${d0.toLocaleDateString("vi-VN")} đến ${d1.toLocaleDateString("vi-VN")} (${rows.length} ngày)`;
  document.getElementById("sc-ti-le-tac").textContent = pct(tiLe);
  document.getElementById("sc-so-tuyen").textContent = Math.round(soTuyen).toLocaleString("vi-VN");
  document.getElementById("sc-so-tuyen-note").textContent = "trung bình mỗi ngày";

  const labels = rows.map(r => {
    const d = new Date(r.date + "T00:00:00");
    return d.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit" });
  });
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
        { label: "Tắc trung bình cả ngày", data: rows.map(r => r.tac_tb), borderColor: "#C00000", backgroundColor: "#C0000022", tension: 0.25, fill: true, pointRadius: 2, borderWidth: 2 },
        { label: "Giờ cao điểm", data: rows.map(r => r.tac_cao_diem), borderColor: "#8f8f8f", borderDash: [5, 4], tension: 0.25, pointRadius: 2, borderWidth: 1.5 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        y: { suggestedMin: 0, suggestedMax: 0.6, title: { display: true, text: "Chỉ số tắc (0–1)" } },
      },
    },
  });
}

/* ---------- Biểu đồ tỉ lệ 4 mức theo ngày (cột chồng, %) ---------- */
let chartTile = null;
const MUC_4 = [
  { key: "Thoang", ten: "Thoảng", mau: COLORS.green },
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

  const labels = days.map(d => new Date(d + "T00:00:00").toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit" }));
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
        y: { stacked: true, max: 100, title: { display: true, text: "% số ô 15 phút" } },
      },
    },
  });
}

let drSetup = false;
function setupDateRange() {
  if (drSetup || !DATA.daily.length) return;
  drSetup = true;
  const start = document.getElementById("dr-start"), end = document.getElementById("dr-end");
  const min = DATA.daily[0].date, max = DATA.daily[DATA.daily.length - 1].date;
  start.min = end.min = min; start.max = end.max = max;
  start.value = min; end.value = max;
  const apply = () => { renderTongQuan(); renderTiLe4Muc(); document.getElementById("dr-info").textContent = ""; };
  start.addEventListener("change", apply);
  end.addEventListener("change", apply);
  document.getElementById("dr-reset").addEventListener("click", () => { start.value = min; end.value = max; apply(); });
}

/* ============================================================
   TRANG 2 — THEO GIỜ (heatmap)
   ============================================================ */
function renderTheoGio() {
  const cell = {};
  for (const r of DATA.heatmap) cell[`${r.thu_so}|${r.gio}`] = r.tac_tb;
  const t = document.getElementById("heatmap");
  let html = "<thead><tr><th>Thứ</th>";
  for (let g = 0; g < 24; g++) html += `<th>${g}</th>`;
  html += "</tr></thead><tbody>";
  for (const thu of THU_ORDER) {
    html += `<tr><th>${THU_SO_LABEL[thu]}</th>`;
    for (let g = 0; g < 24; g++) {
      const v = cell[`${thu}|${g}`];
      const v0 = v === undefined ? null : v;
      const peak = (g === 7 || g === 8 || g === 17 || g === 18) ? ' data-peaked="1"' : "";
      const col = v0 === null ? "#f1f5f9" : scaleColor(v0);
      const txt = v0 === null ? "–" : v0.toFixed(2).replace(".", ",");
      const dark = v0 !== null && (v0 > 0.5 || v0 < 0.12);
      html += `<td${peak} style="background:${col};${dark ? "color:#fff" : ""}" title="${THU_SO_LABEL[thu]} ${g}h: ${fmt(v0)}">${txt}</td>`;
    }
    html += "</tr>";
  }
  html += "</tbody>";
  t.innerHTML = html;
}

/* ============================================================
   TRANG 3 — TOP TUYẾN
   ============================================================ */
let chartTop = null;

function renderTop() {
  const rows = DATA.top.slice(0, 15);
  const ctx = document.getElementById("chart-top");
  if (chartTop) chartTop.destroy();
  chartTop = new Chart(ctx, {
    type: "bar",
    data: {
      labels: rows.map(r => r.ten_duong),
      datasets: [{
        label: "Tắc trung bình giờ cao điểm",
        data: rows.map(r => r.tac_cao_diem),
        backgroundColor: rows.map(r => levelOf(r.tac_cao_diem).color),
        borderRadius: 4,
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { suggestedMin: 0, suggestedMax: 0.7, title: { display: true, text: "Chỉ số tắc (0–1)" } },
      },
    },
  });
  renderTopTable();
}

function renderTopTable() {
  const rows = DATA.top;
  let html = "<thead><tr><th>#</th><th>Đường</th><th>Loại</th><th>Tắc cao điểm</th><th>Mức</th><th>Số ô dữ liệu</th></tr></thead><tbody>";
  rows.forEach((r, i) => {
    const lv = levelOf(r.tac_cao_diem);
    html += `<tr><td>${i + 1}</td><td><b>${r.ten_duong}</b></td>
      <td><span class="type-tag">${HIGHWAY_VI[r.loai_duong] || r.loai_duong || "–"}</span></td>
      <td>${fmt(r.tac_cao_diem)}</td>
      <td><span class="pill" style="background:${lv.color}">${lv.name}</span></td>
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
        `<b>${r.ten_duong || "(không tên)"}</b><br>` +
        `Cao điểm sáng: <b>${fmt(r.tac_sang)}</b> (${levelOf(r.tac_sang).name})<br>` +
        `Cao điểm chiều: <b>${fmt(r.tac_chieu)}</b> (${levelOf(r.tac_chieu).name})` +
        `<br><span style="color:#64748b">osm_way_id ${r.osm_way_id}</span>`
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
  document.getElementById("nguon-note").textContent =
    `Trung bình theo giờ các ngày gần nhất, chỉ tính các ô có cả 2 nguồn (n_sources = 2). HERE đã hiệu chỉnh về thang TomTom.`;
  if (chartNguon) { chartNguon.destroy(); }
  chartNguon = new Chart(document.getElementById("chart-nguon"), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "TomTom", data: rows.map(r => r.tomtom), borderColor: "#171717", tension: 0.3, pointRadius: 2, borderWidth: 2 },
        { label: "HERE (đã hiệu chỉnh)", data: rows.map(r => r.here_hieu_chinh), borderColor: COLORS.orange, tension: 0.3, pointRadius: 2, borderWidth: 2 },
        { label: "Hợp nhất", data: rows.map(r => r.hop_nhat), borderColor: COLORS.green, borderDash: [6, 4], tension: 0.3, pointRadius: 2, borderWidth: 1.5 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: { y: { suggestedMin: 0, suggestedMax: 0.7, title: { display: true, text: "Chỉ số tắc (0–1)" } } },
    },
  });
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
        `<b>${r.ten_duong || "(không tên)"}</b><br>` +
        `Hiện tại: <b>${fmt(v)}</b> (${levelOf(v).name})` +
        `<br><span style="color:#64748b">osm_way_id ${r.osm_way_id}</span>`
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
   TRANG 7 — DỰ BÁO (du_bao.csv; khi TV1 xong thay bằng
   export_bigquery.py --dubao từ traffic_forecast.predictions)
   ============================================================ */
let chartDuBao = null, dubaoSetup = false;

const DB_SLOT = r => r.ngay + " " + r.gio; // khoá sắp xếp theo thời gian

function renderDuBao() {
  const box = document.getElementById("dubao-empty");
  const panel = document.getElementById("dubao-noi-dung");
  if (!DATA.dubao.length) {
    if (box) box.hidden = false;
    if (panel) panel.hidden = true;
    return;
  }
  if (box) box.hidden = true;
  if (panel) panel.hidden = false;

  if (!dubaoSetup) {
    dubaoSetup = true;
    const duong = document.getElementById("db-duong");
    const ngay = document.getElementById("db-ngay");
    const tam = document.getElementById("db-tam");
    for (const d of [...new Set(DATA.dubao.map(r => r.ten_duong))].sort((a, b) => a.localeCompare(b, "vi"))) {
      duong.add(new Option(d, d));
    }
    for (const d of ["", ...new Set(DATA.dubao.map(r => r.ngay))].sort()) {
      if (d === "") { ngay.add(new Option("Tất cả các ngày", "")); continue; }
      ngay.add(new Option(new Date(d + "T00:00:00").toLocaleDateString("vi-VN"), d));
    }
    const tams = [...new Set(DATA.dubao.map(r => r.horizon_min))].filter(v => v !== null).sort((a, b) => a - b);
    tam.innerHTML = "";
    for (const t of tams) tam.add(new Option(t + " phút", t));
    duong.addEventListener("change", drawDuBao);
    ngay.addEventListener("change", drawDuBao);
    tam.addEventListener("change", drawDuBao);
  }
  drawDuBao();
}

function drawDuBao() {
  const duong = document.getElementById("db-duong").value;
  const ngay = document.getElementById("db-ngay").value;
  const tam = Number(document.getElementById("db-tam").value);
  const rows = DATA.dubao
    .filter(r => r.ten_duong === duong && r.horizon_min === tam && (!ngay || r.ngay === ngay))
    .sort((a, b) => DB_SLOT(a).localeCompare(DB_SLOT(b)));
  document.getElementById("db-khoang").textContent = rows.length
    ? `${duong} · tầm ${tam} phút` : "";
  if (!rows.length) return;

  // Nhãn trục x: hiện ngày ở mốc đầu mỗi ngày, còn lại chỉ giờ
  let truoc = "";
  const labels = rows.map(r => {
    const lab = r.ngay === truoc ? r.gio
      : r.ngay.slice(8) + "/" + r.ngay.slice(5, 7) + " " + r.gio;
    truoc = r.ngay;
    return lab;
  });
  if (chartDuBao) chartDuBao.destroy();
  chartDuBao = new Chart(document.getElementById("chart-du-bao"), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "Thực tế", data: rows.map(r => r.thuc_te), borderColor: "#171717", backgroundColor: "#17171714", tension: 0.2, pointRadius: 0, borderWidth: 2, fill: true },
        { label: "Dự báo", data: rows.map(r => r.du_bao), borderColor: COLORS.red, borderDash: [6, 4], tension: 0.2, pointRadius: 0, borderWidth: 1.8 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        y: { suggestedMin: 0, suggestedMax: 0.8, title: { display: true, text: "Chỉ số tắc (0–1)" } },
      },
    },
  });
  veBangSaiSo();
}

/* MAE: mô hình so với 2 cách đoán đơn giản (tính trên dữ liệu đang có) */
function veBangSaiSo() {
  const duong = document.getElementById("db-duong").value;
  const tams = [...new Set(DATA.dubao.filter(r => r.ten_duong === duong).map(r => r.horizon_min))]
    .filter(v => v !== null).sort((a, b) => a - b);
  const hang = tams.map(tam => {
    const rows = DATA.dubao
      .filter(r => r.ten_duong === duong && r.horizon_min === tam)
      .sort((a, b) => DB_SLOT(a).localeCompare(DB_SLOT(b)));
    if (!rows.length) return null;
    const buoc = tam / 15;

    // (1) Giữ nguyên giá trị gần nhất: dự báo(t) = thực tế(t − tầm)
    const persistence = rows.map((r, i) =>
      i >= buoc ? Math.abs(r.thuc_te - rows[i - buoc].thuc_te) : null);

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

  let html = "<thead><tr><th>Tầm dự báo</th><th>MAE mô hình</th><th>MAE giữ nguyên giá trị gần nhất</th><th>MAE trung bình cùng giờ</th></tr></thead><tbody>";
  for (const r of hang) {
    html += `<tr><td><b>${r.tam} phút</b></td><td>${fmt(r.mo_hinh)}</td><td>${fmt(r.giu_nguyen)}</td><td>${fmt(r.cung_gio)}</td></tr>`;
  }
  document.getElementById("db-sai-so").innerHTML = html + "</tbody>";
}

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
