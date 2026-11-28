# Meridyen medya sunucusu

Fotoğraf, video, ses ve dosyaları **kovanda** (7/24 açık cihazımızda) tutar.
Firebase'in kısıtlarını ortadan kaldırıyor:

|                       | Eskiden (Firebase RTDB)            | Şimdi (medya sunucusu)               |
|-----------------------|------------------------------------|--------------------------------------|
| Yer                   | 1 GB ücretsiz kota (tüm proje)     | cihazın diski kadar                  |
| Şişme                 | base64: her bayt +%33              | yok, dosya olduğu gibi               |
| Tek dosya             | kota ve base64 yüzünden sınırlı    | 2 GB (ayarlanabilir)                 |
| Videoda ileri sarma   | taklit                             | gerçek (HTTP Range)                  |
| Yükleme koparsa       | baştan                             | kaldığı yerden (4 MB parçalar)       |

Mesajlar, profiller ve diğer her şey yine Firebase'de; değişen yalnız medyanın
durduğu yer.

## Barındırma platformunda (zip yükleyerek)

Zip'i yükle; platform `requirements.txt`'i görüp bağımlılığı kendisi kuruyor.
Uygulama ayarlarında:

| Ayar               | Değer                                   |
|--------------------|-----------------------------------------|
| Başlatma komutu    | `python3 medya_sunucusu.py`             |
| `MEDYA_DEPO`       | platformun **kalıcı disk** klasörü (örn. `/data/medya`) |

`Procfile` da var (`web: python3 medya_sunucusu.py`); platform onu okuyorsa
başlatma komutunu boş bırakabilirsin.

- **Port:** platformun verdiği `PORT` ortam değişkeni kendiliğinden okunuyor.
- **Kalıcı disk ŞART:** `MEDYA_DEPO` verilmezse dosyalar uygulama klasörünün
  içindeki `depo/`'ya yazılıyor. Platform her yüklemede arşivi yeniden açıyorsa
  o klasör siliniyor ve **bütün medyalar gider**.
- **Boş yer:** sunucu diskte en az 1 GB boş yer bırakıyor (`MEDYA_MIN_BOS_MB`);
  disk küçükse bu değeri düşür, yoksa her yükleme "sunucuda yer kalmadı" alır.
- Sonra kalıcı linki uygulamada **Ayarlar → Yönetim → Kovan → Medya sunucusu**'na yaz.

`kur.sh` ve `calistir.sh` platformda GEREKMİYOR; onlar kendi cihazına
(Linux/Termux) kurulum için.

## Kendi cihazına kurulum (Linux / Termux)

1. Klasörü kovana kopyala (zip'i aç), içinde:

   ```sh
   ./kur.sh
   ```

   Anahtar dosyası, tünel, hesap **istemiyor**. Bitince şunu görmelisin:

   ```
   Sunucu ayağa kalkıyor — çalışıyor.
     yerel adres: http://127.0.0.1:8090
     depo       : 0 dosya, 0.0 MB; boş yer 51234 MB
   ```

2. **Kalıcı linkini** (HTTPS) bu cihazın 8090 portuna yönlendir.
   Port başka olsun istersen: `./kur.sh --port 9000`.

3. Uygulamada **Ayarlar → Yönetim → Kovan → Medya sunucusu**: linki yaz,
   **Kaydet**. Panel kaydetmeden önce linki sınıyor ve sonra durumu hep
   orada gösteriyor:

   ```
   ✓ Çalışıyor · 1284 dosya, 8,4 GB · boş yer 50,0 GB · sürüm 1.1
   ```

HTTPS şart: uygulama (web de APK da) http adrese bağlanamıyor.

Termux'ta (Android) bildirim sunucusundaki gibi: Termux'un pil kısıtlaması
kapalı olmalı, Termux:Boot bir kez açılmış olmalı (telefon açılınca sunucu
kendiliğinden başlar).

## Nasıl çalışıyor

- Link veritabanında `sistem/medyaSunucusu`'nda duruyor; kural onu **yalnız
  yöneticiye** yazdırıyor (bir kullanıcı değiştirebilseydi herkesin
  fotoğraflarını kendi sunucusuna çekebilirdi).
- Uygulama yeni medya gönderirken sunucunun `/saglik` ucunu yokluyor (sonuç
  1 dakika akılda tutuluyor). Yanıt veriyorsa dosya oraya gidiyor; **link
  yoksa, sunucu yanıt vermiyorsa ya da yükleme yarıda kalırsa eskisi gibi
  Firebase'e** yazılıyor. Gönderen hiçbir fark görmüyor.
- Mesajın medya kaydında **link değil, yalnız dosya kimliği** duruyor. Link
  değişirse (aynı cihaz, yeni adres) eski medyalar da yeni linkten açılıyor.
- Eski (Firebase'deki) medyaların hepsi açılmaya devam ediyor; taşınmıyorlar.

### Erişim

- **Yüklemek ve silmek** oturum ister: uygulama kullanıcının Firebase oturum
  belirtecini gönderiyor, sunucu onu Google'ın açık anahtarıyla kendisi
  doğruluyor (gizli anahtar gerekmiyor).
- **Silebilen:** dosyanın sahibi, ya da dosyanın gönderildiği sohbetin öbür
  katılımcısı (kaybolan mesajlar süresi dolunca karşı tarafta da siliniyor).
- **Okumak** Firebase Storage'ın indirme adresleri gibi: adresi bilen
  okuyabilir. Kimlik 144 bitlik rastgele bir değer (tahmin edilemez) ve
  yalnız mesajın içinde, yani yalnız sohbetin taraflarının görebildiği
  yerde duruyor. Böylece fotoğraf ve video doğrudan, ileri sarmalı açılıyor.
- HTML/SVG gibi tarayıcının çalıştırabileceği türler **gösterilmiyor**, yalnız
  indiriliyor.

## Günlük kullanım

| İş                | Linux (systemd)                         | Termux                              |
|-------------------|-----------------------------------------|-------------------------------------|
| Günlük            | `journalctl -u meridyen-medya -f`       | `tail -f medya.log`                 |
| Yeniden başlat    | `./kur.sh`                              | `./kur.sh`                          |
| Durdur / kaldır   | `./kur.sh --kaldir`                     | `./kur.sh --kaldir`                 |
| Durum             | Yönetim paneli, ya da `curl localhost:8090/saglik` | aynı                     |

`./kur.sh` her zaman yeniden çalıştırılabilir; ayarlar ve dosyalar silinmez.

## Ayarlar (`.env`)

| Ayar                         | Varsayılan          | Anlamı                                          |
|------------------------------|---------------------|-------------------------------------------------|
| `PORT`                       | `8090`              | kalıcı linkin yönlendirileceği port (`--port`)   |
| `MEDYA_DINLE`                | `0.0.0.0`           | ters vekil aynı cihazdaysa `127.0.0.1` yeter     |
| `MEDYA_DEPO`                 | `./depo`            | dosyaların klasörü (`./kur.sh --depo YOL`)       |
| `MEDYA_EN_BUYUK_MB`          | `2048`              | tek dosya sınırı                                 |
| `MEDYA_MIN_BOS_MB`           | `1024`              | disk bu kadar boş kalsın; altında yükleme reddedilir |
| `MEDYA_YARIM_OMUR_SAAT`      | `48`                | bitmeyen yüklemeler bu kadar sonra silinir      |

Dosyalar `depo/d/<ilk iki harf>/<kimlik>` olarak, yanında `.json` üstverisiyle
duruyor. **Yedek almak = `depo/` klasörünü kopyalamak.**

## Bilinmesi gerekenler

- **Cihaz kapalıysa** sunucudaki medya o sürede açılmaz (mesajlar açılır).
  Yeni medya o sürede Firebase'e gider. Panel bunu "✗ Ulaşılamıyor" diye gösterir.
- **Link başka bir cihaza** çevrilirse eski cihazdaki medyalar açılmaz (panel
  kaydetmeden önce uyarıyor). Cihaz değişecekse `depo/` klasörünü yenisine taşı.
- **Sunucu kapalıyken silinen** mesajın dosyası sunucuda kalır (kaydı
  silindiği için kimse ulaşamaz).

## Sınamalar

```sh
python3 sinama/test_medya.py     # sunucu (gerçek süreç, sahte Google anahtarı)
python3 sinama/test_kur.py       # kurulum: Linux + Termux benzetimi
```

Uygulamanın istemci kodu da gerçek sunucuya karşı sınanıyor:
`scripts/test_medya_istemci.py` (ana depoda).
