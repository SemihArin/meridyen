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

## Kurulum (bir kez)

Klasörü kovana kopyala (zip'i aç), içinde:

```sh
./kur.sh
```

Kendiliğinden yaptığı iki şey:

1. **Cloudflare tüneli.** Uygulama sunucuya internetten, HTTPS ile ulaşmak
   zorunda. Tünel bunu hesap, alan adı, modem ayarı olmadan sağlıyor
   (`cloudflared`'ı kendisi kurar). Kendi adresin varsa: `./kur.sh --adres https://...`
2. **Servis hesabı anahtarı.** Bildirim sunucusu aynı cihazda `../sunucu/`
   klasöründeyse onun anahtarını bulup kullanır. Anahtar gerekiyor çünkü
   sunucu kendi adresini veritabanına (`sistem/medyaSunucusu`) yazıyor;
   uygulama adresi oradan öğreniyor.

Kurulum bitince şunu görmelisin:

```
  dış adres : https://xxxx-yyyy.trycloudflare.com
  depo      : 0 dosya, 0.0 MB; boş yer 51234 MB
  internetten ulaşılıyor ✓
```

Termux'ta (Android) bildirim sunucusundaki gibi: Termux'un pil kısıtlaması
kapalı olmalı, Termux:Boot bir kez açılmış olmalı (telefon açılınca hem
sunucu hem tünel kendiliğinden başlar).

## Nasıl çalışıyor

- Uygulama yeni bir medya gönderirken `sistem/medyaSunucusu`'na bakıyor.
  Adres varsa ve sunucu son 12 dakikada nabız yazmışsa dosyayı oraya
  yüklüyor; **yoksa ya da yükleme olmazsa eskisi gibi Firebase'e** yazıyor.
  Gönderen hiçbir fark görmüyor.
- Mesajın medya kaydında **adres değil, yalnız dosya kimliği** duruyor. Tünel
  her yeniden açılışta yeni adres alıyor; sunucu yeni adresi 15 sn içinde
  veritabanına yazıyor, eski medyalar da yeni adresten açılıyor.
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
| Tünel günlüğü     | `journalctl -u meridyen-medya-tunel -f` | `tail -f tunel.log`                 |
| Yeniden başlat    | `./kur.sh`                              | `./kur.sh`                          |
| Durdur / kaldır   | `./kur.sh --kaldir`                     | `./kur.sh --kaldir`                 |
| Durum             | `curl localhost:8090/saglik`            | aynı                                |

`./kur.sh` her zaman yeniden çalıştırılabilir; ayarlar ve dosyalar silinmez.

## Ayarlar (`.env`)

| Ayar                         | Varsayılan          | Anlamı                                          |
|------------------------------|---------------------|-------------------------------------------------|
| `MEDYA_DEPO`                 | `./depo`            | dosyaların klasörü (`./kur.sh --depo YOL`)       |
| `MEDYA_GENEL_ADRES`          | (tünel bulur)       | kendi HTTPS adresin varsa (`./kur.sh --adres`)   |
| `MEDYA_EN_BUYUK_MB`          | `2048`              | tek dosya sınırı                                 |
| `MEDYA_MIN_BOS_MB`           | `1024`              | disk bu kadar boş kalsın; altında yükleme reddedilir |
| `MEDYA_YARIM_OMUR_SAAT`      | `48`                | bitmeyen yüklemeler bu kadar sonra silinir      |
| `PORT`                       | `8090`              | yerel port                                       |

Dosyalar `depo/d/<ilk iki harf>/<kimlik>` olarak, yanında `.json` üstverisiyle
duruyor. **Yedek almak = `depo/` klasörünü kopyalamak.**

## Bilinmesi gerekenler

- **Cihaz kapalıysa** sunucudaki medya o sürede açılmaz (mesajlar açılır).
  Yeni medya o sürede Firebase'e gider.
- **Cloudflare hızlı tüneli** ücretsiz ve hesapsız ama Cloudflare bunun için
  çalışma süresi garantisi vermiyor. Kalıcı bir çözüm istenirse: kendi alan
  adınla adlandırılmış bir Cloudflare tüneli ya da ters vekil kur,
  `./kur.sh --adres https://medya.senin-alanin.com` ile ver.
- **Sunucu kapalıyken silinen** mesajın dosyası sunucuda kalır (kaydı
  silindiği için kimse ulaşamaz). Yer açmak gerekirse `depo/` içinden
  eski dosyalar silinebilir.

## Sınamalar

```sh
python3 sinama/test_medya.py     # sunucu: 85 sınama (gerçek süreç, sahte Google anahtarı)
python3 sinama/test_kur.py       # kurulum: Linux + Termux benzetimi, sahte cloudflared
```

Uygulamanın istemci kodu da gerçek sunucuya karşı sınanıyor:
`scripts/test_medya_istemci.py` (ana depoda).
