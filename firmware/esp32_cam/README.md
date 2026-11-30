# ESP32-CAM Periyodik JPEG Yükleyici

Bu firmware, AI Thinker ESP32-CAM üzerindeki OV2640 kameradan periyodik olarak JPEG kare yakalar ve yerel ağdaki AI test sunucusuna kalıcı WebSocket bağlantısı üzerinden binary JPEG olarak gönderir.

Firmware'in kapsamı yalnızca görüntü yakalama ve yüklemedir. Backend, görüntü işleme, YOLO, veritabanı ve kullanıcı arayüzü bu kapsamın dışındadır.

## Dizin Yapısı

| Dosya | Görev |
|---|---|
| `esp32_cam.ino` | Başlangıç, ana döngü, yakalama/yükleme zamanlaması |
| `config.h` | Aralık, çözünürlük, kalite, timeout, endpoint yolu |
| `camera_pins.h` | AI Thinker pin haritası |
| `camera_manager.h/.cpp` | Kamera başlatma, JPEG yakalama, frame buffer bırakma |
| `wifi_manager.h/.cpp` | Wi-Fi bağlantısı ve backoff'lu yeniden bağlanma |
| `uploader.h/.cpp` | WebSocket bağlantısı ve binary JPEG gönderimi |
| `secrets.h` | Yerel Wi-Fi/backend ayarları, git dışında tutulur |
| `secrets.example.h` | Gerçek bilgi içermeyen örnek yapılandırma |
| `.gitignore` | `secrets.h` ve derleme çıktılarını hariç tutar |

## Gereksinimler

- AI Thinker ESP32-CAM + OV2640
- Arduino IDE 2.3.10
- ESP32 Arduino core 3.3.12
- Arduino Library Manager’dan `WebSockets` (Links2004 / Markus Sattler)
- 5V / en az 1A besleme (kararlı çalışma için 2A önerilir)
- USB-TTL programlayıcı veya kart üzerinde USB-serial varsa uygun kablo
- ESP32 ile backend bilgisayarı aynı 2.4 GHz Wi-Fi ağında

### USB-TTL güç uyarısı

USB-TTL’nin yalnızca PC’ye takılı olması seri haberleşme için yeterlidir; ancak ESP32-CAM’i USB-TTL’nin 5V hattından beslemek kamera ve Wi-Fi akım darbelerinde voltaj düşümüne ve ısınmaya neden olabilir. Kararlı kullanımda ESP32-CAM’in `5V` pinini ayrı, regüle edilmiş 5V/2A kaynakla besleyin; USB-TTL ile yalnızca `TX`, `RX` ve ortak `GND` bağlayın. Harici 5V ile USB-TTL 5V hattını aynı anda bağlamayın. `3V3` pinine 5V vermeyin.

Firmware’de `WIFI_POWER_SAVE` varsayılan olarak açıktır. Bu USB beslemesindeki tüketimi azaltır; akıcılık yetersiz kalırsa kapatılabilir, fakat ısınma artabilir.

## Yapılandırma

`secrets.h` dosyasını düzenle:

```cpp
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

#define BACKEND_BASE_URL "http://YOUR_COMPUTER_LAN_IP:8080"
#define CAMERA_ID "cam-01"
```

- `BACKEND_BASE_URL`: Sunucunun çalıştığı bilgisayarın LAN IP’si ve portu. `YOUR_COMPUTER_LAN_IP` yerine bilgisayarın IP’sini yaz. WebSocket yolu firmware tarafından eklenir.
- `CAMERA_ID`: İstek yolunda kullanılacak kamera kimliği.
- `127.0.0.1` veya `localhost` kullanma; ESP32 kendi üzerinden erişemez. Bilgisayarın LAN IP'sini kullan.

`secrets.h` `.gitignore` içindedir. Gerçek Wi-Fi şifresi ve ortam bilgileri kaynak koduna yazılmamalıdır. Sıfırdan yapılandırma için:

```bash
cp secrets.example.h secrets.h
```

WebSocket endpoint’i ve diğer çalışma ayarları `config.h` içindedir:

```cpp
constexpr uint32_t CAPTURE_INTERVAL_MS = 1000;
constexpr framesize_t FRAME_SIZE = FRAMESIZE_VGA;
constexpr int JPEG_QUALITY = 12;
constexpr char WS_PATH_TEMPLATE[] = "/ws/cameras/%s/frames";
```

Değişiklikten sonra firmware yeniden derlenip yüklenmelidir. Endpoint şu an derleme zamanında sabittir.

## WebSocket Sözleşmesi

Firmware şu adrese WebSocket bağlantısı açar:

```text
ws://<PC_LAN_IP>:<PORT>/ws/cameras/<CAMERA_ID>/frames

Her binary WebSocket mesajı ham JPEG byte'larından oluşur.
```

- Gövde: JPEG dosyasının kendisi; multipart veya base64 yok
- Sunucu her kareden sonra JSON ACK gönderir
- Bağlantı koparsa WebSockets kütüphanesi yeniden bağlanmayı dener
- Auth ve TLS/WSS şu an yok; yalnızca yerel ağ geliştirme kullanımı içindir

Bu sözleşme AI test sunucusu için geçerlidir. Gerçek Go backend kullanılacaksa aynı WebSocket endpoint’i ayrıca uygulanmalıdır.

### Yerel Backend Gereksinimleri

Backend `127.0.0.1` yerine `0.0.0.0` üzerinde dinlemelidir. Örnek port `8080`:

```bash
# Bilgisayarın LAN IP'sini bul
hostname -I

# Geçici olarak Fedora firewall portu aç (yönetici işlemi)
sudo firewall-cmd --add-port=8080/tcp
```

Sunucunun HTTP uyumluluk endpoint’ini istersen `curl` ile doğrula:

```bash
curl -v -X POST "http://YOUR_COMPUTER_LAN_IP:8080/api/cameras/cam-01/frames" \
  -H "Content-Type: image/jpeg" \
  --data-binary @test.jpg
```

## Arduino IDE Ayarları

`Tools` menüsünde:

- Board: `esp32` > `AI Thinker ESP32-CAM`
- CPU Frequency: `240MHz (WiFi/BT)`
- Flash Frequency: `80MHz`
- Flash Mode: `QIO`
- Partition Scheme: `Huge APP (3MB No OTA/1MB SPIFFS)`
- Upload Speed: `460800` (kararsızsa `115200`)
- Port: ESP32-CAM'in bağlı olduğu port, örn. `/dev/ttyUSB0`
- Serial Monitor: `115200`

## Karta Yükleme

Kart üzerinde USB-serial yoksa USB-TTL bağlantısı:

| USB-TTL | ESP32-CAM |
|---|---|
| 5V | 5V |
| GND | GND |
| TX | U0R |
| RX | U0T |

Programlama için:

1. `GPIO0` pinini `GND`'ye bağla.
2. Karta reset at veya gücü kesip yeniden ver.
3. Arduino IDE'den `Upload` çalıştır.
4. Yükleme bitince `GPIO0`-`GND` bağlantısını kaldır.
5. Reset at ve Serial Monitor'ü `115200` Baud'da aç.

Bazı kartlarda `GPIO0` butonu veya onboard USB-serial bulunur; bu durumda ilgili buton/kablo yeterlidir.

## Beklenen Seri Log Örneği

```text
[BOOT] ESP32-CAM periodic JPEG uploader
[BOOT] free_heap=... psram=yes
[WIFI] connecting to "my-network"
[WIFI] connection attempt, backoff=2000 ms
[CAM] init frame_size=8 quality=12 fb_count=1 psram=yes
[CAM] ready
[WIFI] connected ip=192.168.1.50 rssi=-55
[CAM] captured 640x480 24567 bytes
[WS] connecting YOUR_COMPUTER_LAN_IP:8080/ws/cameras/cam-01/frames
[WS] connected
[WS] frame sent bytes=24567 duration=12 ms
```

Gerçek JPEG boyutu, IP, RSSI ve süreler değişebilir. Loglarda Wi-Fi şifresi veya auth token yazılmaz.

## Sorun Giderme

### Kamera başlatılamıyor

- Kamera ribon kablosunun doğru ve tam oturduğunu kontrol et.
- Kart modelinin AI Thinker ESP32-CAM olduğundan emin ol; farklı klonda pinler değişebilir.
- `psram=no` görünüyorsa kartta PSRAM olmayabilir veya board profili yanlıştır. Kod VGA'da DRAM'e düşer ancak kararlılık düşebilir.
- 5V beslemeyi ve kabloları kontrol et. Yetersiz besleme kamera init hatasına veya reset döngüsüne yol açar.

### Wi-Fi bağlanmıyor

- ESP32 yalnızca 2.4 GHz destekler; 5 GHz ağa bağlanamaz.
- SSID/şifre `secrets.h` içinde doğru mu?
- `status=1` genellikle SSID bulunamadı, `status=4` bağlantı başarısız anlamına gelir.
- Yönlendirici MAC filtresi veya istemci izolasyonu açıksa kapat.

### Backend'e ulaşılamıyor

- Backend `0.0.0.0` üzerinde mi dinliyor?
- `BACKEND_BASE_URL` bilgisayarın LAN IP'si mi?
- Fedora firewall'da port açık mı?
- Bilgisayar ve ESP32 aynı ağda mı?
- Backend loglarında isteğin geldiği görülüyor mu?

### WebSocket hataları

- `404`: Yol veya `CAMERA_ID` backend route'u ile uyuşmuyor.
- `401/403`: Backend auth bekliyor; firmware'de şu an auth yok.
- `413`: Gövde boyutu backend limitini aşıyor.
- Negatif durum kodu: WebSocket bağlantısı veya DNS hatası. Seri logdaki `[WS]` satırlarına bak.
- `-1000`: Oluşturulan path buffer'a sığmadı.
- `-1002`: WebSocket henüz bağlanmadı; sonraki karede tekrar denenecek.
- `-1003`: JPEG WebSocket üzerinden gönderilemedi.

### Cihaz reset atıyor

- Besleme yetersiz olabilir; 5V/2A adaptör ve kısa, kalın kablolar kullan.
- Kamera ve Wi-Fi aynı anda yüksek akım çeker.
- Gerekirse çözünürlüğü düşür veya yakalama aralığını artır.

## Kaynak ve Bellek Davranışı

- Aynı anda yalnızca bir kamera frame buffer'ı tutulur.
- Frame, yükleme denemesi bittikten sonra `esp_camera_fb_return()` ile bırakılır.
- Görüntü kuyruğu, SD kart veya kalıcı depolama yoktur.
- Yakalama aralığı yükleme tamamlandıktan sonra yeniden başlar; yükleme sürerken yeni kare alınmaz.
- Sürekli video akışı, görüntü işleme veya nesne tespiti yapılmaz.

## Doğrulanmış ve Doğrulanmamış Durumlar

Derleme:

```text
Sketch uses 1033413 bytes (32%) of program storage space.
Global variables use 60280 bytes (18%) of dynamic memory.
```

- Derleme: `esp32:esp32:esp32cam` için başarılı.
- Fiziksel donanım testi: Bu README hazırlanırken kart bağlı değildi; kamera, Wi-Fi ve uçtan uca yükleme davranışı donanımda test edilmedi.
- Backend endpoint'i: Backend henüz boş olduğu için sözleşme doğrulanmadı; yol ve gövde biçimi varsayımdır.
- Board profili: AI Thinker ESP32-CAM ve OV2640 varsayıldı. Klon kartlarda pinler/PSRAM farklı olabilir.
- WSS/TLS ve auth: Bu sürümde yok. Yerel geliştirme için WS kullanılıyor.

## Sonraki Adımlar

- WebSocket bağlantısını tarayıcıdaki `/ws/stream` akışından doğrula.
- Üretim öncesi auth ve WSS/TLS ekle. Öneri: token'ı yalnızca WSS üzerinden gönder; sertifika doğrulamasını kapatma.
- WSS için `WiFiClientSecure`, CA sertifikası, doğru saat (NTP) ve sertifikada IP/alan adı uyumu gerekir.
- Cihaz IP'si değişiyorsa DHCP reservation veya sabit IP kullan.
