# TODO

## Çok kameralı kurulum

- [x] Kamera başına takip ve çizgi sayacı, alan genelinde doluluk toplamı
- [ ] Panelden kamera kaynağı ekleme, kaldırma ve bağlantı durumunu gösterme
  - [x] USB ve RTSP/HTTP (telefon yayını dahil) kaynaklarını panelden bağlama
  - [ ] Video dosyasını panelden kaynak olarak yükleme ve oynatma
- [x] Kamera seçip her kamera için çizgi ve giriş yönü ayarlama
- [ ] İki gerçek kaynakta 10 giriş ve 10 çıkış ile sayımı doğrulama
- [ ] Bağlantı kesilmesi ve yeniden bağlanmayı doğrulama
- [ ] 5 ve 10 kamerada gecikme, atlanan kare ve sayım doğruluğunu ölçme
- [ ] Ölçüme göre kuyruk ve işlem kapasitesini iyileştirme

## Diğer işler

- [x] Alt orta takip noktası, tolerans ve ardışık kare doğrulaması
- [x] `data/` için sınırlı saklama ve otomatik temizlik
- [x] Panelden video yükleyip AI ile test etme
- [ ] ESP32 Wi-Fi/WebSocket yeniden bağlanmasını doğrulama
- [ ] PostgreSQL kalıcılığını uçtan uca doğrulama
- [ ] Panel girişi ekleme
- [ ] Çoklu sınıf desteğini değerlendirme
- [ ] Render dağıtımını değerlendirme
- [ ] İleride yüz tanıma ihtiyacını ve mahremiyet koşullarını değerlendirme

## Kararlar

- Her kamera kendi çizgisini ve takip durumunu kullanır.
- Çizgi ve içerinin hangi taraf olduğu panelden ayarlanır.
- Geçişler kişi kutusunun alt orta noktasıyla değerlendirilir.
