# Oda Doluluk

Kamera görüntülerinden kişi geçişi ve alan doluluğu takibi için yerel prototip.

## Çalıştırma

Linux’ta Python 3.12, Bash ve FFmpeg kurulu olmalıdır. Video testi çıktısı için FFmpeg’in `libopenh264` kodlayıcısını içermesi gerekir.

```bash
./run.sh
```

İlk çalıştırmada `.venv` oluşturulur, PyTorch’un CPU sürümü ve sunucu bağımlılıkları kurulur. Panel varsayılan olarak `http://localhost:8080` adresinde açılır. Yerel ağdan erişmek için `./run.sh --addr 0.0.0.0` kullanın.

GPU kurulumu için donanımınıza uygun [PyTorch paket dizinini](https://pytorch.org/get-started/previous-versions/) seçin ve ayrı bir ortam kullanın. Örneğin, CUDA 13.0 için:

```bash
ODA_DOLULUK_VENV=.venv-gpu ODA_DOLULUK_TORCH_INDEX=https://download.pytorch.org/whl/cu130 ./run.sh
```

Video indirme aracı için `.venv/bin/python -m pip install -r scripts/requirements.txt` komutunu çalıştırın. Video gönderme aracı sunucu bağımlılıklarını kullanır. Ortam etkinleştirildiğinde iki aracı da `./scripts/video_sender.py --help` ve `./scripts/youtube_download.py --help` komutlarıyla çalıştırabilirsiniz.

## Model dosyası

İlk açılışta `models/yolo26n.pt` eksikse sunucu, ağırlıkları [Ultralytics’in YOLO26 sürümünden](https://github.com/ultralytics/assets/releases/tag/v8.4.0) indirir ve SHA-256 özetini doğrular. Sonraki açılışlarda yerel dosya kullanılır. Çevrimdışı kurulumda bu dosyayı önceden `models/yolo26n.pt` konumuna koyabilir veya `./run.sh --model /dosya/yolu/yolo26n.pt` ile mevcut bir dosyayı seçebilirsiniz.

Test videoları yerel olarak `test_videos/` klasörüne konabilir.

## İstatistiklerin saklanması

- `DATABASE_URL` tanımlı değilse doluluk ve geçiş istatistikleri `data/runtime/statistics.sqlite3` dosyasına kaydedilir. Kamera durduğunda yeni ölçüm gelmez, kayıtlı geçmiş backend yeniden başlatıldığında görünmeye devam eder.
- `DATABASE_URL` tanımlıysa istatistikler PostgreSQL’e kaydedilir. Bağlantı kurulamazsa kamera paneli açılır ve İstatistikler ekranı bağlantı hatasını gösterir. SQLite’a otomatik geçiş yapılmaz. Bağlantıyı düzelttikten sonra backend’i yeniden başlatın.
- İki depolama seçeneği ayrı geçmişler tutar. Geçmişler otomatik taşınmaz veya birleştirilmez.

## Kamera kaynakları

**Kameralar** sekmesinden sunucuya takılı USB kamerayı veya erişilebilir bir RTSP/HTTP yayınını ekleyin. Telefon için RTSP ya da HTTP üzerinden MJPEG yayınlayabilen bir uygulama gerekir. Bağlantı kurulunca üstteki kamera seçicisinden görüntüyü seçip **Çizgi Ayarı** bölümünde geçiş çizgisini çizin.

**Video dosyası** kaynağı ile MP4, MOV, AVI veya MKV kayıtlarını (en fazla 500 MB) ayrı kamera olarak yükleyebilirsiniz. Video kendi FPS hızında döngü halinde oynar. Her döngüde takip yenilenir, giriş ve çıkış toplamları birikmeye devam eder. Video bağlantısını kaldırınca yüklenen dosya da silinir.

Kaynaklar `data/runtime/camera_sources.json` içinde yerel olarak saklanır ve sunucu açıldığında yeniden bağlanır. Yayın adresi parola içerebilir. Dosya yalnızca sahibi tarafından okunabilecek şekilde oluşturulur. Geçersiz bir kaynak dosyası `camera_sources.json.invalid-*` adıyla korunur ve panel kayıtlı kaynaklar olmadan açılır. Panelde henüz giriş koruması yoktur, sunucuyu yalnızca güvenilen ağda açın.

## Testler

```bash
.venv/bin/python -m unittest discover -s tests
```

PostgreSQL entegrasyon testini de çalıştırmak için `TEST_DATABASE_URL` değişkenine test veritabanının bağlantı adresini verin. Test, bu veritabanında kendi geçici şemasını oluşturup kaldırır.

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
server/database.py   PostgreSQL ve yerel SQLite istatistik kaydı
server/video_test.py Video testi iş akışı
test_videos/         Yerel video test örnekleri
```

`data/runtime/`, geçici video ve görüntü dosyaları, sanal ortamlar ve yerel sır dosyaları Git dışında tutulur. ESP32-CAM ayarı için `firmware/esp32_cam/README.md` dosyasına bakın.
