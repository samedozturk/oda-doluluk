const state = {
  line: null,
  cameraId: '',
  cameraSelection: 0,
  cameraChosen: false,
  dashboardTestId: null,
  lastAiFrameAt: 0,
  lastAiFrameId: null,
  liveSocket: null,
  testSocket: null,
  drawPoints: [],
  testVideoId: null,
  testLine: null,
  testLineSaved: false,
  testDrawPoints: [],
  testRunning: false,
  currentView: 'dashboard',
  events: [],
};

const $ = (id) => document.getElementById(id);

const VIEW_TITLES = {
  dashboard: 'Genel Bakış',
  'camera-sources': 'Kameralar',
  'camera-wall': 'Çoklu Kamera',
  statistics: 'İstatistikler',
  settings: 'Çizgi Ayarı',
  'video-test': 'Video Testi',
};

const KIND_LABELS = {
  usb: 'USB kamera',
  network: 'Ağ yayını',
  video: 'Video dosyası',
  external: 'Harici kaynak',
};

const STATUS_LABELS = {
  connecting: 'Bağlanıyor',
  connected: 'Bağlı',
  reconnecting: 'Yeniden bağlanıyor',
  offline: 'Çevrimdışı',
};

const KIND_ICONS = {
  usb: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21V7"/><path d="m8 11 4-4 4 4"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M8 21h8"/></svg>',
  network: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="2"/><path d="M5 5a10 10 0 0 0 0 14"/><path d="M19 5a10 10 0 0 1 0 14"/><path d="M8.5 8.5a5 5 0 0 0 0 7"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/></svg>',
  video: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m10 9 5 3-5 3z" fill="currentColor" stroke="none"/></svg>',
  external: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><path d="m8 11 4 4 4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg>',
};

/* ---------- Messages, connection, modal helpers ---------- */

function setMsg(id, text, tone = '') {
  const el = $(id);
  if (!el) return;
  el.textContent = text;
  el.className = `form-message${tone ? ` is-${tone}` : ''}`;
}

function setConnection(text, status) {
  const el = $('connection');
  if (el) el.textContent = text;
  const dot = $('connection-dot');
  if (dot) dot.className = `status-dot${status ? ` ${status}` : ''}`;
  const badge = $('live-badge');
  if (badge) badge.classList.toggle('is-offline', status === 'off' || status === 'err');
}

function makeButton(label, className) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = className;
  button.textContent = label;
  return button;
}

let modalResolve = null;

function hideModal(result = false) {
  $('modal-backdrop').hidden = true;
  document.body.classList.remove('modal-open');
  if (modalResolve) {
    const resolve = modalResolve;
    modalResolve = null;
    resolve(result);
  }
}

function showModal({ title, body, actions = [] }) {
  $('modal-title').textContent = title;
  const bodyEl = $('modal-body');
  bodyEl.replaceChildren();
  if (typeof body === 'string') bodyEl.innerHTML = body;
  else if (body) bodyEl.append(body);
  const footer = $('modal-footer');
  footer.replaceChildren();
  footer.hidden = actions.length === 0;
  actions.forEach((action) => footer.append(action));
  $('modal-backdrop').hidden = false;
  document.body.classList.add('modal-open');
}

function confirmDialog({ title, message, confirmLabel = 'Onayla', cancelLabel = 'Vazgeç', danger = false }) {
  return new Promise((resolve) => {
    modalResolve = resolve;
    const body = document.createElement('p');
    body.className = 'modal-message';
    body.textContent = message;
    const cancel = makeButton(cancelLabel, 'btn ghost');
    cancel.addEventListener('click', () => hideModal(false));
    const confirm = makeButton(confirmLabel, danger ? 'btn danger-solid' : 'btn primary');
    confirm.addEventListener('click', () => hideModal(true));
    showModal({ title, body, actions: [cancel, confirm] });
  });
}

$('modal-close').addEventListener('click', () => hideModal(false));
$('modal-backdrop').addEventListener('click', (event) => {
  if (event.target === $('modal-backdrop')) hideModal(false);
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !$('modal-backdrop').hidden) hideModal(false);
});

function showEventDetail(event) {
  modalResolve = null;
  const wrap = document.createElement('div');
  wrap.className = 'modal-detail';

  const badge = document.createElement('span');
  badge.className = `badge direction-${event.direction}`;
  badge.textContent = event.direction === 'entry' ? 'Giriş' : 'Çıkış';

  const lead = document.createElement('p');
  lead.className = 'modal-lead';
  lead.textContent = event.direction === 'entry'
    ? 'Kişi çizgiyi oda tarafına doğru geçti; giriş olarak kaydedildi.'
    : 'Kişi çizgiyi odanın dışına doğru geçti; çıkış olarak kaydedildi.';

  const list = document.createElement('div');
  list.className = 'detail-list';
  const rows = [
    ['Zaman', new Date(event.occurred_at).toLocaleString('tr-TR')],
    ['Kamera', event.camera_id],
    ['Takip numarası', `#${event.track_id}`],
    ['Güncel doluluk', String(event.occupancy)],
  ];
  rows.forEach(([label, value]) => {
    const row = document.createElement('div');
    row.className = 'detail-row';
    const left = document.createElement('span');
    left.textContent = label;
    const right = document.createElement('strong');
    right.textContent = value;
    row.append(left, right);
    list.append(row);
  });

  const note = document.createElement('p');
  note.className = 'modal-note';
  note.textContent = 'Kayıt, hareket gerçekleştiği andaki doluluk değerini gösterir.';

  wrap.append(badge, lead, list, note);

  const close = makeButton('Kapat', 'btn primary');
  close.addEventListener('click', () => hideModal(false));
  showModal({ title: 'Hareket ayrıntısı', body: wrap, actions: [close] });
}

/* ---------- Sidebar / navigation ---------- */

const appShell = $('app-shell');
const COLLAPSE_KEY = 'oda-sidebar-collapsed';

if (localStorage.getItem(COLLAPSE_KEY) === '1') appShell.classList.add('sidebar-collapsed');

$('sidebar-toggle').addEventListener('click', () => {
  const collapsed = appShell.classList.toggle('sidebar-collapsed');
  localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0');
  setTimeout(() => {
    resizeCanvas();
    drawLine();
    resizeTestCanvas();
    drawTestLine();
  }, 260);
});

$('mobile-menu').addEventListener('click', () => appShell.classList.add('sidebar-open'));
$('sidebar-overlay').addEventListener('click', () => appShell.classList.remove('sidebar-open'));

function openView(viewId) {
  document.querySelectorAll('.nav-button').forEach((item) => {
    item.classList.toggle('active', item.dataset.view === viewId);
  });
  document.querySelectorAll('.view').forEach((view) => view.classList.remove('active-view'));
  $(viewId).classList.add('active-view');
  const previousView = state.currentView;
  state.currentView = viewId;
  if (viewId === 'camera-wall') {
    disconnectStream();
    syncCameraWall();
  } else if (previousView === 'camera-wall') {
    syncCameraWall();
    connectStream();
    refreshAiFrame();
  }
  $('current-view-title').textContent = VIEW_TITLES[viewId] || viewId;
  appShell.classList.remove('sidebar-open');
  if (viewId === 'camera-sources') refreshSources();
  if (viewId === 'statistics') refreshStats();
  if (viewId === 'settings') {
    requestAnimationFrame(() => { resizeCanvas(); drawLine(); });
  }
  if (viewId === 'video-test') {
    requestAnimationFrame(() => { resizeTestCanvas(); drawTestLine(); });
  }
}

document.querySelectorAll('.nav-button').forEach((button) => {
  button.addEventListener('click', () => openView(button.dataset.view));
});

/* ---------- Frames & events ---------- */

function showFrame(frame, target) {
  const old = target.src;
  if (frame) {
    target.src = typeof frame === 'string' ? frame : URL.createObjectURL(frame);
  } else {
    target.removeAttribute('src');
  }
  if (old.startsWith('blob:')) URL.revokeObjectURL(old);
}

function showDashboardFrame(frame, status) {
  const image = $('dashboard-ai-image');
  image.onload = () => {
    $('dashboard-no-ai').hidden = true;
    $('dashboard-ai-status').textContent = status;
  };
  showFrame(frame, image);
}

function clearDashboardFrame(status = 'Görüntü bekleniyor') {
  const image = $('dashboard-ai-image');
  image.onload = null;
  showFrame(null, image);
  $('dashboard-no-ai').hidden = false;
  $('dashboard-ai-status').textContent = status;
  state.lastAiFrameAt = 0;
  state.lastAiFrameId = null;
}

const drawImage = $('draw-image');
drawImage.onload = () => {
  $('draw-empty').hidden = true;
  resizeCanvas();
  drawLine();
};

async function refreshAiFrame() {
  if (state.currentView === 'camera-wall' || !state.cameraId) return;
  const { cameraId, cameraSelection } = state;
  try {
    const response = await fetch(`/api/frames/latest?camera_id=${encodeURIComponent(cameraId)}`);
    if (!response.ok) return;
    const result = await response.json();
    if (cameraSelection !== state.cameraSelection || result.camera_id !== cameraId) return;
    if (drawImage.src === '' && result.original) showFrame(result.original, drawImage);
    if (state.dashboardTestId || result.id === state.lastAiFrameId) return;
    if (!$('dashboard-ai-image').src && result.original) {
      showDashboardFrame(result.original, `${cameraId} · Kamera görüntüsü`);
    }
    state.lastAiFrameId = result.id;
    const preview = new Image();
    preview.src = result.annotated;
    await preview.decode();
    if (cameraSelection !== state.cameraSelection || state.dashboardTestId || result.id !== state.lastAiFrameId) return;
    state.lastAiFrameAt = Date.now();
    showDashboardFrame(result.annotated, `${cameraId} · ${result.count} kişi · ${result.processing_ms} ms`);
  } catch (_) {}
}

async function refreshEvents() {
  try {
    const response = await fetch('/api/events?limit=20');
    if (!response.ok) return;
    const events = await response.json();
    state.events = events;
    const table = $('event-log');
    table.replaceChildren();
    if (!events.length) {
      const row = document.createElement('tr');
      row.innerHTML = '<td colspan="4" class="empty-cell">Henüz hareket kaydı yok</td>';
      table.append(row);
      return;
    }
    events.forEach((event) => {
      const row = document.createElement('tr');
      row.className = 'clickable-row';
      const time = new Date(event.occurred_at).toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      const direction = event.direction === 'entry' ? 'Giriş' : 'Çıkış';

      const tdTime = document.createElement('td');
      tdTime.textContent = time;
      const tdDir = document.createElement('td');
      const badge = document.createElement('span');
      badge.className = `badge direction-${event.direction}`;
      badge.textContent = direction;
      tdDir.append(badge);
      const tdTrack = document.createElement('td');
      tdTrack.textContent = `${event.camera_id} · #${event.track_id}`;
      const tdOcc = document.createElement('td');
      tdOcc.textContent = event.occupancy;

      row.append(tdTime, tdDir, tdTrack, tdOcc);
      row.addEventListener('click', () => showEventDetail(event));
      table.append(row);
    });
  } catch (_) {}
}

/* ---------- Live stream ---------- */

function openCameraSocket(cameraId) {
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${protocol}://${location.host}/ws/stream?camera_id=${encodeURIComponent(cameraId)}`);
  socket.binaryType = 'blob';
  return socket;
}

function disconnectStream() {
  const socket = state.liveSocket;
  state.liveSocket = null;
  if (socket) socket.close();
}

function connectStream() {
  disconnectStream();
  if (state.currentView === 'camera-wall') return;
  const cameraId = state.cameraId;
  if (!cameraId) {
    setConnection('Kamera bekleniyor', 'off');
    return;
  }
  const socket = openCameraSocket(cameraId);
  state.liveSocket = socket;
  socket.onopen = () => {
    if (state.liveSocket !== socket) return;
    setConnection('Bağlı', 'ok');
  };
  socket.onclose = () => {
    if (state.liveSocket !== socket) return;
    setConnection('Bağlantı yok', 'off');
    setTimeout(() => { if (state.liveSocket === socket) connectStream(); }, 2000);
  };
  socket.onerror = () => socket.close();
  socket.onmessage = (event) => {
    if (state.liveSocket !== socket) return;
    showFrame(event.data, drawImage);
    if (!state.dashboardTestId && Date.now() - state.lastAiFrameAt > 3000) {
      showDashboardFrame(event.data, `${cameraId} · Canlı görüntü`);
    }
  };
}

async function refreshStatus() {
  try {
    const response = await fetch('/api/occupancy');
    if (!response.ok) throw new Error();
    const data = await response.json();
    $('occupancy').textContent = data.occupancy ?? '—';
    $('entries').textContent = data.total_entries ?? '—';
    $('exits').textContent = data.total_exits ?? '—';
    $('last-event').textContent = data.last_event ? (data.last_event.direction === 'entry' ? 'Giriş' : 'Çıkış') : '—';
    $('updated').textContent = `Güncellendi ${new Date().toLocaleTimeString('tr-TR')}`;
    const badge = $('nav-occupancy-badge');
    if (badge) badge.textContent = data.occupancy ?? 0;
  } catch (_) {
    setConnection('Sunucu yok', 'err');
  }
}

/* ---------- Statistics ---------- */

let statsPeriod = 'hourly';
let statsRequestId = 0;
let statsSelection = null;
let displayedStats = [];
const statsNumber = new Intl.NumberFormat('tr-TR', { maximumFractionDigits: 1 });
const statsCapacity = $('stats-capacity');
statsCapacity.value = localStorage.getItem('area-capacity') || '';
statsCapacity.addEventListener('input', () => {
  if (statsCapacity.validity.valid) localStorage.setItem('area-capacity', statsCapacity.value);
  showStatsDetail();
});

function statsInterval(bucket) {
  const [date, time] = bucket.split(' ');
  const day = `${date.slice(8)}.${date.slice(5, 7)}.${date.slice(0, 4)}`;
  if (!time) return day;
  const next = String((Number(time.slice(0, 2)) + 1) % 24).padStart(2, '0');
  return `${day} · ${time}–${next}:00`;
}

function showStatsDetail() {
  const item = displayedStats.find((row) => row.bucket === statsSelection);
  $('stats-detail').hidden = !item;
  if (!item) return;
  $('stats-interval').textContent = statsInterval(item.bucket);
  const crowd = item.samples
    ? `Ortalama ${statsNumber.format(item.average)} kişi · En yüksek ${statsNumber.format(item.maximum)} kişi`
    : 'Doluluk ölçümü yok';
  const capacity = statsCapacity.valueAsNumber;
  const rate = item.samples && statsCapacity.validity.valid && capacity > 0
    ? ` · Ortalama kapasite kullanımı %${statsNumber.format(item.average / capacity * 100)}`
    : '';
  $('stats-interval-values').textContent = `${crowd}${rate} · ${item.entries} giriş · ${item.exits} çıkış`;
}

function drawStats(data) {
  displayedStats = data;
  const chart = $('hourly-chart');
  chart.replaceChildren();
  const recorded = data.filter((item) => item.samples || item.entries || item.exits);
  const measured = recorded.filter((item) => item.samples);
  const samples = measured.reduce((total, item) => total + item.samples, 0);
  const weighted = measured.reduce((total, item) => total + item.average * item.samples, 0);
  const peak = measured.reduce((best, item) => !best || item.maximum > best.maximum ? item : best, null);
  const busiest = recorded.reduce((best, item) => !best || item.entries + item.exits > best.entries + best.exits ? item : best, null);
  $('stats-average').textContent = samples ? `${statsNumber.format(weighted / samples)} kişi` : '—';
  $('stats-peak').textContent = peak ? `${statsNumber.format(peak.maximum)} kişi` : '—';
  $('stats-peak-time').textContent = peak ? statsInterval(peak.bucket) : '';
  $('stats-entries').textContent = recorded.length ? statsNumber.format(recorded.reduce((sum, item) => sum + item.entries, 0)) : '—';
  $('stats-exits').textContent = recorded.length ? statsNumber.format(recorded.reduce((sum, item) => sum + item.exits, 0)) : '—';
  $('stats-busiest').textContent = busiest && busiest.entries + busiest.exits
    ? `En hareketli aralık · ${statsInterval(busiest.bucket)} · ${busiest.entries + busiest.exits} geçiş`
    : '';

  if (!recorded.length) {
    statsSelection = null;
    const empty = document.createElement('div');
    empty.className = 'chart-empty';
    empty.textContent = 'Bu dönem için henüz doluluk ölçümü veya geçiş kaydı yok.';
    chart.append(empty);
    showStatsDetail();
    return;
  }

  if (!recorded.some((item) => item.bucket === statsSelection)) statsSelection = recorded.at(-1).bucket;
  const highestAverage = Math.max(1, ...measured.map((item) => item.average));
  data.forEach((item) => {
    const col = document.createElement('button');
    col.type = 'button';
    col.className = 'bar-col';
    col.disabled = !item.samples && !item.entries && !item.exits;
    const interval = statsInterval(item.bucket);
    col.title = item.samples ? `${interval} · Ortalama ${statsNumber.format(item.average)} kişi` : `${interval} · Doluluk ölçümü yok`;
    col.setAttribute('aria-label', col.title);
    col.setAttribute('aria-pressed', String(item.bucket === statsSelection));
    const track = document.createElement('span');
    track.className = 'bar-track';
    const bar = document.createElement('span');
    bar.className = item.samples ? 'bar' : 'bar bar-unmeasured';
    bar.style.height = `${(item.average ?? 0) / highestAverage * 100}%`;
    track.append(bar);
    const label = document.createElement('small');
    label.textContent = statsPeriod === 'hourly' ? item.bucket.slice(-5) : item.bucket.slice(8);
    col.append(track, label);
    col.addEventListener('click', () => {
      chart.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
      col.setAttribute('aria-pressed', 'true');
      statsSelection = item.bucket;
      showStatsDetail();
    });
    chart.append(col);
  });
  showStatsDetail();
}

async function refreshStats() {
  if (state.currentView !== 'statistics') return;
  const requestId = ++statsRequestId;
  try {
    const response = await fetch(`/api/stats?period=${statsPeriod}`);
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (!result.available) throw new Error(result.message);
    if (requestId !== statsRequestId) return;
    drawStats(result.data);
    const storage = result.storage === 'postgresql' ? 'PostgreSQL' : 'Yerel SQLite';
    setMsg('stats-message', result.write_error ? `${storage} · Son ölçümler kaydedilemedi.` : storage);
  } catch (error) {
    if (requestId !== statsRequestId) return;
    drawStats([]);
    $('hourly-chart').firstElementChild.textContent = 'İstatistikler alınamadı.';
    setMsg('stats-message', error.message || '', 'error');
  }
}

document.querySelectorAll('.period').forEach((button) => button.addEventListener('click', () => {
  document.querySelectorAll('.period').forEach((item) => {
    item.classList.toggle('active', item === button);
    item.setAttribute('aria-selected', String(item === button));
  });
  statsPeriod = button.dataset.period;
  statsSelection = null;
  $('chart-title').textContent = statsPeriod === 'hourly' ? 'Son 24 saat' : 'Son 30 gün';
  refreshStats();
}));

/* ---------- Line drawing (camera settings) ---------- */

function imageBox() {
  const image = $('draw-image');
  const canvas = $('line-canvas');
  if (!image.naturalWidth || !image.naturalHeight || !canvas.width || !canvas.height) return null;
  const scale = Math.min(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight);
  const width = image.naturalWidth * scale;
  const height = image.naturalHeight * scale;
  return { x: (canvas.width - width) / 2, y: (canvas.height - height) / 2, width, height };
}

function resizeCanvas() {
  const image = $('draw-image');
  const canvas = $('line-canvas');
  if (!image.clientWidth || !image.clientHeight) return;
  canvas.width = image.clientWidth;
  canvas.height = image.clientHeight;
}

function drawLine() {
  const canvas = $('line-canvas');
  if (!canvas.width || !canvas.height) return;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!state.line) return;
  const box = imageBox();
  if (!box) return;
  paintCanvasLine(ctx, box, state.line, Number($('inside-side').value));
}

function paintCanvasLine(ctx, box, line, selectedSide) {
  const x1 = box.x + line.x1 * box.width;
  const y1 = box.y + line.y1 * box.height;
  const x2 = box.x + line.x2 * box.width;
  const y2 = box.y + line.y2 * box.height;
  const dx = x2 - x1;
  const dy = y2 - y1;
  const length = Math.hypot(dx, dy) || 1;
  const nx = -dy / length;
  const ny = dx / length;
  const centerX = (x1 + x2) / 2;
  const centerY = (y1 + y2) / 2;

  ctx.save();
  ctx.lineCap = 'round';
  ctx.strokeStyle = 'rgba(0, 0, 0, .45)';
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();

  const accent = '#5eead4';
  const muted = 'rgba(255, 255, 255, .5)';

  const arrow = (sign, color, label) => {
    const startX = centerX + sign * nx * 10;
    const startY = centerY + sign * ny * 10;
    const endX = centerX + sign * nx * 74;
    const endY = centerY + sign * ny * 74;
    const angle = Math.atan2(endY - startY, endX - startX);
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(startX, startY);
    ctx.lineTo(endX, endY);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(endX, endY);
    ctx.lineTo(endX - 13 * Math.cos(angle - Math.PI / 6), endY - 13 * Math.sin(angle - Math.PI / 6));
    ctx.lineTo(endX - 13 * Math.cos(angle + Math.PI / 6), endY - 13 * Math.sin(angle + Math.PI / 6));
    ctx.closePath();
    ctx.fill();
    ctx.font = '700 17px "Segoe UI", sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, centerX + sign * nx * 94, centerY + sign * ny * 94);
  };

  arrow(1, selectedSide === 1 ? accent : muted, '+');
  arrow(-1, selectedSide === -1 ? accent : muted, '−');

  [[x1, y1], [x2, y2]].forEach(([cx, cy]) => {
    ctx.beginPath();
    ctx.arc(cx, cy, 7, 0, Math.PI * 2);
    ctx.fillStyle = '#ffffff';
    ctx.fill();
    ctx.beginPath();
    ctx.arc(cx, cy, 3.5, 0, Math.PI * 2);
    ctx.fillStyle = '#0f766e';
    ctx.fill();
  });

  ctx.restore();
}

$('line-canvas').addEventListener('click', (event) => {
  const rect = event.currentTarget.getBoundingClientRect();
  const box = imageBox();
  if (!box) return;
  const localX = event.clientX - rect.left;
  const localY = event.clientY - rect.top;
  if (localX < box.x || localX > box.x + box.width || localY < box.y || localY > box.y + box.height) return;
  const point = { x: (localX - box.x) / box.width, y: (localY - box.y) / box.height };
  state.drawPoints.push(point);
  if (state.drawPoints.length === 2) {
    state.line = { x1: state.drawPoints[0].x, y1: state.drawPoints[0].y, x2: point.x, y2: point.y };
    state.drawPoints = [];
    drawLine();
    setMsg('settings-message', 'Çizgi hazır. Kaydetmek için butona basın.', 'info');
  } else {
    setMsg('settings-message', 'İlk nokta seçildi. İkinci noktaya tıklayın.', 'info');
  }
});

$('inside-side').addEventListener('change', drawLine);

async function loadLine() {
  if (!state.cameraId) return;
  try {
    const { cameraId, cameraSelection } = state;
    const response = await fetch(`/api/cameras/${encodeURIComponent(cameraId)}/line`);
    if (!response.ok) return;
    const line = await response.json();
    if (cameraSelection !== state.cameraSelection || state.line || state.drawPoints.length) return;
    state.line = line;
    $('inside-side').value = line.inside_side;
    resizeCanvas();
    drawLine();
  } catch (_) {}
}

$('save-line').addEventListener('click', async () => {
  if (!state.line) {
    setMsg('settings-message', 'Önce görüntü üzerinde iki nokta seçin.', 'error');
    return;
  }
  const { cameraId, cameraSelection, line } = state;
  const payload = { ...line, inside_side: Number($('inside-side').value) };
  try {
    const response = await fetch(`/api/cameras/${encodeURIComponent(cameraId)}/line`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(await response.text());
    const saved = await response.json().catch(() => payload);
    if (cameraSelection !== state.cameraSelection || line !== state.line) return;
    state.line = saved;
    drawLine();
    setMsg('settings-message', 'Çizgi kaydedildi.', 'success');
  } catch (error) {
    if (cameraSelection === state.cameraSelection) {
      setMsg('settings-message', error.message || 'Çizgi kaydedilemedi.', 'error');
    }
  }
});

/* ---------- Reset actions ---------- */

$('reset-count').addEventListener('click', async () => {
  const ok = await confirmDialog({
    title: 'Doluluk sıfırlansın mı?',
    message: 'Anlık doluluk ve giriş/çıkış sayaçları sıfırlanacak. Kamera bağlantıları etkilenmez.',
    confirmLabel: 'Sıfırla',
    danger: true,
  });
  if (!ok) return;
  try {
    const response = await fetch('/api/occupancy/reset', { method: 'POST' });
    if (!response.ok) throw new Error();
    setMsg('dashboard-message', 'Doluluk sıfırlandı.', 'success');
    refreshStatus();
  } catch (_) {
    setMsg('dashboard-message', 'İşlem başarısız.', 'error');
  }
});

$('reset-logs').addEventListener('click', async () => {
  const ok = await confirmDialog({
    title: 'Loglar temizlensin mi?',
    message: 'Giriş/çıkış logları ve istatistik geçmişi temizlenecek. Bu işlem geri alınamaz.',
    confirmLabel: 'Temizle',
    danger: true,
  });
  if (!ok) return;
  try {
    const response = await fetch('/api/logs/reset', { method: 'POST' });
    if (!response.ok) throw new Error();
    setMsg('dashboard-message', 'Loglar temizlendi.', 'success');
    refreshStatus();
    refreshEvents();
    refreshStats();
  } catch (_) {
    setMsg('dashboard-message', 'Loglar temizlenemedi.', 'error');
  }
});

/* ---------- Cameras & sources ---------- */

let cameraOptions = null;
let cameraOptionsKey = '';
let cameraRefreshId = 0;

function updateCameraSelector() {
  const { cameraId, dashboardTestId } = state;
  const options = (cameraOptions ?? []).map((camera) => [
    camera.camera_id,
    `${camera.camera_id}${camera.online ? '' : ' · çevrimdışı'}`,
  ]);
  if (cameraId && !options.some(([id]) => id === cameraId)) options.push([cameraId, cameraId]);
  if (!options.length && !dashboardTestId) options.push(['', cameraOptions ? 'Kamera yok' : 'Yükleniyor…']);
  const key = JSON.stringify([options, dashboardTestId]);
  if (key !== cameraOptionsKey) {
    $('camera-select').replaceChildren(...options.map(([id, label]) => new Option(label, id)));
    if (dashboardTestId) $('camera-select').add(new Option('Video testi', ''));
    cameraOptionsKey = key;
  }
  $('camera-select').value = dashboardTestId ? '' : cameraId;
  $('camera-select').disabled = !cameraId && !dashboardTestId;
}

async function refreshCameras() {
  const refreshId = ++cameraRefreshId;
  try {
    const response = await fetch('/api/cameras');
    if (!response.ok) return;
    const cameras = await response.json();
    if (refreshId !== cameraRefreshId) return;
    cameraOptions = cameras;
    const current = cameras.find((camera) => camera.camera_id === state.cameraId);
    if (!current) state.cameraChosen = false;
    if (!state.cameraChosen && !current?.online) {
      const next = cameras.find((camera) => camera.online) ?? current ?? cameras[0];
      const cameraId = next?.camera_id ?? '';
      if (cameraId !== state.cameraId) selectCamera(cameraId, { showOnDashboard: false });
    }
    updateCameraSelector();
    syncCameraWall();
    $('nav-camera-badge').textContent = cameraOptions.length;
  } catch (_) {}
}

const cameraTiles = new Map();
const cameraWallGrid = $('camera-wall-grid');

function syncCameraWall() {
  const visible = state.currentView === 'camera-wall';
  const liveCameras = visible && cameraOptions ? cameraOptions.filter((camera) => camera.online) : [];
  const online = new Set(liveCameras.map((camera) => camera.camera_id));
  for (const [cameraId, tile] of cameraTiles) {
    if (online.has(cameraId)) continue;
    cameraTiles.delete(cameraId);
    tile.socket?.close();
    showFrame(null, tile.image);
    tile.card.remove();
  }
  if (!visible) return;

  const columns = Math.ceil(Math.sqrt(online.size)) || 1;
  cameraWallGrid.style.setProperty('--camera-columns', columns);
  cameraWallGrid.style.setProperty('--camera-rows', Math.ceil(online.size / columns));
  const empty = $('camera-wall-empty');
  empty.hidden = online.size > 0;
  if (cameraOptions) empty.textContent = 'Yayında kamera yok.';

  for (const cameraId of online) {
    let tile = cameraTiles.get(cameraId);
    if (!tile) {
      const card = $('camera-wall-tile').content.firstElementChild.cloneNode(true);
      const name = card.querySelector('h2');
      const image = card.querySelector('img');
      const placeholder = card.querySelector('.empty-overlay');
      const trigger = card.querySelector('.camera-tile-trigger');
      trigger.setAttribute('aria-label', `${cameraId} kamera seçenekleri`);
      trigger.addEventListener('click', () => {
        const openCamera = makeButton('Kamerayı aç', 'btn primary');
        const openSettings = makeButton('Çizgi ayarına git', 'btn ghost');
        for (const [button, view] of [[openCamera, 'dashboard'], [openSettings, 'settings']]) {
          button.addEventListener('click', () => {
            hideModal();
            state.cameraChosen = true;
            selectCamera(cameraId);
            openView(view);
          });
        }
        showModal({ title: cameraId, actions: [openCamera, openSettings] });
        openCamera.focus();
      });
      name.textContent = cameraId;
      name.title = cameraId;
      image.onload = () => { placeholder.hidden = true; };
      tile = { card, image, placeholder, socket: null };
      cameraTiles.set(cameraId, tile);
      cameraWallGrid.append(card);
    }
    if (tile.socket) continue;
    const socket = openCameraSocket(cameraId);
    tile.socket = socket;
    socket.onmessage = (event) => {
      if (cameraTiles.get(cameraId) === tile) showFrame(event.data, tile.image);
    };
    socket.onclose = () => {
      if (cameraTiles.get(cameraId) !== tile) return;
      tile.socket = null;
      showFrame(null, tile.image);
      tile.placeholder.hidden = false;
      tile.placeholder.textContent = 'Yeniden bağlanıyor…';
    };
  }
}

let sourceListKey = '';

async function refreshSources() {
  try {
    const [sourceResponse, cameraResponse] = await Promise.all([fetch('/api/sources'), fetch('/api/cameras')]);
    if (!sourceResponse.ok || !cameraResponse.ok) throw new Error();
    const sources = await sourceResponse.json();
    const cameras = await cameraResponse.json();
    const rows = [
      ...sources.map((source) => ({ ...source, managed: true })),
      ...cameras
        .filter((camera) => !sources.some((source) => source.camera_id === camera.camera_id))
        .map((camera) => ({ camera_id: camera.camera_id, kind: 'external', status: camera.online ? 'connected' : 'offline', managed: false })),
    ];
    const key = JSON.stringify(rows);
    if (key === sourceListKey) return;
    sourceListKey = key;

    const list = $('source-list');
    list.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = 'Henüz kamera yok. Sağdaki formdan bir kaynak ekleyin.';
      list.append(empty);
      return;
    }

    rows.forEach((source) => {
      const row = document.createElement('div');
      row.className = 'source-row';

      const icon = document.createElement('div');
      icon.className = 'source-icon';
      icon.innerHTML = KIND_ICONS[source.kind] || KIND_ICONS.external;

      const info = document.createElement('div');
      info.className = 'source-info';
      const name = document.createElement('div');
      name.className = 'source-name';
      name.textContent = source.camera_id;
      const meta = document.createElement('div');
      meta.className = 'source-meta';
      const kind = document.createElement('span');
      kind.textContent = KIND_LABELS[source.kind] || source.kind;
      const statusBadge = document.createElement('span');
      statusBadge.className = `status-pill status-${source.status}`;
      statusBadge.textContent = STATUS_LABELS[source.status] || source.status;
      meta.append(kind, statusBadge);
      info.append(name, meta);

      row.append(icon, info);

      if (source.managed || source.status === 'offline') {
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'btn ghost sm danger';
        remove.textContent = 'Kaldır';
        remove.setAttribute('aria-label', `${source.camera_id} kamerasını kaldır`);
        remove.addEventListener('click', async () => {
          const ok = await confirmDialog({
            title: 'Bağlantı kaldırılsın mı?',
            message: source.kind === 'video'
              ? `${source.camera_id} kamera bağlantısı ve yüklenen video dosyası silinecek.`
              : `${source.camera_id} kamera listesinden kaldırılacak.`,
            confirmLabel: 'Kaldır',
            danger: true,
          });
          if (!ok) return;
          remove.disabled = true;
          try {
            const response = await fetch(`/api/sources/${encodeURIComponent(source.camera_id)}`, { method: 'DELETE' });
            if (!response.ok) throw new Error(await response.text());
            setMsg('source-message', 'Bağlantı kaldırıldı.', 'success');
            if (state.cameraId === source.camera_id) {
              state.cameraChosen = false;
              selectCamera('', { showOnDashboard: false });
            }
            sourceListKey = '';
            refreshSources();
            refreshCameras();
          } catch (error) {
            remove.disabled = false;
            setMsg('source-message', error.message || 'Bağlantı kaldırılamadı.', 'error');
          }
        });
        row.append(remove);
      } else {
        const tag = document.createElement('span');
        tag.className = 'badge neutral';
        tag.textContent = 'Harici';
        row.append(tag);
      }
      list.append(row);
    });
  } catch (_) {
    sourceListKey = '';
    const list = $('source-list');
    list.replaceChildren();
    const empty = document.createElement('div');
    empty.className = 'empty-state is-error';
    empty.textContent = 'Kamera bağlantıları alınamadı.';
    list.append(empty);
  }
}

$('source-kind').addEventListener('change', () => {
  const kind = $('source-kind').value;
  const input = $('source-value');
  input.value = '';
  input.removeAttribute('placeholder');
  if (kind === 'usb') {
    input.type = 'number';
    input.min = '0';
    input.max = '32';
    input.value = '0';
    input.removeAttribute('accept');
  } else if (kind === 'video') {
    input.type = 'file';
    input.accept = '.mp4,.mov,.avi,.mkv';
    input.removeAttribute('min');
    input.removeAttribute('max');
  } else {
    input.type = 'text';
    input.placeholder = 'rtsp://... veya http://...';
    input.removeAttribute('accept');
    input.removeAttribute('min');
    input.removeAttribute('max');
  }
  $('source-label').textContent = kind === 'usb' ? 'USB kamera numarası' : kind === 'video' ? 'Video dosyası' : 'Yayın adresi';
  $('source-hint').textContent = kind === 'usb'
    ? 'Kamera numarası sunucunun çalıştığı bilgisayara aittir.'
    : kind === 'video'
      ? 'En fazla 500 MB. Video döngü halinde oynar ve sayım devam eder.'
      : 'Telefon veya IP kameranın sunucudan erişilebilen RTSP ya da HTTP yayın adresi.';
});

$('source-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const kind = $('source-kind').value;
  try {
    const cameraId = $('source-id').value.trim();
    const input = $('source-value');
    let response;
    if (kind === 'video') {
      if (!input.files || !input.files[0]) {
        setMsg('source-message', 'Önce bir video dosyası seçin.', 'error');
        return;
      }
      const form = new FormData();
      form.append('camera_id', cameraId);
      form.append('video', input.files[0]);
      setMsg('source-message', 'Video yükleniyor…', 'info');
      response = await fetch('/api/sources/video', { method: 'POST', body: form });
    } else {
      const source = kind === 'usb' ? Number(input.value) : input.value.trim();
      response = await fetch('/api/sources', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ camera_id: cameraId, kind, source }),
      });
    }
    if (!response.ok) throw new Error(await response.text());
    $('source-id').value = '';
    input.value = kind === 'usb' ? '0' : '';
    setMsg('source-message', 'Kamera kaydedildi, bağlantı deneniyor.', 'success');
    state.cameraChosen = true;
    selectCamera(cameraId);
    sourceListKey = '';
    refreshSources();
    refreshCameras();
  } catch (error) {
    setMsg('source-message', error.message || 'Kamera eklenemedi.', 'error');
  }
});

/* ---------- Camera selector ---------- */

function selectCamera(cameraId, { showOnDashboard = true } = {}) {
  const changed = cameraId !== state.cameraId;
  if (showOnDashboard) state.dashboardTestId = null;
  if (!state.dashboardTestId) clearDashboardFrame();
  if (changed) {
    state.cameraId = cameraId;
    state.cameraSelection += 1;
    state.line = null;
    state.drawPoints = [];
    $('inside-side').value = '1';
    showFrame(null, drawImage);
    $('draw-empty').hidden = false;
    drawLine();
    setMsg('settings-message', '');
    connectStream();
    loadLine();
  }
  updateCameraSelector();
  refreshAiFrame();
}

$('camera-select').addEventListener('change', (event) => {
  if (!event.target.value) return;
  state.cameraChosen = true;
  selectCamera(event.target.value);
});

/* ---------- Video test ---------- */

let videoTestTimer = null;

function testImageBox() {
  const image = $('test-live-image');
  const canvas = $('test-line-canvas');
  if (!image.naturalWidth || !image.naturalHeight || !canvas.width || !canvas.height) return null;
  const scale = Math.min(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight);
  const width = image.naturalWidth * scale;
  const height = image.naturalHeight * scale;
  return { x: (canvas.width - width) / 2, y: (canvas.height - height) / 2, width, height };
}

function resizeTestCanvas() {
  const image = $('test-live-image');
  const canvas = $('test-line-canvas');
  if (!image.clientWidth || !image.clientHeight) return;
  canvas.width = image.clientWidth;
  canvas.height = image.clientHeight;
}

function drawTestLine() {
  const canvas = $('test-line-canvas');
  if (!canvas.width || !canvas.height) return;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!state.testLine) return;
  const box = testImageBox();
  if (!box) return;
  paintCanvasLine(ctx, box, state.testLine, Number($('test-inside-side').value));
}

$('test-line-canvas').addEventListener('click', (event) => {
  const rect = event.currentTarget.getBoundingClientRect();
  const box = testImageBox();
  if (!box) return;
  const localX = event.clientX - rect.left;
  const localY = event.clientY - rect.top;
  if (localX < box.x || localX > box.x + box.width || localY < box.y || localY > box.y + box.height) return;
  state.testDrawPoints.push({ x: (localX - box.x) / box.width, y: (localY - box.y) / box.height });
  if (state.testDrawPoints.length === 2) {
    state.testLine = {
      x1: state.testDrawPoints[0].x,
      y1: state.testDrawPoints[0].y,
      x2: state.testDrawPoints[1].x,
      y2: state.testDrawPoints[1].y,
    };
    state.testDrawPoints = [];
    state.testLineSaved = false;
    $('save-test-line').disabled = false;
    $('start-video-test').disabled = true;
    setMsg('video-test-message', 'Çizgi hazır. Çizgiyi kaydedin.', 'info');
    drawTestLine();
  }
});

$('clear-test-line').addEventListener('click', () => {
  state.testLine = null;
  state.testLineSaved = false;
  state.testDrawPoints = [];
  $('save-test-line').disabled = true;
  $('start-video-test').disabled = true;
  setMsg('video-test-message', 'Çizgi sıfırlandı.', 'info');
  drawTestLine();
});

$('test-inside-side').addEventListener('change', drawTestLine);

function showTestFrame(runId, frame, status) {
  const image = $('test-live-image');
  image.onload = () => {
    image.hidden = false;
    resizeTestCanvas();
    drawTestLine();
    $('test-draw-empty').hidden = true;
  };
  showFrame(frame, image);
  if (state.dashboardTestId === runId) showDashboardFrame(frame, status);
}

function connectTestStream(runId) {
  if (state.testSocket) {
    const old = state.testSocket;
    state.testSocket = null;
    old.onclose = null;
    old.close();
  }
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${protocol}://${location.host}/ws/video-tests/${runId}/stream`);
  state.testSocket = socket;
  socket.binaryType = 'blob';
  socket.onmessage = (event) => {
    if (state.testSocket !== socket) return;
    showTestFrame(runId, event.data, 'Video testi · İşleniyor');
  };
}

$('save-test-line').addEventListener('click', async () => {
  if (!state.testLine) {
    setMsg('video-test-message', 'Önce görüntü üzerinde iki nokta seçin.', 'error');
    return;
  }
  const payload = { ...state.testLine, inside_side: Number($('test-inside-side').value) };
  if (state.testRunning) {
    try {
      const response = await fetch(`/api/video-tests/${state.testVideoId}/line`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error(await response.text());
    } catch (error) {
      setMsg('video-test-message', error.message || 'Çalışan testin çizgisi güncellenemedi.', 'error');
      return;
    }
  }
  state.testLineSaved = true;
  $('start-video-test').disabled = state.testRunning;
  setMsg('video-test-message', state.testRunning ? 'Çizgi güncellendi.' : 'Çizgi kaydedildi.', 'success');
});

async function pollVideoTest(runId) {
  const response = await fetch(`/api/video-tests/${runId}`);
  if (!response.ok) throw new Error('Test durumu alınamadı.');
  const run = await response.json();
  if (state.testVideoId !== runId) return;
  const progress = run.progress == null ? `${run.processed_frames} kare` : `${run.progress}% (${run.processed_frames}/${run.total_frames})`;
  $('video-test-progress').textContent = progress;
  $('test-live-status').textContent = run.status === 'completed' ? 'Tamamlandı' : run.status === 'failed' ? 'Hata' : 'İşleniyor';
  if (run.result) {
    $('test-entries').textContent = run.result.total_entries;
    $('test-exits').textContent = run.result.total_exits;
    $('test-occupancy').textContent = run.result.occupancy;
    $('test-details').textContent = `${run.result.events} olay · ${run.result.processing_ms} ms işlem süresi · ${run.fps} FPS`;
  }

  const testTable = $('test-event-log');
  testTable.replaceChildren();
  if (!run.events.length) {
    const row = document.createElement('tr');
    row.innerHTML = '<td colspan="4" class="empty-cell">Henüz hareket yok</td>';
    testTable.append(row);
  }
  run.events.slice().reverse().forEach((event) => {
    const row = document.createElement('tr');
    const tdFrame = document.createElement('td');
    tdFrame.textContent = event.frame;
    const tdDir = document.createElement('td');
    const badge = document.createElement('span');
    badge.className = `badge direction-${event.direction}`;
    badge.textContent = event.direction === 'entry' ? 'Giriş' : 'Çıkış';
    tdDir.append(badge);
    const tdTrack = document.createElement('td');
    tdTrack.textContent = `#${event.track_id}`;
    const tdOcc = document.createElement('td');
    tdOcc.textContent = event.occupancy;
    row.append(tdFrame, tdDir, tdTrack, tdOcc);
    testTable.append(row);
  });

  state.testRunning = run.status === 'queued' || run.status === 'running';
  if (run.latest && (!state.testRunning || state.testSocket?.readyState !== WebSocket.OPEN)) {
    const status = state.testRunning ? 'İşleniyor' : run.status === 'completed' ? 'Tamamlandı' : 'Hata';
    const frame = `${run.latest}?frame=${run.processed_frames}`;
    if (!$('test-live-image').src.endsWith(frame)) showTestFrame(runId, frame, `Video testi · ${status}`);
    if (!state.testRunning && state.dashboardTestId === runId) {
      $('dashboard-ai-status').textContent = `Video testi · ${status}`;
    }
  }
  if (state.testRunning) {
    const refreshMs = Math.max(100, Math.round(1000 / (Number(run.fps) || 5)));
    videoTestTimer = setTimeout(() => {
      pollVideoTest(runId).catch((error) => setMsg('video-test-message', error.message, 'error'));
    }, refreshMs);
    return;
  }
  if (run.status === 'failed') {
    if (state.testSocket) {
      const socket = state.testSocket;
      state.testSocket = null;
      socket.onclose = null;
      socket.close();
    }
    setMsg('video-test-message', `Test başarısız: ${run.error}`, 'error');
    return;
  }
  if (state.testSocket) {
    const socket = state.testSocket;
    state.testSocket = null;
    socket.onclose = null;
    socket.close();
  }
  setMsg('video-test-message', 'Test tamamlandı.', 'success');
  $('test-output-download').href = run.video;
  $('test-output-download').hidden = false;
}

$('test-video').addEventListener('change', () => {
  const file = $('test-video').files[0];
  $('test-file-name').textContent = file ? file.name : 'MP4, MOV, AVI veya MKV · en fazla 500 MB';
});

$('upload-video-test').addEventListener('click', async () => {
  const file = $('test-video').files[0];
  if (!file) {
    setMsg('video-test-message', 'Önce bir video seçin.', 'error');
    return;
  }
  if (videoTestTimer) clearTimeout(videoTestTimer);
  setMsg('video-test-message', 'Video yükleniyor...', 'info');
  const form = new FormData();
  form.append('video', file);
  form.append('initial_occupancy', $('test-initial-occupancy').value || '0');
  try {
    const response = await fetch('/api/video-tests', { method: 'POST', body: form });
    const contentType = response.headers.get('content-type') || '';
    const payload = contentType.includes('application/json') ? await response.json() : await response.text();
    if (!response.ok) throw new Error((payload && payload.message) || payload || 'Video testi başlatılamadı.');

    if (state.dashboardTestId) selectCamera(state.cameraId);
    state.testVideoId = payload.id;
    state.testLine = null;
    state.testLineSaved = false;
    state.testRunning = false;
    state.testDrawPoints = [];
    if (state.testSocket) {
      const oldSocket = state.testSocket;
      state.testSocket = null;
      oldSocket.onclose = null;
      oldSocket.close();
    }

    $('start-video-test').disabled = true;
    $('save-test-line').disabled = true;
    $('test-output-download').hidden = true;
    $('test-entries').textContent = '—';
    $('test-exits').textContent = '—';
    $('test-occupancy').textContent = '—';
    $('test-details').textContent = '';
    $('video-test-progress').textContent = 'Bekliyor';
    $('test-live-status').textContent = 'Önizleme';
    const testTable = $('test-event-log');
    testTable.replaceChildren();
    const emptyRow = document.createElement('tr');
    emptyRow.innerHTML = '<td colspan="4" class="empty-cell">Henüz hareket yok</td>';
    testTable.append(emptyRow);

    const image = $('test-live-image');
    image.hidden = true;
    $('test-line-canvas').getContext('2d').clearRect(0, 0, $('test-line-canvas').width, $('test-line-canvas').height);
    $('test-draw-empty').hidden = false;
    showTestFrame(payload.id, payload.preview, 'Video testi · Önizleme');
    setMsg('video-test-message', 'İlk kare hazır. Görüntü üzerinde çizgiyi belirleyin.', 'success');
  } catch (error) {
    setMsg('video-test-message', error.message || 'Video yüklenemedi.', 'error');
  }
});

$('start-video-test').addEventListener('click', async () => {
  if (!state.testVideoId || !state.testLineSaved) {
    setMsg('video-test-message', 'Önce çizgiyi çizip kaydedin.', 'error');
    return;
  }
  setMsg('video-test-message', 'Test başlatılıyor...', 'info');
  try {
    const response = await fetch(`/api/video-tests/${state.testVideoId}/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...state.testLine,
        inside_side: Number($('test-inside-side').value),
        initial_occupancy: Number($('test-initial-occupancy').value) || 0,
        fps: Number($('test-fps').value) || 5,
      }),
    });
    const contentType = response.headers.get('content-type') || '';
    const payload = contentType.includes('application/json') ? await response.json() : await response.text();
    if (!response.ok) throw new Error((payload && payload.message) || payload || 'Video testi başlatılamadı.');
    state.testRunning = true;
    state.dashboardTestId = payload.id;
    clearDashboardFrame('Video testi · İşleniyor');
    updateCameraSelector();
    const preview = $('test-live-image').src;
    if (preview) showDashboardFrame(preview, 'Video testi · İşleniyor');
    $('start-video-test').disabled = true;
    setMsg('video-test-message', `Test çalışıyor (${Number($('test-fps').value) || 5} FPS)...`, 'info');
    connectTestStream(payload.id);
    pollVideoTest(payload.id).catch((error) => setMsg('video-test-message', error.message, 'error'));
  } catch (error) {
    setMsg('video-test-message', error.message || 'Test başlatılamadı.', 'error');
  }
});

/* ---------- Layout redraw & polling ---------- */

window.addEventListener('resize', () => {
  resizeCanvas();
  drawLine();
  resizeTestCanvas();
  drawTestLine();
});

if (window.ResizeObserver) {
  const observer = new ResizeObserver(() => {
    resizeCanvas();
    drawLine();
    resizeTestCanvas();
    drawTestLine();
  });
  const drawArea = document.querySelector('.draw-area');
  const testArea = document.querySelector('.test-display-panel');
  if (drawArea) observer.observe(drawArea);
  if (testArea) observer.observe(testArea);
}

connectStream();
refreshStatus();
refreshEvents();
refreshStats();
refreshCameras();

setInterval(refreshStatus, 1000);
setInterval(refreshEvents, 2000);
setInterval(refreshAiFrame, 1000);
setInterval(refreshStats, 30000);
setInterval(refreshCameras, 3000);
setInterval(() => {
  if (state.currentView === 'camera-sources') refreshSources();
}, 3000);
