# Meridyen bildirim sunucusu (Python)

Uygulama **tamamen kapalıyken** (görev listesinden atılmış, hiç açılmamış ya da
telefon uykuda) gelen mesaj ve çağrılar için bildirim üretebilecek tek yol
Google'ın push altyapısıdır: sayfada çalışan hiçbir kod kalmaz. Bu sunucu o
boşluğu kapatıyor. 7/24 açık duran bir makinede (Android'de Termux, Raspberry
Pi, eski bir bilgisayar, VPS) çalışmak üzere yazıldı. Tek bağımlılığı `requests`;
hiçbir şey derlenmiyor.

**Ne yapıyor:** veritabanındaki `bildirimKuyrugu` düğümünü izliyor. Biri mesaj
gönderdiğinde ya da aradığında istemci oraya bir kayıt bırakıyor; sunucu kaydı
yakalayıp hedefin **bütün cihazlarına** (Android APK + web tarayıcısı) FCM
push'u gönderiyor, sonra kaydı siliyor.

**Meridyen YZ de bu sunucunun içinde.** `.env`'e `YZ_ANAHTAR` (Gemini API
anahtarı) yazılırsa aynı süreç yapay zekâyı da çalıştırıyor; ayrı bir sunucu,
ayrı bir kurulum yok. Ayrıntı: [Meridyen YZ](#meridyen-yz).

> Eski Node.js sunucusu (`index.js`) kaldırıldı. Bir yerde hâlâ çalışıyorsa
> **kapat**: kayıt sahiplenmeyi bilmiyor, ikisi birlikte çalışırsa alıcılar çift
> bildirim alır. Python sunucusu bunu fark edip günlüğe ve uygulamanın
> tanısına yazıyor.

---

## Kurulum

Gereken: Python 3.9+ (Raspberry Pi OS ve güncel Linux'larda hazır; Termux'ta
`pkg install python`) ve Firebase
servis hesabı anahtarı.

**1. Anahtarı indir.** Firebase konsolu → ⚙ Proje ayarları → **Servis hesapları**
→ *Yeni özel anahtar oluştur*. Bir JSON dosyası iner.

> Bu dosya projenin tamamına yetki verir. Kimseyle paylaşma; depoya girmez
> (`.gitignore`'da).

**2. Klasörü makineye koy ve kur.sh'ı çalıştır:**

```bash
tar xzf meridyen-bildirim-sunucusu.tar.gz
cd sunucu
./kur.sh --anahtar ~/Downloads/meridyen-830fb-xxxxxxxx.json
```

`--anahtar` vermezsen yolunu sorar. Kurulum betiği sırayla:

1. Python'u ve `venv` modülünü denetler (Debian'da eksikse `python3-venv`'i
   kurmayı önerir),
2. `venv/` oluşturup bağımlılığı kurar (yalnız `requests`; derlenen paket yok),
3. anahtarı `servis-hesabi.json` olarak yerleştirir ve `.env`'i yazar (ikisi de
   yalnız sana okunur, izin 600),
4. **bildirim göndermeden** kurulumu denetler: anahtar geçerli mi, veritabanı
   okunuyor mu, FCM gönderme izni var mı — sorun varsa nerede olduğunu söyleyip
   durur,
5. pm2'de eski Node sunucusu kayıtlıysa durdurmayı önerir,
6. sunucuyu kalıcı başlatır — Linux'ta açılışta başlayan bir **systemd
   hizmeti**, Termux'ta arka plan çalıştırıcısı + Termux:Boot (aşağıda) —
   başlatır ve çalıştığını sağlık ucundan doğrular.

Yeniden çalıştırmak güvenli: bağımlılıkları günceller, `.env`'deki ayarlarına
dokunmaz. Güncelleme için yeni dosyaları üstüne açıp `./kur.sh`'ı yeniden
çalıştırman yeterli.

| Komut | Ne yapar |
|---|---|
| `./kur.sh --hizmet-yok` | hizmet kurmadan yalnız ortamı hazırlar |
| `./kur.sh --hizmet-dosyasi` | doldurulmuş hizmet tanımını gösterir |
| `./kur.sh --kaldir` | hizmeti durdurup kaldırır (ayarlar ve venv kalır) |
| `journalctl -u meridyen-bildirim -f` | sunucunun günlüğü |
| `sudo systemctl restart meridyen-bildirim` | yeniden başlat |
| `venv/bin/python dene.py --kontrol` | kurulumu yeniden denetle |
| `venv/bin/python dene.py <uid> "merhaba"` | deneme bildirimi gönder |
| `venv/bin/python dene.py --cihazlar <uid>` | kullanıcının kayıtlı cihazları |

Uid'yi Firebase konsolu → Authentication listesinden alabilirsin.

### Ayarlar: `.env`

Sunucu ve `dene.py`, yanlarındaki `.env` dosyasını **kendileri okuyor** (paket
gerekmiyor, `set -a` gerekmiyor). Ortamda zaten tanımlı bir değişken dosyadakini
ezer. Kullanılabilen ayarlar `ornek.env`'de. Elle çalıştırmak için:

```bash
venv/bin/python sunucu.py
```

systemd olmayan (ve Termux olmayan) bir makinede kur.sh hizmet adımını atlayıp
elle başlatma komutunu yazar.

### Android telefonda (Termux)

1. Termux'u **F-Droid**'den kur (Play Store sürümü eski ve güncellenmiyor).
   Telefonun açılınca sunucuyu kendiliğinden başlatması için F-Droid'den
   **Termux:Boot**'u da kur ve bir kez aç.
2. Termux'ta:
   ```bash
   pkg install python
   termux-setup-storage          # telefonun İndirilenler klasörüne erişim
   tar xzf ~/storage/downloads/meridyen-bildirim-sunucusu.tar.gz -C ~
   cd ~/sunucu
   ./kur.sh --anahtar ~/storage/downloads/meridyen-830fb-xxxxxxxx.json
   ```
3. Telefonda **Ayarlar → Uygulamalar → Termux → Pil → "Kısıtlama yok"**. Bu
   yapılmazsa Android ekran kapanınca Termux'u uyutur ya da öldürür ve
   bildirimler kesilir.

kur.sh Termux'ta systemd yerine `calistir.sh`'ı arka planda başlatıyor:
sunucuyu çalıştırıyor, çökerse 5 sn sonra yeniden başlatıyor ve uyanık tutma
kilidini (`termux-wake-lock`) alıyor. Telefon açılınca Termux:Boot aynı
çalıştırıcıyı başlatıyor. Günlük `sunucu.log`'da (`tail -f sunucu.log`).

> Android 12+ bazı telefonlarda arka plan süreçlerini yine de öldürebiliyor
> ("[Process completed (signal 9)]"). Görürsen Termux'u bildirimdeki
> "Acquire wakelock" ile kilitle; sürerse bilgisayardan bir kez
> `adb shell "device_config put activity_manager max_phantom_processes 2147483647"`.

---

## Çalıştığını doğrula

- **Uygulamada:** Ayarlar → Bildirimler tanısı "bildirim sunucusu: çalışıyor,
  son nabız 30 sn önce" demeli. Sunucu her dakika veritabanına nabız yazıyor;
  durursa birkaç dakika içinde "DURMUŞ" görünür.
- **Sunucuda:** `curl localhost:8080` çalışma süresini, sayaçları, akışın bağlı
  olup olmadığını ve varsa kurulum hatasını gösterir (sorun varsa HTTP 503).
- `venv/bin/python dene.py --durum` nabzı veritabanından okur.

---

## Sağlamlık: nelere karşı korunuyor

| Durum | Ne oluyor |
|---|---|
| İnternet kesildi / modem yeniden başladı | Her istekte zaman aşımı var. Olay akışı koparsa artan beklemeyle yeniden bağlanıyor; bağlanınca kuyruğu baştan okuyor, arada kalan kayıt kaybolmuyor. Akıştan bağımsız olarak kuyruk 30 sn'de bir ayrıca taranıyor. |
| Bağlantı "yarı açık" kaldı (veri gelmiyor ama kopmadı da) | Veritabanı 30 sn'de bir canlılık olayı yolluyor; 90 sn hiçbir şey gelmezse bağlantı ölü sayılıp yeniden kuruluyor. |
| Sunucu bir yerde takıldı | Bekçi iş parçacığı ana döngü 3 dk ilerlemezse süreci bitiriyor; systemd (Termux'ta `calistir.sh`) yeniden başlatıyor. |
| Sunucu gönderirken çöktü (elektrik gitti) | Kayıt silinmeden önce gönderiliyor; yeniden başlayınca kayıt tekrar işleniyor. Telefon aynı mesajı anahtarından (`mid`) tanıyıp **ikinci kez göstermiyor**. |
| Yanlışlıkla iki sunucu çalışıyor | Her kayıt göndermeden önce bir **kira** ile sahipleniliyor (koşullu yazma). İki sunucu aynı kaydı gördüğünde yalnız biri gönderiyor; öbürü yedek gibi bekliyor. |
| FCM geçici hata verdi | Yalnız **başarısız olan cihaza** artan beklemeyle (2, 4, 8, 16 sn) en çok 5 kez yeniden deneniyor. Başarılı cihazlara ikinci kez gitmiyor. Kalan cihazlar kayda yazılıyor: sunucu bu arada çökerse kaldığı yerden devam ediyor. |
| Sunucu saatlerce kapalı kaldı | 30 dk'dan eski mesajlar, 60 sn'den eski **çağrılar** gönderilmeden atılıyor: biten bir aramanın zili çalmıyor. Yaş, bu makinenin saatiyle değil ölçülmüş **sunucu saatiyle** hesaplanıyor. |
| Telefonda hesap değiştirildi | Aynı belirteç yeni hesapta daha yeni kayıtlıysa eski hesabın mesajları o telefona **gönderilmiyor**, eski kayıt siliniyor (eskiden telefon iki hesabın bildirimini birden alıyordu). |
| Aynı telefon iki kez kayıtlı | Aynı belirtece tek push. |
| Servis hesabı yanlış projenin | Cihaz kayıtlarına **dokunulmuyor** (silseydik tek yanlış anahtar bütün kayıtları uçururdu); günlüğe büyük uyarı, uygulamada "KURULUM HATASI". |
| Bozuk/kötü niyetli istemci kuyruğu dolduruyor | Gönderen başına hız sınırı: 30'luk patlama, sonra saniyede bir. |

---

## Çift bildirime karşı uçtan uca

Bir mesajın bildirimi iki yoldan gelebiliyor: alıcının **kendi uygulaması**
(arka planda canlıyken veritabanı dinleyicisi) ve bu **sunucunun push'u**.

- **APK:** iki yol da mesajın anahtarını (`mid`) taşıyor; telefon bir anahtarı
  bir kez gösteriyor (`MeridyenBildirimler`, 48 saatlik görülenler listesi).
  Sohbet açılıp bildirim silindikten sonra geç gelen bir kopya da tanınıyor.
- **Web:** iki yol aynı etiketi (`meridyen-<gönderen>`) kullanıyor; tarayıcı
  aynı etiketli bildirimi yenisiyle değiştiriyor, ikinci bir bildirim çıkmıyor.
- **Çağrı:** iki yol aynı çağrı bildirimine yazıyor ve zil bir kez çalıyor;
  uygulama kapalıyken arayan vazgeçerse çağrı bildirimi 60 sn sonra kalkıyor.

---

## Gizlilik

Bildirimde mesaj metninin görünüp görünmeyeceği **cihaz başına** ayarlanıyor
(uygulamada Ayarlar > bildirimde içerik). Kapalıysa metin sunucudan **hiç
çıkmıyor**: o cihaza yalnız "Yeni bir mesajın var." gidiyor. Çağrılarda arayanın
adı gönderiliyor, metin yine ayara tabi.

---

## Meridyen YZ

**Açmak:** kontrol sayfasında **API anahtar havuzu**na bir Gemini API anahtarı ekle
(anahtar: <https://aistudio.google.com/apikey>); yeniden başlatma gerekmez. `.env`'e
`YZ_ANAHTAR=` yazmak da hâlâ çalışır (havuzun bir üyesi olur). İlk açılışta
`@meridyen` hesabını kendisi açıyor (`profil/<uid>` bot:true, `kullaniciAdlari/meridyen`).
Uygulamada **Kişi ekle → meridyen** ile sohbet başlıyor; Ayarlar'daki
"Meridyen ne hatırlıyor?" satırı da hesap açılınca görünüyor. Anahtar yoksa
sunucu bildirimleri göndermeye devam ediyor, YZ "anahtar bekliyor" durumunda
kalıyor; `YZ_KAPALI=1` YZ'yi tamamen kapatır.

### Gemini API uyumu (belgeler, Aralık 2026)

Kaynaklar: aistudio.google.com/docs/models, /docs/deprecations, /docs/api-key,
/docs/api-errors, /docs/rate-limits, /api-reference/generate-content.

- **Modeller:** varsayılan `gemini-3.8-flash` (en yeni kararlı Flash). `gemini-2.5-flash`
  ve `gemini-2.5-pro` 1 Aralık 2026'da kapandı, `gemini-2.0-flash` Haziran'da. Ayarlarda
  ya da `.env`'de kapanmış bir model kalmışsa sunucu belgedeki karşılığına kendiliğinden
  geçer (günlüğe yazar); kontrol sayfası kapanmış adı kabul etmez, yerine ne
  kullanılacağını söyler.
- **İstek gövdesi:** `generateContent` (belge: "legacy" ama "fully supported"; yeni
  projeler için Interactions API öneriliyor — geçiş şimdilik gerekmiyor).
  `temperature` Gemini 3.6+ ve 4'te yok sayılıyor ve ileride 400 dönecek: yalnız 1.x/2.x
  modellere gönderilir. Gemini 3+ için `thinkingConfig.thinkingLevel: LOW` (eski
  modellerde hata verdiği için gönderilmez; bir model reddederse o model için kendiliğinden
  bırakılır). Düşünme çıktı sınırını doldurup yanıt boş dönerse (`MAX_TOKENS`) sınır
  büyütülüp bir kez daha denenir. Düşünce parçaları yanıta katılmaz.
- **Anahtar:** `x-goog-api-key` başlığıyla (belgedeki yöntem). 28 Mayıs 2026'dan beri
  yeni anahtarlar "auth key" (`AQ.…`). Kısıtlanmamış eski standart anahtarlar (`AIza…`)
  reddediliyor: AI Studio'da "Restrict to Gemini API only" ya da yeni anahtar.
- **Yeniden deneme:** üstel geri çekilme + rastgele bekleme (jitter); 400/402/403 yeniden
  denenmez.

### API anahtar havuzu

Birden çok Gemini anahtarı bir arada; hepsi kontrol sayfasından yönetiliyor
(ekle — birden çoğunu yapıştırabilirsin —, sına, kapat/aç, adlandır, sil).

- **Dağıtım:** her istek en uzun süredir kullanılmayan hazır anahtara gider; yük
  eşit yayılır (ücretsiz katmanın kotası anahtar başına).
- **Geçiş:** bir anahtar kotaya takılınca (429) aynı istek hemen sıradakiyle
  denenir; kullanıcı beklemez.
- **Dinlenme:** kotalı anahtar Google'ın söylediği süre kadar (yoksa 1 → 2 → 4 dk …
  en çok 1 sa) dinlenir; günlük kota dolduysa 1 saatten 12 saate kadar.
- **Model yoğun (503 "high demand"):** anahtarın değil Google'ın modelinin sorunu; başka
  anahtar da aynı cevabı alır. İstek hemen **yedek modele** gider (varsayılan zincir:
  `gemini-3.8-flash` → `gemini-3.6-flash` → `gemini-3.5-flash-lite` →
  `gemini-3.1-flash-lite`; sayfadan değişir). 500 INTERNAL için de aynısı (belge
  "modeli değiştir" diyor). Yoğun model 30 sn → 60 sn … en çok
  5 dk atlanır, sonra yeniden denenir. Var olmayan model adı (404) 1 saat atlanır.
  Bütün modeller yoğunsa YZ "şu an toparlayamıyorum" der.
- **Kota model başına ve PROJE başına — anahtar başına değil** (belge: "Rate limits are
  applied per project, not per API key"). Aynı Google Cloud projesinden eklenen
  anahtarlar kotayı paylaşır; havuz ancak **farklı projelerin** anahtarlarıyla kapasite
  katar. Flash'ta kotası dolan anahtar flash-lite'ta çalışmaya devam eder ("yedekte
  hazır"). Günlük kota (RPD) Pasifik saatiyle gece yarısı sıfırlanır; günlük kotası
  dolan anahtar tam o ana kadar dinlenir.
- **402** (ön ödemeli kredi bitti) ve **400 FAILED_PRECONDITION** (bölgede ücretsiz
  katman yok / faturalandırma gerekli) yeniden denenmez; anahtar devre dışı kalır,
  kartta sebebi yazar.
- **Sına** sonucu ayırt edicidir: "çalışıyor (şu modelle)", "anahtar reddedilmedi ama
  Google yoğun/kota dolu" ya da "anahtar reddedildi".
- **Geçersiz** (API key not valid / yetkisiz) anahtar devre dışı kalır; yarım saatte
  bir kendiliğinden yeniden sınanır, düzelirse havuza döner. "Sına" ile hemen.
- **Kalıcı:** anahtarlar ve durumları `yapay/ayar/anahtarlar`'da (kurallar bu düğümü
  uygulamaya tamamen kapatıyor; yalnız sunucu okur). Kovan'a yeniden yüklemede
  kaybolmaz. Model ve kişi başı saatlik sınır da sayfadan (`yapay/ayar`).
- **Anahtar biçimi:** yeni Gemini anahtarları `AQ.Ab8…` (noktalı, uzun), eskileri
  `AIza…`; ikisi de kabul. Yeni biçimde önce `x-goog-api-key` başlığı denenir; Google
  "yetkisiz" derse aynı istek `Authorization: Bearer` ile tekrarlanır ve işleyen yol
  anahtar için saklanır (kartta "Bearer ile" yazar). `AIza…` hep başlıkla gider.
- **Gizlilik:** tam anahtar ne kontrol sayfasına ne günlüğe gider; yalnız maskeli
  hâli (`AQ.A…x9Qk`). Anahtarı sayfaya HTTPS üzerinden gir (Kovan linki HTTPS).
- Hiç anahtar kalmazsa ya da hepsi kotadaysa YZ "şu an toparlayamıyorum" der;
  sessiz kalmaz. Kontrol sayfası en erken hangisinin açılacağını gösterir.

**Nasıl çalışıyor:** istemci her mesajda olduğu gibi `bildirimKuyrugu`na bir
kayıt bırakıyor. Hedef YZ'nin hesabıysa kayıt FCM'e değil YZ'ye gidiyor: son
30 mesaj okunuyor, Gemini'den yanıt alınıyor, yanıt sohbete yazılıyor ve karşı
tarafa **normal bir mesaj bildirimi** düşüyor (aynı kuyruk, aynı FCM yolu).
Akışta bir gönderide ya da yorumda `@meridyen` etiketlenince YZ gönderiye yorum
olarak yanıt veriyor; etiketleyene "Meridyen sana yanıt verdi" bildirimi gidiyor.

| Veritabanı | Ne |
|---|---|
| `yapay/hafiza/<uid>` | kişi hakkında kalıcı notlar (kullanıcı uygulamadan görüp silebiliyor) |
| `yapay/kisi/<uid>` | kişi modeli: özet + ona karşı üslup (yönetici panelinde) |
| `yapay/benlik` | YZ'nin kendi yazdığı kimlik metni (12 saatte bir yeniden), mutlak kurallar |
| `yapay/islenen` | "bu mesaj yanıtlandı" işaretleri (7 gün saklanır) |
| `yapay/gunluk` | yalnız tür / kişi / süre; içerik YOK (son 300) |
| `yapay/nabiz` | YZ'nin durumu, sayaçlar, son hata |

**Sohbet komutları:**
- `kural: <cümle>` — yalnız **yönetici** hesabından: mutlak kural olur, her yanıtta
  uygulanır. Yönetici panelinden kaldırılabilir.
- `/unut` — YZ o kişi hakkındaki bütün notlarını ve kişi modelini siler.

**Sağlamlık:**
- Kullanıcı art arda birkaç mesaj atarsa sonuncusuna **tek** yanıt. YZ bir mesajı
  yanıtlarken yeni mesaj gelirse o da ayrıca yanıtlanıyor (her yanıt hangi
  mesaja verildiğini `yzYanit` alanında taşıyor).
- Her mesaj `yapay/islenen` üzerinde kira ile sahipleniliyor; yanıt, notlar,
  kişi listesi, okundu, push ve "işlendi" işareti TEK bir çok yollu yazımla
  gidiyor. İki sunucu birlikte çalışsa da, sunucu yarıda ölse de ikinci yanıt
  çıkmıyor.
- Gemini geçici hata verirse (429/5xx/ağ) iki kez daha deneniyor; olmazsa ya da
  anahtar geçersizse kullanıcıya "şu an toparlayamıyorum" yazılıyor, sessiz kalmıyor.
- Kişi başına saatte 40 yanıt (`YZ_SAATLIK_SINIR`).
- `meridyen` kullanıcı adı gerçek bir kişiye aitse YZ o hesaba dokunmadan
  kapanıyor (`YZ_KULLANICI` ile başka ad seçilir); bildirimler çalışmaya devam ediyor.

**Gizlilik:** YZ yalnız **kendisiyle** olan sohbetleri ve etiketlendiği
gönderileri görüyor; bu metinler yanıt üretmek için Google'ın Gemini
API'sine gidiyor. Başka sohbetlere bakmıyor. Hassas bilgileri (sağlık, parola,
adres, para) not almaması söyleniyor.

**Yapmadığı:** YZ aranamaz (çağrı kaydı sessizce atılıyor); görsel, ses ve
dosyaların içeriğini görmüyor ("bir görsel gönderdi" diye anlıyor).

---

## Kontrol sayfası

Sağlık ucunun portunda **`/kontrol`** adresinde bir yönetim sayfası var
(Termux/Pi'de `http://localhost:8080/kontrol`, barındırma platformunda
sunucunun adresi + `/kontrol`). Açmak için `.env`'e en az 10 harfli bir parola:

```
KONTROL_PAROLA=uzun-ve-tahmin-edilmez-bir-parola
```

Sayfada:
- **Sunucu:** çalışıyor mu, sürüm, çalışma süresi, kuyruk akışı, kuyrukta bekleyen,
  sayaçlar (gönderilen, başarısız, ölü belirteç…); başka bir sunucu çakışıyorsa ya da
  FCM kurulum hatası varsa kırmızı uyarı.
- **Meridyen YZ:** açık / molada / kapalı, model, sayaçlar, son hata; **Duraklat /
  Sürdür** (yeniden başlatmada da kalır; moladayken YZ "kısa bir moladayım" der,
  Gemini'ye gidilmez); **modeli sına** (bir soru sor, yanıtı ve süresini gör —
  veritabanına bir şey yazmaz); kimlik metni ve **mutlak kurallar** (ekle/kaldır);
  "kimliğini şimdi yeniden yazsın".
- **Deneme bildirimi:** bir kişi seç, bütün cihazlarına hemen bildirim gönder; cihaz
  cihaz sonucu görünür.
- **Günlük:** sunucunun son 400 satırı canlı (uyarı/hata süzgeci).

Güvenlik: parola yoksa sayfa kapalı (veri vermiyor). Oturum çerezi HttpOnly +
SameSite=Strict, 12 saat, parolaya bağlı (parola değişince herkes düşer).
Değiştiren her istek özel başlık istiyor (başka siteden tetiklenemez). Yanlış
parola: adres başına 10 dakikada 8 deneme. Sıkı CSP; satır içi betik yok. `/`
sağlık ucu (JSON) olduğu gibi duruyor.

---

## Web bildirimleri için ek şart

1. `www/firebase-messaging-sw.js` sitenin **kök dizininde** yayında olmalı.
2. Site **HTTPS** olmalı (web push'un şartı).

---

## Zamanlanmış görevle (sürekli açık makine yoksa)

`MERIDYEN_TEK_SEFER=1` ile kuyruğu boşaltıp çıkar. Anlık olmaz; cron ile dakikada
bir çağrılabilir:

```
* * * * * cd /yol/sunucu && MERIDYEN_TEK_SEFER=1 PORT=0 MERIDYEN_SERVIS_HESABI_DOSYASI=/yol/servis-hesabi.json venv/bin/python sunucu.py
```

---

## Sınama

```bash
python3 sinama/test_mantik.py          # saf mantık, ağ yok
venv/bin/python sinama/test_erisim.py  # saf Python RSA/JWT imzası OpenSSL'e karşı
python3 sinama/test_kur.py             # kur.sh (Linux ve Termux yolu) geçici kopyada
venv/bin/python sinama/test_uctan_uca.py   # gerçek sunucu süreçleri + veritabanı emülatörü
python3 sinama/test_yz.py              # YZ saf mantığı + Gemini istemcisi (sahte sunucuya karşı)
venv/bin/python sinama/test_yz_uctan_uca.py  # YZ: gerçek sunucu + emülatör + sahte Gemini/FCM
venv/bin/python sinama/test_kontrol_uctan_uca.py  # kontrol sayfası: giriş, CSRF, eylemler
python3 sinama/test_havuz.py           # anahtar havuzu: dağıtım, geçiş, dinlenme, kalıcılık, yarış
venv/bin/python sinama/test_havuz_uctan_uca.py   # havuz: anahtarsız başla, sayfadan ekle, YZ açılsın
```

Uçtan uca sınama (Java ve firebase-tools gerekir) gerçek `sunucu.py`
süreçlerini Realtime Database emülatörüne bağlıyor; FCM'in yerinde sahte bir
HTTP sunucusu var. Ölçülenler: iki sunucu aynı anda çalışırken 40 kaydın her
birinin her cihaza **tam bir kez** gitmesi; sunucu yeniden denemenin ortasında
`kill -9` ile öldürülüp yeniden başlatılınca başarılı cihaza ikinci kez
gitmemesi; veritabanı bağlantısı kopup geri gelince yeni kaydın işlenmesi;
bayat çağrı, hesap değişimi, kurulum hatası, hız sınırı ve tek sefer kipi.
