const state = { line: null, cameraId: 'cam-01', liveImage: null, liveSocket: null, testSocket: null, drawPoints: [], testVideoId: null, testLine: null, testDrawPoints: [], testRunning: false };
const $ = (id) => document.getElementById(id);

document.querySelectorAll('.nav-button').forEach((button) => button.addEventListener('click', () => {
  document.querySelectorAll('.nav-button').forEach((item) => item.classList.remove('active'));
  document.querySelectorAll('.view').forEach((view) => view.classList.remove('active-view'));
  button.classList.add('active');
  $(button.dataset.view).classList.add('active-view');
  if (button.dataset.view === 'camera-sources') refreshSources();
}));

function showFrame(image, target) {
  const url = URL.createObjectURL(image);
  const old = target.src;
  target.src = url;
  if (old && old.startsWith('blob:')) URL.revokeObjectURL(old);
}

async function refreshAiFrame() {
  try {
    const response = await fetch(`/api/frames/latest?camera_id=${encodeURIComponent(state.cameraId)}`);
    if (!response.ok) return;
    const result = await response.json();
    if (result.camera_id !== state.cameraId) return;
    const annotatedUrl = `${result.annotated}?v=${result.id}`;
    const noAi = $('no-ai');
    const annotatedImage = $('annotated-image');
    if (noAi) noAi.style.display = 'none';
    if (annotatedImage) annotatedImage.src = annotatedUrl;
    $('dashboard-no-ai').style.display = 'none';
    $('dashboard-ai-image').src = `${result.annotated}?v=${result.id}`;
    $('dashboard-ai-status').textContent = `${result.count} kişi · ${result.processing_ms} ms`;
    const drawImage = $('draw-image');
    if (drawImage && !drawImage.naturalWidth) {
      drawImage.onload = () => { resizeCanvas(); drawLine(); };
      drawImage.src = annotatedUrl;
    }
  } catch (_) {}
}

async function refreshEvents() {
  try {
    const response = await fetch('/api/events?limit=20');
    const events = await response.json();
    const table = $('event-log'); table.replaceChildren();
    if (!events.length) { const row = document.createElement('tr'); row.innerHTML = '<td colspan="4" class="empty-cell">Henüz hareket kaydı yok</td>'; table.append(row); return; }
    events.forEach((event) => { const row = document.createElement('tr'); const time = new Date(event.occurred_at).toLocaleTimeString('tr-TR', {hour:'2-digit', minute:'2-digit', second:'2-digit'}); const direction = event.direction === 'entry' ? 'Giriş' : 'Çıkış'; row.innerHTML = `<td>${time}</td><td class="direction-${event.direction}">${direction}</td><td>${event.camera_id} · #${event.track_id}</td><td>${event.occupancy}</td>`; table.append(row); });
  } catch (_) {}
}

function connectStream() {
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const socket = new WebSocket(`${protocol}://${location.host}/ws/stream?camera_id=${encodeURIComponent(state.cameraId)}`);
  state.liveSocket = socket;
  socket.binaryType = 'blob';
  socket.onopen = () => { if (state.liveSocket !== socket) return; $('connection').textContent = 'Bağlı'; $('connection').style.color = '#222'; };
  socket.onclose = () => { if (state.liveSocket !== socket) return; $('connection').textContent = 'Bağlantı yok'; $('connection').style.color = '#999'; setTimeout(() => { if (state.liveSocket === socket) connectStream(); }, 2000); };
  socket.onerror = () => socket.close();
  socket.onmessage = (event) => {
  if (state.liveSocket !== socket) return;
  state.liveImage = event.data;
  const noVideo = $('no-video');
  const drawEmpty = $('draw-empty');
  if (noVideo) noVideo.style.display = 'none';
  if (drawEmpty) drawEmpty.style.display = 'none';
    const liveImage = $('live-image');
    if (liveImage) showFrame(event.data, liveImage);
   const drawImage = $('draw-image');
   if (drawImage) {
    drawImage.onload = () => { resizeCanvas(); drawLine(); };
    showFrame(event.data, drawImage);
  }
};
}

async function refreshStatus() {
  try {
    const response = await fetch('/api/occupancy'); const data = await response.json();
    $('occupancy').textContent = data.occupancy ?? '—'; $('entries').textContent = data.total_entries ?? '—'; $('exits').textContent = data.total_exits ?? '—';
    $('last-event').textContent = data.last_event ? (data.last_event.direction === 'entry' ? 'Giriş' : 'Çıkış') : '—';
    $('updated').textContent = `Güncellendi ${new Date().toLocaleTimeString('tr-TR')}`;
  } catch (_) { $('connection').textContent = 'Sunucu yok'; }
}

function drawChart(data) {
  const chart = $('hourly-chart'); chart.replaceChildren();
  const values = data.map((item) => Number(item.average) || 0); const max = Math.max(1, ...values);
  data.forEach((item) => { const bar = document.createElement('div'); bar.className = 'bar'; bar.style.height = `${Math.max(2, Number(item.average) / max * 100)}%`; bar.title = `${item.bucket}: ort. ${item.average}, giriş ${item.entries}, çıkış ${item.exits}`; const label = document.createElement('small'); label.textContent = item.bucket.slice(-5); const value = document.createElement('em'); value.textContent = item.average; bar.append(value, label); chart.append(bar); });
}

let statsPeriod = 'hourly';
async function refreshStats() { try { const response = await fetch(`/api/stats?period=${statsPeriod}`); const result = await response.json(); if (result.available) { $('stats-message').textContent = ''; drawChart(result.data); } else { $('stats-message').textContent = 'İstatistikler için PostgreSQL bağlantısı bekleniyor.'; } } catch (_) { $('stats-message').textContent = 'İstatistikler alınamadı.'; } }
document.querySelectorAll('.period').forEach((button) => button.addEventListener('click', () => { document.querySelectorAll('.period').forEach((item) => item.classList.remove('active')); button.classList.add('active'); statsPeriod = button.dataset.period; $('chart-title').textContent = statsPeriod === 'hourly' ? 'Son 24 saat' : 'Son 30 gün'; refreshStats(); }));

function imageBox() { const image = $('draw-image'); const canvas = $('line-canvas'); if (!image.naturalWidth || !image.naturalHeight || !canvas.width || !canvas.height) return null; const scale = Math.min(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight); const width = image.naturalWidth * scale; const height = image.naturalHeight * scale; return { x: (canvas.width - width) / 2, y: (canvas.height - height) / 2, width, height }; }
function resizeCanvas() { const image = $('draw-image'); const canvas = $('line-canvas'); if (!image.clientWidth || !image.clientHeight) return; canvas.width = image.clientWidth; canvas.height = image.clientHeight; }
function drawLine() { const canvas = $('line-canvas'); const ctx = canvas.getContext('2d'); ctx.clearRect(0, 0, canvas.width, canvas.height); if (!state.line) return; const box = imageBox(); if (!box) return; const x1 = box.x + state.line.x1 * box.width; const y1 = box.y + state.line.y1 * box.height; const x2 = box.x + state.line.x2 * box.width; const y2 = box.y + state.line.y2 * box.height; const dx = x2 - x1; const dy = y2 - y1; const length = Math.hypot(dx, dy) || 1; const nx = -dy / length; const ny = dx / length; const centerX = (x1 + x2) / 2; const centerY = (y1 + y2) / 2; ctx.strokeStyle = '#fff'; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  const arrow = (directionX, directionY, color) => { const startX = centerX + directionX * 8; const startY = centerY + directionY * 8; const endX = centerX + directionX * 72; const endY = centerY + directionY * 72; const angle = Math.atan2(directionY, directionX); ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(startX, startY); ctx.lineTo(endX, endY); ctx.stroke(); ctx.beginPath(); ctx.moveTo(endX, endY); ctx.lineTo(endX - 13 * Math.cos(angle - Math.PI / 6), endY - 13 * Math.sin(angle - Math.PI / 6)); ctx.lineTo(endX - 13 * Math.cos(angle + Math.PI / 6), endY - 13 * Math.sin(angle + Math.PI / 6)); ctx.closePath(); ctx.fill(); };
  arrow(nx, ny, '#fff'); arrow(-nx, -ny, '#aaa'); ctx.font = 'bold 18px Arial'; ctx.fillStyle = '#fff'; ctx.fillText('+', centerX + nx * 82 - 5, centerY + ny * 82 + 6); ctx.fillStyle = '#aaa'; ctx.fillText('−', centerX - nx * 82 - 5, centerY - ny * 82 + 6); ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.arc(x1, y1, 5, 0, Math.PI * 2); ctx.fill(); ctx.fillStyle = '#aaa'; ctx.beginPath(); ctx.arc(x2, y2, 5, 0, Math.PI * 2); ctx.fill();
}
document.getElementById('line-canvas').addEventListener('click', (event) => { const rect = event.currentTarget.getBoundingClientRect(); const box = imageBox(); if (!box) return; const localX = event.clientX - rect.left; const localY = event.clientY - rect.top; if (localX < box.x || localX > box.x + box.width || localY < box.y || localY > box.y + box.height) return; const point = { x: (localX - box.x) / box.width, y: (localY - box.y) / box.height }; state.drawPoints.push(point); if (state.drawPoints.length === 2) { state.line = { x1: state.drawPoints[0].x, y1: state.drawPoints[0].y, x2: point.x, y2: point.y }; state.drawPoints = []; drawLine(); } });
window.addEventListener('resize', () => { resizeCanvas(); drawLine(); });

async function loadLine() { try { const response = await fetch(`/api/cameras/${encodeURIComponent(state.cameraId)}/line`); state.line = await response.json(); $('inside-side').value = state.line.inside_side; resizeCanvas(); drawLine(); } catch (_) {} }
$('save-line').addEventListener('click', async () => { if (!state.line) { $('settings-message').textContent = 'Önce görüntü üzerinde iki nokta seçin.'; return; } const payload = { ...state.line, inside_side: Number($('inside-side').value) }; const response = await fetch(`/api/cameras/${encodeURIComponent(state.cameraId)}/line`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) }); $('settings-message').textContent = response.ok ? 'Çizgi kaydedildi.' : 'Çizgi kaydedilemedi.'; });
$('reset-count').addEventListener('click', async () => { const response = await fetch('/api/occupancy/reset', { method:'POST' }); $('dashboard-message').textContent = response.ok ? 'Doluluk sıfırlandı.' : 'İşlem başarısız.'; refreshStatus(); });
$('reset-logs').addEventListener('click', async () => { if (!window.confirm('Giriş/çıkış logları ve istatistik geçmişi temizlensin mi?')) return; const response = await fetch('/api/logs/reset', { method:'POST' }); $('dashboard-message').textContent = response.ok ? 'Loglar temizlendi.' : 'Loglar temizlenemedi.'; refreshStatus(); refreshEvents(); refreshStats(); });

async function refreshCameras() {
  try {
    const response = await fetch('/api/cameras');
    const cameras = await response.json();
    const select = $('camera-select');
    const current = state.cameraId;
    select.replaceChildren(...cameras.map((camera) => { const option = document.createElement('option'); option.value = camera.camera_id; option.textContent = `${camera.camera_id}${camera.online ? '' : ' · çevrimdışı'}`; return option; }));
    if (!cameras.some((camera) => camera.camera_id === current)) { const option = document.createElement('option'); option.value = current; option.textContent = current; select.append(option); }
    select.value = current;
  } catch (_) {}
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
      ...cameras.filter((camera) => !sources.some((source) => source.camera_id === camera.camera_id))
        .map((camera) => ({ camera_id: camera.camera_id, kind: 'external', status: camera.online ? 'connected' : 'offline' })),
    ];
    const key = JSON.stringify(rows);
    if (key === sourceListKey) return;
    sourceListKey = key;
    const list = $('source-list');
    list.replaceChildren();
    if (!rows.length) list.textContent = 'Henüz kamera yok.';
    const labels = { connecting: 'Bağlanıyor', connected: 'Bağlı', reconnecting: 'Yeniden bağlanıyor', offline: 'Çevrimdışı', usb: 'USB', network: 'Ağ yayını', video: 'Video', external: 'Harici kaynak' };
    rows.forEach((source) => {
      const row = document.createElement('div'); row.className = 'source-row';
      const label = document.createElement('span');
      label.textContent = `${source.camera_id} · ${labels[source.kind]} · ${labels[source.status]}`;
      row.append(label);
      if (source.managed) {
        const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'secondary'; remove.textContent = 'Bağlantıyı kaldır';
        remove.addEventListener('click', async () => {
          if (!window.confirm(`${source.camera_id} bağlantısı kaldırılsın mı?`)) return;
          try {
            const response = await fetch(`/api/sources/${encodeURIComponent(source.camera_id)}`, { method: 'DELETE' });
            if (!response.ok) throw new Error();
            $('source-message').textContent = 'Bağlantı kaldırıldı.'; refreshSources();
          } catch (_) { $('source-message').textContent = 'Bağlantı kaldırılamadı.'; }
        });
        row.append(remove);
      }
      list.append(row);
    });
  } catch (_) { $('source-list').textContent = 'Kamera bağlantıları alınamadı.'; sourceListKey = ''; }
}
$('source-kind').addEventListener('change', () => {
  const kind = $('source-kind').value;
  const input = $('source-value'); input.value = ''; input.type = kind === 'usb' ? 'number' : kind === 'video' ? 'file' : 'password';
  if (kind === 'usb') input.value = '0';
  input.accept = '.mp4,.mov,.avi,.mkv';
  input.placeholder = kind === 'network' ? 'rtsp://... veya http://...' : '';
  $('source-label').textContent = kind === 'usb' ? 'USB kamera numarası' : kind === 'video' ? 'Video dosyası' : 'Yayın adresi';
  $('source-hint').textContent = kind === 'usb' ? 'Kamera numarası sunucunun çalıştığı bilgisayara aittir.' : kind === 'video' ? 'En fazla 500 MB. Video döngü halinde oynar ve sayım devam eder.' : 'Telefon veya IP kameranın sunucudan erişilebilen RTSP ya da HTTP yayın adresi.';
});
$('source-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const kind = $('source-kind').value;
  try {
    const cameraId = $('source-id').value.trim();
    const input = $('source-value');
    let response;
    if (kind === 'video') {
      const form = new FormData(); form.append('camera_id', cameraId); form.append('video', input.files[0]);
      $('source-message').textContent = 'Video yükleniyor…';
      response = await fetch('/api/sources/video', { method: 'POST', body: form });
    } else {
      const source = kind === 'usb' ? Number(input.value) : input.value.trim();
      response = await fetch('/api/sources', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ camera_id: cameraId, kind, source }) });
    }
    if (!response.ok) throw new Error(await response.text());
    $('source-id').value = ''; input.value = kind === 'usb' ? '0' : '';
    $('source-message').textContent = 'Kamera kaydedildi, bağlantı deneniyor.';
    refreshSources(); refreshCameras();
  } catch (error) { $('source-message').textContent = error.message || 'Kamera eklenemedi.'; }
});
setInterval(() => { if ($('camera-sources').classList.contains('active-view')) refreshSources(); }, 3000);

$('camera-select').addEventListener('change', () => {
  state.cameraId = $('camera-select').value;
  state.line = null;
  state.drawPoints = [];
  if (state.liveSocket) state.liveSocket.close();
  $('draw-image').removeAttribute('src');
  $('dashboard-ai-image').removeAttribute('src');
  $('dashboard-no-ai').style.display = 'block';
  connectStream(); loadLine(); refreshAiFrame();
});

let videoTestTimer = null;
function testImageBox() { const image = $('test-live-image'); const canvas = $('test-line-canvas'); if (!image.naturalWidth || !image.naturalHeight || !canvas.width || !canvas.height) return null; const scale = Math.min(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight); const width = image.naturalWidth * scale; const height = image.naturalHeight * scale; return { x: (canvas.width - width) / 2, y: (canvas.height - height) / 2, width, height }; }
function resizeTestCanvas() { const image = $('test-live-image'); const canvas = $('test-line-canvas'); if (!image.clientWidth || !image.clientHeight) return; canvas.width = image.clientWidth; canvas.height = image.clientHeight; }
function drawTestLine() { const canvas = $('test-line-canvas'); const ctx = canvas.getContext('2d'); ctx.clearRect(0, 0, canvas.width, canvas.height); if (!state.testLine) return; const box = testImageBox(); if (!box) return; const x1 = box.x + state.testLine.x1 * box.width; const y1 = box.y + state.testLine.y1 * box.height; const x2 = box.x + state.testLine.x2 * box.width; const y2 = box.y + state.testLine.y2 * box.height; const dx = x2 - x1; const dy = y2 - y1; const length = Math.hypot(dx, dy) || 1; const nx = -dy / length; const ny = dx / length; const centerX = (x1 + x2) / 2; const centerY = (y1 + y2) / 2; const selectedSide = Number($('test-inside-side').value); ctx.strokeStyle = '#fff'; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); const arrow = (direction, color, label) => { const startX = centerX + nx * direction * 8; const startY = centerY + ny * direction * 8; const endX = centerX + nx * direction * 70; const endY = centerY + ny * direction * 70; const angle = Math.atan2(endY - startY, endX - startX); ctx.strokeStyle = color; ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(startX, startY); ctx.lineTo(endX, endY); ctx.stroke(); ctx.beginPath(); ctx.moveTo(endX, endY); ctx.lineTo(endX - 12 * Math.cos(angle - Math.PI / 6), endY - 12 * Math.sin(angle - Math.PI / 6)); ctx.lineTo(endX - 12 * Math.cos(angle + Math.PI / 6), endY - 12 * Math.sin(angle + Math.PI / 6)); ctx.fill(); ctx.font = 'bold 18px Arial'; ctx.fillText(label, endX - 5, endY + 22); }; arrow(1, selectedSide === 1 ? '#fff' : '#777', '+'); arrow(-1, selectedSide === -1 ? '#fff' : '#777', '−'); ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.arc(x1, y1, 5, 0, Math.PI * 2); ctx.fill(); ctx.fillStyle = '#aaa'; ctx.beginPath(); ctx.arc(x2, y2, 5, 0, Math.PI * 2); ctx.fill(); }
document.getElementById('test-line-canvas').addEventListener('click', (event) => { const rect = event.currentTarget.getBoundingClientRect(); const box = testImageBox(); if (!box) return; const localX = event.clientX - rect.left; const localY = event.clientY - rect.top; if (localX < box.x || localX > box.x + box.width || localY < box.y || localY > box.y + box.height) return; state.testDrawPoints.push({ x: (localX - box.x) / box.width, y: (localY - box.y) / box.height }); if (state.testDrawPoints.length === 2) { state.testLine = { x1: state.testDrawPoints[0].x, y1: state.testDrawPoints[0].y, x2: state.testDrawPoints[1].x, y2: state.testDrawPoints[1].y }; state.testDrawPoints = []; state.testLineSaved = false; $('save-test-line').disabled = false; $('start-video-test').disabled = true; $('video-test-message').textContent = 'Çizgi hazır. Çizgiyi kaydedin.'; drawTestLine(); } });
$('clear-test-line').addEventListener('click', () => { state.testLine = null; state.testLineSaved = false; state.testDrawPoints = []; $('save-test-line').disabled = true; $('start-video-test').disabled = true; $('video-test-message').textContent = 'Çizgi sıfırlandı.'; drawTestLine(); });
document.getElementById('test-inside-side').addEventListener('change', drawTestLine);
function connectTestStream(runId) { if (state.testSocket) state.testSocket.close(); const protocol = location.protocol === 'https:' ? 'wss' : 'ws'; const socket = new WebSocket(`${protocol}://${location.host}/ws/video-tests/${runId}/stream`); socket.binaryType = 'blob'; socket.onmessage = (event) => { const image = $('test-live-image'); image.onload = () => { resizeTestCanvas(); drawTestLine(); }; showFrame(event.data, image); image.hidden = false; $('test-draw-empty').style.display = 'none'; }; socket.onclose = () => { if (state.testSocket === socket && state.testRunning) $('video-test-message').textContent = 'Test görüntü bağlantısı kesildi.'; }; state.testSocket = socket; }
document.getElementById('save-test-line').addEventListener('click', async () => { if (!state.testLine) { $('video-test-message').textContent = 'Önce görüntü üzerinde iki nokta seçin.'; return; } const payload = { ...state.testLine, inside_side:Number($('test-inside-side').value) }; if (state.testRunning) { const response = await fetch(`/api/video-tests/${state.testVideoId}/line`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) }); if (!response.ok) { $('video-test-message').textContent = 'Çalışan testin çizgisi güncellenemedi.'; return; } } state.testLineSaved = true; $('start-video-test').disabled = state.testRunning; $('video-test-message').textContent = state.testRunning ? 'Çizgi güncellendi.' : 'Çizgi kaydedildi.'; });
async function pollVideoTest(runId) {
  const response = await fetch(`/api/video-tests/${runId}`);
  if (!response.ok) throw new Error('Test durumu alınamadı.');
  const run = await response.json();
  const progress = run.progress == null ? `${run.processed_frames} kare` : `${run.progress}% (${run.processed_frames}/${run.total_frames})`;
  $('video-test-progress').textContent = progress;
  $('test-live-status').textContent = run.status === 'completed' ? 'Tamamlandı' : run.status === 'failed' ? 'Hata' : 'İşleniyor';
  if (run.result) {
    $('test-entries').textContent = run.result.total_entries;
    $('test-exits').textContent = run.result.total_exits;
    $('test-occupancy').textContent = run.result.occupancy;
    $('test-details').textContent = `${run.result.events} olay · ${run.result.processing_ms} ms işlem süresi · ${run.fps} FPS`;
  }
  const testTable = $('test-event-log'); testTable.replaceChildren();
  if (!run.events.length) { const row = document.createElement('tr'); row.innerHTML = '<td colspan="4" class="empty-cell">Henüz hareket yok</td>'; testTable.append(row); }
  run.events.slice().reverse().forEach((event) => { const row = document.createElement('tr'); const direction = event.direction === 'entry' ? 'Giriş' : 'Çıkış'; row.innerHTML = `<td>${event.frame}</td><td class="direction-${event.direction}">${direction}</td><td>#${event.track_id}</td><td>${event.occupancy}</td>`; testTable.append(row); });
  state.testRunning = run.status === 'queued' || run.status === 'running';
  if (run.status === 'queued' || run.status === 'running') {
    const refreshMs = Math.max(100, Math.round(1000 / (Number(run.fps) || 5)));
    videoTestTimer = setTimeout(() => pollVideoTest(runId).catch((error) => { $('video-test-message').textContent = error.message; }), refreshMs);
    return;
  }
  if (run.status === 'failed') { if (state.testSocket) state.testSocket.close(); $('video-test-message').textContent = `Test başarısız: ${run.error}`; return; }
  if (state.testSocket) state.testSocket.close();
  $('video-test-message').textContent = 'Test tamamlandı.';
  $('test-output-download').href = run.video;
  $('test-output-download').hidden = false;
}

document.getElementById('upload-video-test').addEventListener('click', async () => {
  const file = $('test-video').files[0];
  if (!file) { $('video-test-message').textContent = 'Önce bir video seçin.'; return; }
  if (videoTestTimer) clearTimeout(videoTestTimer);
  $('video-test-message').textContent = 'Video yükleniyor...';
  const form = new FormData();
  form.append('video', file);
  form.append('initial_occupancy', $('test-initial-occupancy').value || '0');
  try {
    const response = await fetch('/api/video-tests', { method:'POST', body:form });
    const payload = response.headers.get('content-type')?.includes('application/json')
      ? await response.json() : await response.text();
    if (!response.ok) throw new Error(payload.message || payload || 'Video testi başlatılamadı.');
    state.testVideoId = payload.id;
    state.testLine = null;
    state.testLineSaved = false;
    state.testRunning = false;
    if (state.testSocket) state.testSocket.close();
    state.testDrawPoints = [];
    $('start-video-test').disabled = true;
    $('save-test-line').disabled = true;
    $('test-live-image').hidden = true;
    $('test-draw-empty').style.display = 'block';
    $('test-output-download').hidden = true;
    $('video-test-message').textContent = '';
    const image = $('test-live-image');
    image.onload = () => { resizeTestCanvas(); drawTestLine(); };
    image.src = `${payload.preview}?v=${Date.now()}`;
    $('test-draw-empty').style.display = 'none';
    $('video-test-message').textContent = 'İlk kare hazır. Görüntü üzerinde çizgiyi belirleyin.';
  } catch (error) { $('video-test-message').textContent = error.message; }
});

document.getElementById('start-video-test').addEventListener('click', async () => {
  if (!state.testVideoId || !state.testLineSaved) { $('video-test-message').textContent = 'Önce çizgiyi çizip kaydedin.'; return; }
  $('video-test-message').textContent = 'Test başlatılıyor...';
  try {
    const response = await fetch(`/api/video-tests/${state.testVideoId}/start`, {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ ...state.testLine, inside_side:Number($('test-inside-side').value), initial_occupancy:Number($('test-initial-occupancy').value) || 0, fps:Number($('test-fps').value) || 5 }),
    });
    const payload = response.headers.get('content-type')?.includes('application/json')
      ? await response.json() : await response.text();
    if (!response.ok) throw new Error(payload.message || payload || 'Video testi başlatılamadı.');
    state.testRunning = true;
    $('start-video-test').disabled = true;
    $('video-test-message').textContent = `Test çalışıyor (${Number($('test-fps').value) || 5} FPS)...`;
    connectTestStream(payload.id);
    pollVideoTest(payload.id).catch((error) => { $('video-test-message').textContent = error.message; });
  } catch (error) { $('video-test-message').textContent = error.message; }
});

window.addEventListener('resize', () => { resizeTestCanvas(); drawTestLine(); });
connectStream(); loadLine(); refreshStatus(); refreshEvents(); refreshAiFrame(); refreshStats(); refreshCameras(); setInterval(refreshStatus, 1000); setInterval(refreshEvents, 2000); setInterval(refreshAiFrame, 1000); setInterval(refreshStats, 30000); setInterval(refreshCameras, 3000);
