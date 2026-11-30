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

## Yapı

```text
firmware/esp32_cam/  ESP32-CAM firmware ve kurulum notları
frontend/            HTML, CSS ve tarayıcı JavaScript'i
models/              YOLO model dosyası
scripts/             Video indirme ve gönderme yardımcıları
server/app.py        Sunucuyu başlatma ve uygulama kurulumu
server/web.py        HTTP ve WebSocket uçları
server/camera_manager.py Kamera başına takip ve ortak doluluk yönetimi
server/ai/           Kişi algılama ve çizgi geçiş sayacı
server/database.py   İsteğe bağlı PostgreSQL kalıcılığı
server/video_test.py Video testi iş akışı
test_videos/         Yerel video test örnekleri
```

`data/`, sanal ortamlar ve yerel sır dosyaları Git dışında tutulur. ESP32-CAM ayarı için `firmware/esp32_cam/README.md` dosyasına bakın.
