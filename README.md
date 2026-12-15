# Oda Doluluk

Kamera görüntülerinden kişi geçişi ve alan doluluğu takibi için yerel prototip.

## Çalıştırma

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r server/requirements.txt
python -m server.app
```

Panel varsayılan olarak `http://localhost:8080` adresinde açılır. Yerel ağdan erişmek için `python -m server.app --addr 0.0.0.0` kullanılır. PostgreSQL isteğe bağlıdır; etkinleştirmek için `DATABASE_URL` ortam değişkenini tanımlayın.

**Kameralar** sekmesinden sunucuya takılı USB kamerayı veya erişilebilir bir RTSP/HTTP yayınını ekleyin. Telefon için RTSP ya da HTTP üzerinden MJPEG yayınlayabilen bir uygulama gerekir. Bağlantı kurulunca üstteki kamera seçicisinden görüntüyü seçip **Çizgi Ayarı** bölümünde geçiş çizgisini çizin.

**Video dosyası** kaynağı ile MP4, MOV, AVI veya MKV kayıtlarını (en fazla 500 MB) ayrı kamera olarak yükleyebilirsiniz. Video kendi FPS hızında döngü halinde oynar. Her döngüde takip yenilenir, giriş ve çıkış toplamları birikmeye devam eder. Video bağlantısını kaldırınca yüklenen dosya da silinir.

Kaynaklar `data/runtime/camera_sources.json` içinde yerel olarak saklanır ve sunucu açıldığında yeniden bağlanır. Yayın adresi parola içerebilir. Dosya yalnızca sahibi tarafından okunabilecek şekilde oluşturulur. Panelde henüz giriş koruması yoktur, sunucuyu yalnızca güvenilen ağda açın.

## Yapı

```text
firmware/esp32_cam/  ESP32-CAM firmware ve kurulum notları
frontend/            HTML, CSS ve tarayıcı JavaScript'i
models/              YOLO model dosyası
scripts/             Video indirme ve gönderme yardımcıları
server/app.py        Sunucuyu başlatma ve uygulama kurulumu
server/web.py        HTTP ve WebSocket uçları
server/camera_manager.py Kamera başına takip ve ortak doluluk yönetimi
server/camera_sources.py USB ve ağ kaynaklarının bağlantıları
server/ai/           Kişi algılama ve çizgi geçiş sayacı
server/database.py   İsteğe bağlı PostgreSQL kalıcılığı
server/video_test.py Video testi iş akışı
test_videos/         Yerel video test örnekleri
```

`data/`, sanal ortamlar ve yerel sır dosyaları Git dışında tutulur. ESP32-CAM ayarı için `firmware/esp32_cam/README.md` dosyasına bakın.
