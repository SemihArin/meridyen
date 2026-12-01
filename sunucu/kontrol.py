"""Meridyen sunucusu — KONTROL SAYFASI.

Sunucunun sağlık ucunun açıldığı portta `/kontrol` adresinde bir yönetim
sayfası: sunucu ve YZ'nin durumu, sayaçlar, canlı günlük, deneme bildirimi,
YZ'yi duraklatma/sürdürme, modeli sınama, kimlik metni ve mutlak kurallar.
`/` (JSON sağlık ucu) olduğu gibi kalıyor; izleme araçları ve kur.sh ona bakıyor.

GÜVENLİK:
  - Parola `.env`'deki KONTROL_PAROLA (en az 10 harf). Yoksa sayfa KAPALI:
    yalnız nasıl açılacağını söyleyen bir ekran, hiçbir veri yok.
  - Oturum çerezi: HttpOnly, SameSite=Strict, yol /kontrol, 12 saat. İçeriği
    parolaya bağlı HMAC: parola değişince bütün oturumlar düşer.
  - Değiştiren her istek POST + `X-Kontrol: 1` başlığı + JSON gövde: başka
    bir siteden form ya da basit istekle tetiklenemez (CSRF).
  - Yanlış parola: adres başına 10 dakikada 8, toplamda 40 deneme.
  - Sıkı CSP: sayfa yalnız kendi dosyalarını yükler; satır içi betik yok;
    veriler sayfaya yalnız textContent ile yazılır.
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import json
import logging
import threading
import time
from urllib.parse import urlparse

import bildirim as B

OTURUM_SN = 12 * 3600
EN_KISA_PAROLA = 10
GOVDE_SINIRI = 64 * 1024


# ================= GÜNLÜK TAMPONU =================

class GunlukTamponu(logging.Handler):
    """Son N günlük satırı bellekte: barındırma platformunda günlüğe ulaşmak zor."""

    def __init__(self, sinir=400):
        super().__init__(level=logging.INFO)
        self.satirlar = collections.deque(maxlen=sinir)
        self.sira = 0
        self._k = threading.Lock()

    def emit(self, kayit):
        try:
            metin = kayit.getMessage()
        except Exception:
            metin = str(kayit.msg)
        with self._k:
            self.sira += 1
            self.satirlar.append({'n': self.sira, 'ts': int(kayit.created * 1000),
                                  'seviye': kayit.levelname, 'metin': metin[:600]})

    def sonra(self, n=0):
        with self._k:
            return [s for s in self.satirlar if s['n'] > n]


# ================= GİRİŞ SINIRI =================

class GirisSiniri:
    def __init__(self, kisi=8, toplam=40, pencere=600.0):
        self.kisi, self.toplam, self.pencere = kisi, toplam, pencere
        self._h = collections.defaultdict(collections.deque)
        self._hepsi = collections.deque()
        self._k = threading.Lock()

    def _temizle(self, q, simdi):
        while q and simdi - q[0] > self.pencere:
            q.popleft()

    def engelli_mi(self, adres, simdi):
        with self._k:
            q = self._h[adres]
            self._temizle(q, simdi)
            self._temizle(self._hepsi, simdi)
            return len(q) >= self.kisi or len(self._hepsi) >= self.toplam

    def yanlis(self, adres, simdi):
        with self._k:
            self._h[adres].append(simdi)
            self._hepsi.append(simdi)
            if len(self._h) > 2000:
                self._h = collections.defaultdict(collections.deque,
                                                  {a: q for a, q in self._h.items() if q})


# ================= KONTROL =================

class Kontrol:
    def __init__(self, sunucu, parola: str, tampon: GunlukTamponu, saat=time.time):
        self.s = sunucu
        self.parola = parola or ''
        self.tampon = tampon
        self.saat = saat
        self.sinir = GirisSiniri()
        self._anahtar = hashlib.sha256(('meridyen-kontrol|' + self.parola).encode('utf-8')).digest()

    @property
    def acik(self):
        return len(self.parola) >= EN_KISA_PAROLA

    # ---- oturum ----

    def belirtec_ver(self):
        bitis = int(self.saat()) + OTURUM_SN
        imza = hmac.new(self._anahtar, str(bitis).encode(), hashlib.sha256).hexdigest()
        return '%d.%s' % (bitis, imza)

    def belirtec_gecerli(self, belirtec):
        try:
            bitis_s, imza = (belirtec or '').split('.', 1)
            bitis = int(bitis_s)
        except ValueError:
            return False
        dogru = hmac.new(self._anahtar, str(bitis).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(dogru, imza) and bitis > self.saat()

    @staticmethod
    def _cerez(basliklar):
        for parca in (basliklar.get('Cookie') or '').split(';'):
            ad, _, deger = parca.strip().partition('=')
            if ad == 'kontrol':
                return deger
        return ''

    @staticmethod
    def _adres(istek):
        ileri = istek.headers.get('X-Forwarded-For')
        return (ileri.split(',')[0].strip() if ileri else istek.client_address[0]) or '?'

    # ---- HTTP ----

    def isle(self, istek, yontem):
        """BaseHTTPRequestHandler'dan gelen /kontrol… isteği. (kod, başlıklar, gövde)"""
        yol = urlparse(istek.path).path.rstrip('/') or '/'
        if yontem == 'GET' and yol == '/kontrol':
            return self._dosya(SAYFA, 'text/html; charset=utf-8')
        if yontem == 'GET' and yol == '/kontrol/kontrol.css':
            return self._dosya(CSS, 'text/css; charset=utf-8')
        if yontem == 'GET' and yol == '/kontrol/kontrol.js':
            return self._dosya(JS, 'application/javascript; charset=utf-8')
        if not self.acik:
            return self._json(503, {'hata': 'kapali'})
        if yontem == 'POST' and yol == '/kontrol/giris':
            return self._giris(istek)
        oturum = self.belirtec_gecerli(self._cerez(istek.headers))
        if yontem == 'POST' and yol == '/kontrol/cikis':
            return self._json(200, {'tamam': True}, cerez=self._cerez_metni(istek, '', 0))
        if not oturum:
            return self._json(401, {'hata': 'oturum yok'})
        if yontem == 'GET' and yol == '/kontrol/veri':
            n = 0
            try:
                n = int((urlparse(istek.path).query.partition('gunluk=')[2] or '0').split('&')[0])
            except ValueError:
                pass
            return self._json(200, self.veri(n))
        if yontem == 'GET' and yol == '/kontrol/yz':
            return self._json(200, self.yz_veri())
        if yontem == 'GET' and yol == '/kontrol/kullanicilar':
            return self._json(200, self.kullanicilar())
        if yontem == 'GET' and yol == '/kontrol/havuz':
            return self._json(200, self.havuz_veri())
        if yontem == 'POST' and yol == '/kontrol/eylem':
            if istek.headers.get('X-Kontrol') != '1':
                return self._json(403, {'hata': 'eksik başlık'})
            govde = self._govde(istek)
            if govde is None:
                return self._json(400, {'hata': 'gövde JSON değil'})
            try:
                return self._json(200, self.eylem(govde))
            except ValueError as e:
                return self._json(400, {'hata': str(e)})
            except Exception as e:
                logging.getLogger('meridyen').warning('kontrol eylemi düştü: %s', e)
                return self._json(500, {'hata': '%s: %s' % (type(e).__name__, str(e)[:200])})
        return self._json(404, {'hata': 'yok'})

    def _govde(self, istek):
        try:
            n = int(istek.headers.get('Content-Length') or 0)
        except ValueError:
            return None
        if n < 0 or n > GOVDE_SINIRI:
            return None
        try:
            v = json.loads(istek.rfile.read(n) or b'{}')
        except ValueError:
            return None
        return v if isinstance(v, dict) else None

    def _giris(self, istek):
        adres, simdi = self._adres(istek), time.monotonic()
        if self.sinir.engelli_mi(adres, simdi):
            return self._json(429, {'hata': 'Çok fazla yanlış deneme. 10 dakika sonra yine dene.'})
        govde = self._govde(istek) or {}
        p = govde.get('parola') if isinstance(govde.get('parola'), str) else ''
        if not hmac.compare_digest(p.encode('utf-8'), self.parola.encode('utf-8')):
            self.sinir.yanlis(adres, simdi)
            logging.getLogger('meridyen').warning('kontrol sayfası: yanlış parola (%s)', adres)
            return self._json(401, {'hata': 'Parola yanlış.'})
        return self._json(200, {'tamam': True}, cerez=self._cerez_metni(istek, self.belirtec_ver(), OTURUM_SN))

    @staticmethod
    def _cerez_metni(istek, deger, sure):
        guvenli = istek.headers.get('X-Forwarded-Proto', '').lower() == 'https'
        return 'kontrol=%s; Path=/kontrol; HttpOnly; SameSite=Strict; Max-Age=%d%s' % (
            deger, sure, '; Secure' if guvenli else '')

    @staticmethod
    def _guvenlik():
        return {
            'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; "
                                       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
                                       "form-action 'self'; frame-ancestors 'none'",
            'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'no-referrer',
            'X-Frame-Options': 'DENY',
            'Cache-Control': 'no-store',
        }

    def _dosya(self, metin, tur):
        b = self._guvenlik()
        b['Content-Type'] = tur
        return 200, b, metin.encode('utf-8')

    def _json(self, kod, veri, cerez=None):
        b = self._guvenlik()
        b['Content-Type'] = 'application/json; charset=utf-8'
        if cerez:
            b['Set-Cookie'] = cerez
        return kod, b, json.dumps(veri, ensure_ascii=False).encode('utf-8')

    # ---- veri ----

    def veri(self, gunluk_sonra=0):
        saglikli, d = self.s.durum()
        d['saglikli'] = saglikli
        d['kuyrukBekleyen'] = self.s.kuyruk_bekleyen
        d['gunluk'] = self.tampon.sonra(gunluk_sonra)
        return d

    def yz_veri(self):
        yz = self.s.yz
        if yz is None:
            return {'acik': False, 'durum': self.s.yz_durum}
        benlik = (self.s.db.oku('yapay/benlik') or {}) if yz.uid else {}
        kurallar = benlik.get('kurallar') if isinstance(benlik.get('kurallar'), dict) else {}
        return {
            'acik': True, 'durum': self.s.yz_durum, 'uid': yz.uid, 'kullanici': yz.ayar.kullanici,
            'ad': yz.ayar.ad, 'model': yz.ayar.model, 'duraklatildi': yz.duraklatildi,
            'sayac': dict(yz.sayac), 'sonHata': yz.son_hata,
            'benlik': {'metin': benlik.get('metin') or '', 'surum': benlik.get('surum'),
                       'guncelleme': benlik.get('guncelleme')},
            'kurallar': [{'anahtar': k, 'kural': (v or {}).get('kural', ''), 'ts': (v or {}).get('ts')}
                         for k, v in sorted(kurallar.items()) if isinstance(v, dict)],
        }

    def havuz_veri(self):
        yz = self.s.yz
        if yz is None:
            return {'acik': False}
        v = yz.model.ozet()
        v.update(acik=True, model=yz.ayar.model, yedekler=list(yz.ayar.yedekler), saatlik=int(yz.ayar.saatlik),
                 yzDurum=self.s.yz_durum)
        return v

    def kullanicilar(self):
        adlar = self.s.db.oku('kullaniciAdlari') or {}
        cihazli = self.s.db.oku('cihazlar', shallow=True) or {}
        yz_uid = self.s.yz.uid if self.s.yz is not None else None
        liste = [{'uid': uid, 'kullanici': ad, 'cihaz': uid in cihazli}
                 for ad, uid in sorted(adlar.items()) if isinstance(uid, str) and uid != yz_uid]
        return {'kullanicilar': liste}

    # ---- eylemler ----

    def eylem(self, g):
        ad = g.get('eylem')
        yz = self.s.yz
        if ad == 'deneme':
            return self.deneme_bildirimi(g.get('uid'), g.get('metin'))
        if ad in ('anahtar-ekle', 'anahtar-sil', 'anahtar-ac', 'anahtar-ad', 'anahtar-sina',
                  'anahtar-sina-hepsi', 'yz-ayar'):
            if yz is None:
                raise ValueError('YZ kapalı (YZ_KAPALI=1)')
            return self.havuz_eylemi(ad, g)
        if ad in ('yz-duraklat', 'yz-surdur', 'yz-sina', 'benlik', 'kural-ekle', 'kural-sil'):
            if yz is None or not yz.uid:
                raise ValueError('YZ açık değil (.env\'de YZ_ANAHTAR yok ya da hesap kurulamadı)')
        if ad == 'yz-duraklat':
            yz.duraklat(True)
            return {'tamam': True, 'duraklatildi': True}
        if ad == 'yz-surdur':
            yz.duraklat(False)
            return {'tamam': True, 'duraklatildi': False}
        if ad == 'yz-sina':
            soru = g.get('soru') if isinstance(g.get('soru'), str) else ''
            return yz.sina(soru.strip() or 'Merhaba! Kendini bir cümleyle tanıtır mısın?')
        if ad == 'benlik':
            return {'tamam': bool(yz.benlik_dusun(zorla=True))}
        if ad == 'kural-ekle':
            yz.kural_ekle(g.get('kural') or '')
            return {'tamam': True}
        if ad == 'kural-sil':
            yz.kural_sil(g.get('anahtar') or '')
            return {'tamam': True}
        raise ValueError('bilinmeyen eylem')

    def havuz_eylemi(self, ad, g):
        yz = self.s.yz
        h = yz.model
        kid = g.get('id') if isinstance(g.get('id'), str) else ''
        if ad == 'anahtar-ekle':
            metin = g.get('anahtarlar') if isinstance(g.get('anahtarlar'), str) else ''
            if not metin.strip():
                raise ValueError('anahtar yapıştır')
            if len(metin) > 20000:
                raise ValueError('çok uzun')
            sonuc = h.ekle(metin, g.get('ad') if isinstance(g.get('ad'), str) else '')
            if g.get('sina'):
                sonuc['sinama'] = {k: h.sina(k) for k in sonuc['eklenen']}
            yz.uyandir.set()            # YZ anahtar bekliyorsa hemen kurulsun
            return sonuc
        if ad == 'anahtar-sil':
            h.sil(kid)
            return {'tamam': True}
        if ad == 'anahtar-ac':
            h.ac(kid, bool(g.get('acik')))
            yz.uyandir.set()
            return {'tamam': True}
        if ad == 'anahtar-ad':
            h.yeniden_adlandir(kid, g.get('ad') if isinstance(g.get('ad'), str) else '')
            return {'tamam': True}
        if ad == 'anahtar-sina':
            return h.sina(kid)
        if ad == 'anahtar-sina-hepsi':
            return {'sinama': {x['id']: h.sina(x['id']) for x in h.ozet()['anahtarlar']}}
        if ad == 'yz-ayar':
            yz.ayar_degistir(model=g.get('model') if g.get('model') not in (None, '') else None,
                             saatlik=g.get('saatlik') if g.get('saatlik') not in (None, '') else None,
                             yedekler=g.get('yedekler') if isinstance(g.get('yedekler'), (str, list)) else None)
            return {'tamam': True, 'model': yz.ayar.model, 'yedekler': list(yz.ayar.yedekler),
                    'saatlik': int(yz.ayar.saatlik)}
        raise ValueError('bilinmeyen eylem')

    def deneme_bildirimi(self, uid, metin):
        if not isinstance(uid, str) or not uid or '/' in uid or len(uid) > 128:
            raise ValueError('kullanıcı seç')
        metin = (metin if isinstance(metin, str) else '').strip()[:180] or 'Deneme bildirimi — her şey çalışıyor.'
        cihazlar = self.s.db.oku('cihazlar/' + uid) or {}
        if not cihazlar:
            return {'gonderilen': 0, 'toplam': 0, 'sonuclar': [],
                    'not': 'Bu kişinin kayıtlı cihazı yok: uygulamayı açıp bildirim izni vermeli.'}
        kayit = {'hedef': uid, 'gonderen': 'DENEME', 'gonderenAd': 'Meridyen', 'tur': 'mesaj',
                 'baslik': 'Meridyen', 'metin': metin, 'mid': 'deneme-%d' % int(time.time() * 1000)}
        isler, _ = B.mesajlari_kur(kayit, cihazlar, 'deneme')
        sonuclar = []
        for anahtar, mesaj in isler:
            tamam, hata = self.s.fcm.gonder(mesaj)
            c = cihazlar.get(anahtar) or {}
            sonuclar.append({'cihaz': anahtar, 'tamam': tamam,
                             'tur': 'web' if c.get('tarayici') else 'telefon',
                             'hata': None if tamam else '%s %s %s' % (hata[0], hata[1], hata[2][:80])})
        logging.getLogger('meridyen').info('kontrol sayfası: deneme bildirimi %s → %d/%d',
                                           uid[:8], sum(1 for x in sonuclar if x['tamam']), len(sonuclar))
        return {'gonderilen': sum(1 for x in sonuclar if x['tamam']), 'toplam': len(sonuclar), 'sonuclar': sonuclar}


# ================= SAYFA =================

SAYFA = """<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<meta name="color-scheme" content="dark">
<title>Meridyen Kontrol</title>
<link rel="stylesheet" href="/kontrol/kontrol.css">
<script src="/kontrol/kontrol.js" defer></script>
</head>
<body>
<header class="ust">
  <div class="marka"><span class="logo">M</span><span>Meridyen <b>Kontrol</b></span></div>
  <span class="rozet" id="genelDurum" hidden></span>
  <button class="dugme hafif" id="cikisBtn" hidden>Çıkış</button>
</header>

<main id="girisEkrani" class="ortala" hidden>
  <form class="kart giris" id="girisFormu" autocomplete="on">
    <h1>Sunucu kontrolü</h1>
    <p class="soluk">Bildirim + YZ sunucusunun yönetim sayfası.</p>
    <label for="parola">Parola</label>
    <input type="password" id="parola" autocomplete="current-password" required>
    <button class="dugme ana" type="submit">Giriş</button>
    <p class="hata" id="girisHata" role="alert"></p>
  </form>
</main>

<main id="kapaliEkrani" class="ortala" hidden>
  <div class="kart giris">
    <h1>Kontrol sayfası kapalı</h1>
    <p class="soluk">Açmak için sunucunun <code>.env</code> dosyasına en az 10 harfli bir parola yaz ve sunucuyu yeniden başlat:</p>
    <pre>KONTROL_PAROLA=uzun-ve-tahmin-edilmez-bir-parola</pre>
  </div>
</main>

<main id="panoEkrani" class="pano" hidden>
  <section class="kart" id="sunucuKart">
    <div class="kart-bas"><h2>Sunucu</h2><span class="soluk kucuk" id="tazelenme"></span></div>
    <div class="uyari-kutu" id="uyarilar" hidden></div>
    <dl class="bilgi" id="sunucuBilgi"></dl>
    <div class="sayaclar" id="sayaclar"></div>
  </section>

  <section class="kart" id="yzKart">
    <div class="kart-bas"><h2>Meridyen YZ</h2><span class="rozet" id="yzRozet"></span></div>
    <div id="yzKapali" class="soluk" hidden>
      YZ kapalı. Açmak için <code>.env</code>'e <code>YZ_ANAHTAR=…</code> (Gemini API anahtarı) yazıp sunucuyu yeniden başlat.
    </div>
    <div id="yzAcik" hidden>
      <dl class="bilgi" id="yzBilgi"></dl>
      <div class="sayaclar" id="yzSayaclar"></div>
      <div class="satir-dugmeler">
        <button class="dugme" id="yzDuraklatBtn"></button>
        <button class="dugme" id="benlikBtn">Kimliğini şimdi yeniden yazsın</button>
      </div>
      <p class="hata" id="yzHata" role="alert"></p>
      <h3>Modeli sına</h3>
      <form class="tek-satir" id="sinaFormu">
        <input id="sinaSoru" placeholder="Bir soru yaz (boşsa: kendini tanıt)" maxlength="1000">
        <button class="dugme" type="submit">Sor</button>
      </form>
      <div class="yanit" id="sinaYanit" hidden></div>
      <h3>Kimliği <span class="soluk kucuk" id="benlikSurum"></span></h3>
      <p class="benlik" id="benlikMetin"></p>
      <h3>Mutlak kurallar</h3>
      <ul class="liste" id="kurallar"></ul>
      <form class="tek-satir" id="kuralFormu">
        <input id="kuralMetin" placeholder="Yeni kural (her yanıtta uygulanır)" maxlength="300">
        <button class="dugme" type="submit">Ekle</button>
      </form>
    </div>
  </section>

  <section class="kart genis" id="havuzKart">
    <div class="kart-bas"><h2>API anahtar havuzu</h2><span class="rozet" id="havuzRozet"></span></div>
    <p class="soluk kucuk">Her istek en uzun süredir kullanılmayan hazır anahtara gider; biri kotaya
      takılınca aynı istek hemen sıradakiyle denenir, takılan anahtar dinlenmeye alınır.
      Model yoğunsa (Google 503/500) istek yedek modele gider.
      <b>Kota Google Cloud projesi başına sayılır, anahtar başına değil:</b> aynı projeden
      birden çok anahtar kapasite katmaz; farklı projelerin anahtarlarını ekle.
      Geçersiz anahtar devre dışı kalır; “Sına” başarılı olunca geri gelir.</p>
    <div class="havuz-sayim" id="havuzSayim"></div>
    <div class="modeller" id="modelSerit" aria-label="Model zinciri"></div>
    <ul class="anahtarlar" id="anahtarListe"></ul>
    <div class="havuz-alt">
      <form class="dikey" id="anahtarFormu" autocomplete="off">
        <h3>Anahtar ekle</h3>
        <label for="anahtarMetin">Gemini API anahtar(lar)ı — her satıra bir tane (AQ.… ya da AIza…)</label>
        <textarea id="anahtarMetin" rows="3" spellcheck="false" autocapitalize="off" autocomplete="off"
          placeholder="AQ.Ab8…"></textarea>
        <label for="anahtarAd">Ad (isteğe bağlı, ör. “ikinci hesap”)</label>
        <input id="anahtarAd" maxlength="60">
        <label class="secim"><input type="checkbox" id="anahtarSina" checked> eklerken sına</label>
        <div class="satir-dugmeler sifir">
          <button class="dugme ana" type="submit">Ekle</button>
          <button class="dugme" type="button" id="hepsiniSinaBtn">Hepsini sına</button>
        </div>
        <p class="kucuk" id="anahtarSonuc" role="status"></p>
      </form>
      <form class="dikey" id="yzAyarFormu">
        <h3>Model ve sınır</h3>
        <label for="ayarModel">Model</label>
        <input id="ayarModel" list="modelListe" maxlength="64" spellcheck="false" autocapitalize="off">
        <datalist id="modelListe">
          <option value="gemini-3.8-flash"></option><option value="gemini-3.6-flash"></option>
          <option value="gemini-3.5-flash-lite"></option><option value="gemini-3.1-flash-lite"></option>
          <option value="gemini-flash-latest"></option><option value="gemini-3.1-pro-preview"></option>
        </datalist>
        <label for="ayarYedek">Yedek modeller — birincil yoğun ya da kotasızsa sırayla (virgülle)</label>
        <input id="ayarYedek" list="modelListe" maxlength="300" spellcheck="false" autocapitalize="off"
          placeholder="gemini-3.6-flash, gemini-3.5-flash-lite, gemini-3.1-flash-lite">
        <label for="ayarSaatlik">Kişi başına saatte en çok yanıt</label>
        <input id="ayarSaatlik" type="number" min="1" max="1000" inputmode="numeric">
        <div class="satir-dugmeler sifir"><button class="dugme" type="submit">Kaydet</button></div>
        <p class="kucuk" id="ayarSonuc" role="status"></p>
      </form>
    </div>
  </section>

  <section class="kart" id="denemeKart">
    <div class="kart-bas"><h2>Deneme bildirimi</h2></div>
    <p class="soluk kucuk">Seçtiğin kişinin bütün cihazlarına hemen bir bildirim gönderir.</p>
    <form id="denemeFormu" class="dikey">
      <label for="denemeKisi">Kişi</label>
      <select id="denemeKisi"></select>
      <label for="denemeMetin">Metin</label>
      <input id="denemeMetin" maxlength="180" placeholder="Deneme bildirimi — her şey çalışıyor.">
      <button class="dugme ana" type="submit">Gönder</button>
    </form>
    <ul class="liste" id="denemeSonuc"></ul>
  </section>

  <section class="kart genis" id="gunlukKart">
    <div class="kart-bas"><h2>Günlük</h2>
      <label class="secim"><input type="checkbox" id="yalnizUyari"> yalnız uyarı/hata</label></div>
    <ol class="gunluk" id="gunluk"></ol>
  </section>
</main>
</body>
</html>
"""

CSS = """:root{
  --zemin:#0b0d12;--yuzey:#12151c;--yuzey-2:#181c25;--yuzey-3:#1f2430;--ayrac:#262c39;
  --yazi:#e8eaf0;--soluk:#969ca8;--vurgu:#7c5cff;--vurgu-z:rgba(124,92,255,.16);
  --iyi:#3ecf8e;--iyi-z:rgba(62,207,142,.14);--uyari:#f5b041;--uyari-z:rgba(245,176,65,.14);
  --hata:#ff5d6c;--hata-z:rgba(255,93,108,.14);
  --k:12px;--k-sm:8px;
  --yazi-ailesi:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  color-scheme:dark;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--zemin);color:var(--yazi);font:15px/1.5 var(--yazi-ailesi);
  -webkit-text-size-adjust:100%}
[hidden]{display:none !important}
code,pre{font-family:var(--mono);font-size:13px}
pre{background:var(--yuzey-2);border:1px solid var(--ayrac);border-radius:var(--k-sm);padding:10px 12px;
  overflow-x:auto;white-space:pre-wrap;word-break:break-all}
h1{font-size:22px;margin:0 0 4px}
h2{font-size:16px;margin:0}
h3{font-size:13px;margin:18px 0 8px;color:var(--soluk);text-transform:uppercase;letter-spacing:.06em;font-weight:600}
.soluk{color:var(--soluk)}
.kucuk{font-size:12.5px}
.ust{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:12px;
  padding:12px 16px;padding-top:max(12px,env(safe-area-inset-top));
  background:rgba(11,13,18,.88);backdrop-filter:blur(10px);border-bottom:1px solid var(--ayrac)}
.marka{display:flex;align-items:center;gap:10px;font-size:15px;margin-right:auto}
.logo{width:30px;height:30px;border-radius:9px;background:var(--vurgu);display:grid;place-items:center;
  font-weight:700;color:#fff}
.rozet{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;font-size:12.5px;
  font-weight:600;background:var(--yuzey-3);color:var(--soluk);white-space:nowrap}
.rozet::before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor}
.rozet.iyi{background:var(--iyi-z);color:var(--iyi)}
.rozet.uyari{background:var(--uyari-z);color:var(--uyari)}
.rozet.kotu{background:var(--hata-z);color:var(--hata)}
.rozet.kapali{background:var(--yuzey-3);color:var(--soluk)}
.ortala{min-height:calc(100vh - 60px);display:grid;place-items:center;padding:24px 16px}
.pano{display:grid;grid-template-columns:1fr;gap:16px;padding:16px;max-width:1200px;margin:0 auto}
@media (min-width:900px){
  .pano{grid-template-columns:1fr 1fr;align-items:start}
  .kart.genis{grid-column:1 / -1}
  /* YZ kartı uzun: sağda iki satır kaplasın, sunucu + deneme solda alt alta. */
  #yzKart{grid-column:2;grid-row:1 / span 2}
  #sunucuKart{grid-column:1;grid-row:1}
  #denemeKart{grid-column:1;grid-row:2}
}
.kart{background:var(--yuzey);border:1px solid var(--ayrac);border-radius:var(--k);padding:16px;min-width:0}
.kart.giris{width:100%;max-width:380px;display:flex;flex-direction:column;gap:10px}
.kart-bas{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px}
label{font-size:13px;color:var(--soluk)}
input,select{width:100%;min-width:0;background:var(--yuzey-2);color:var(--yazi);border:1px solid var(--ayrac);
  border-radius:var(--k-sm);padding:10px 12px;font:inherit}
input:focus,select:focus{outline:2px solid var(--vurgu);outline-offset:1px;border-color:transparent}
.dugme{appearance:none;border:1px solid var(--ayrac);background:var(--yuzey-3);color:var(--yazi);
  border-radius:var(--k-sm);padding:9px 14px;font:inherit;font-weight:600;cursor:pointer;white-space:nowrap}
.dugme:hover{border-color:var(--soluk)}
.dugme:focus-visible{outline:2px solid var(--vurgu);outline-offset:2px}
.dugme:disabled{opacity:.55;cursor:default}
.dugme.ana{background:var(--vurgu);border-color:var(--vurgu);color:#fff}
.dugme.hafif{background:transparent}
.dugme.tehlike{color:var(--hata)}
.hata{color:var(--hata);font-size:13.5px;margin:4px 0 0;min-height:1em}
.uyari-yazi{color:var(--uyari)}
.uyari-kutu{background:var(--uyari-z);color:var(--uyari);border-radius:var(--k-sm);padding:10px 12px;
  margin-bottom:12px;font-size:13.5px}
.uyari-kutu.kotu{background:var(--hata-z);color:var(--hata)}
.bilgi{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:0 0 14px;font-size:14px}
.bilgi dt{color:var(--soluk)}
.bilgi dd{margin:0;min-width:0;overflow-wrap:anywhere}
.sayaclar{display:grid;grid-template-columns:repeat(auto-fill,minmax(98px,1fr));gap:8px}
.sayac{background:var(--yuzey-2);border-radius:var(--k-sm);padding:8px 10px}
.sayac b{display:block;font-size:20px;font-variant-numeric:tabular-nums}
.sayac span{font-size:12px;color:var(--soluk)}
.sayac.kotu b{color:var(--hata)}
.satir-dugmeler{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
.tek-satir{display:flex;gap:8px}
.dikey{display:flex;flex-direction:column;gap:8px}
.dikey .dugme{align-self:flex-start;margin-top:4px}
.yanit{margin-top:10px;background:var(--yuzey-2);border-left:3px solid var(--vurgu);border-radius:var(--k-sm);
  padding:10px 12px;white-space:pre-wrap;font-size:14px}
.benlik{margin:0;background:var(--yuzey-2);border-radius:var(--k-sm);padding:10px 12px;font-size:14px;
  white-space:pre-wrap}
.liste{list-style:none;margin:10px 0;padding:0;display:flex;flex-direction:column;gap:6px}
.liste li{display:flex;align-items:center;gap:10px;background:var(--yuzey-2);border-radius:var(--k-sm);
  padding:8px 10px;font-size:14px}
.liste li > span{flex:1;min-width:0;overflow-wrap:anywhere}
.liste li.bos{color:var(--soluk)}
.liste li.iyi::before,.liste li.kotu::before{content:"";width:8px;height:8px;border-radius:50%;flex:none}
.liste li.iyi::before{background:var(--iyi)}
.liste li.kotu::before{background:var(--hata)}
.secim{display:flex;align-items:center;gap:6px;font-size:13px}
textarea{width:100%;min-width:0;background:var(--yuzey-2);color:var(--yazi);border:1px solid var(--ayrac);
  border-radius:var(--k-sm);padding:10px 12px;font:13px/1.5 var(--mono);resize:vertical}
textarea:focus{outline:2px solid var(--vurgu);outline-offset:1px;border-color:transparent}
.satir-dugmeler.sifir{margin-top:4px}
.havuz-sayim{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:10px 0}
.anahtarlar{list-style:none;margin:0 0 6px;padding:0;display:flex;flex-direction:column;gap:8px}
.anahtar{background:var(--yuzey-2);border:1px solid var(--ayrac);border-radius:var(--k-sm);padding:10px 12px;
  display:grid;grid-template-columns:1fr auto;gap:6px 12px;align-items:center}
.anahtar.bos{display:block;color:var(--soluk)}
.anahtar .ad{font-weight:600;min-width:0;overflow-wrap:anywhere}
.anahtar > .rozet{justify-self:end}
.anahtar .ad code{font-weight:400;color:var(--soluk);margin-left:6px}
.anahtar .olcu{grid-column:1 / -1;font-size:12.5px;color:var(--soluk);font-variant-numeric:tabular-nums}
.anahtar .sonhata{grid-column:1 / -1;font-size:12.5px;color:var(--hata);overflow-wrap:anywhere}
.anahtar .eylemler{grid-column:1 / -1;display:flex;flex-wrap:wrap;gap:6px}
.anahtar .eylemler .dugme{padding:6px 11px;font-size:13px}
.anahtar.kapali,.anahtar.gecersiz{opacity:.78}
.modeller{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 12px}
.modeller .model{display:inline-flex;align-items:center;gap:6px;background:var(--yuzey-2);border:1px solid var(--ayrac);
  border-radius:999px;padding:3px 10px 3px 8px;font:12.5px var(--mono)}
.modeller .model::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--iyi);flex:none}
.modeller .model.yogun::before{background:var(--uyari)}
.modeller .model.yok::before{background:var(--hata)}
.modeller .model b{font:600 11px var(--yazi-ailesi);color:var(--vurgu);text-transform:uppercase;letter-spacing:.04em}
.modeller .model span{color:var(--soluk);font-family:var(--yazi-ailesi)}
.modeller .ok{color:var(--soluk);font-size:12px}
.havuz-alt{display:grid;grid-template-columns:1fr;gap:12px 24px;margin-top:6px}
@media (min-width:900px){.havuz-alt{grid-template-columns:3fr 2fr}}
.secim input{width:auto}
.gunluk{list-style:none;margin:0;padding:8px 0;background:var(--yuzey-2);border-radius:var(--k-sm);
  max-height:420px;overflow:auto;font:12.5px/1.55 var(--mono)}
.gunluk li{display:grid;grid-template-columns:auto auto 1fr;gap:10px;padding:1px 12px}
.gunluk time{color:var(--soluk)}
.gunluk .sv{font-weight:700;color:var(--soluk)}
.gunluk .WARNING .sv{color:var(--uyari)}
.gunluk .ERROR .sv,.gunluk .CRITICAL .sv{color:var(--hata)}
.gunluk .m{overflow-wrap:anywhere;white-space:pre-wrap}
.gunluk.suz li:not(.WARNING):not(.ERROR):not(.CRITICAL){display:none}
@media (max-width:520px){
  .gunluk li{grid-template-columns:auto 1fr}
  .gunluk .sv{display:none}
  .tek-satir{flex-direction:column}
  .tek-satir .dugme{align-self:flex-start}
}
"""

JS = r"""(() => {
  'use strict';
  const $ = (s) => document.querySelector(s);
  let gunlukSon = 0, zamanlayici = null, yzZaman = 0, kullanicilarYuklendi = false;

  async function api(yol, govde) {
    const s = { credentials: 'same-origin', headers: {} };
    if (govde !== undefined) {
      s.method = 'POST';
      s.headers['Content-Type'] = 'application/json';
      s.headers['X-Kontrol'] = '1';
      s.body = JSON.stringify(govde);
    }
    const y = await fetch(yol, s);
    let v = {};
    try { v = await y.json(); } catch (e) {}
    if (y.status === 401 && yol !== '/kontrol/giris') { ekran('giris'); throw new Error('oturum'); }
    if (y.status === 503 && v.hata === 'kapali') { ekran('kapali'); throw new Error('kapali'); }
    if (!y.ok) throw new Error(v.hata || ('HTTP ' + y.status));
    return v;
  }

  function ekran(ad) {
    $('#girisEkrani').hidden = ad !== 'giris';
    $('#kapaliEkrani').hidden = ad !== 'kapali';
    $('#panoEkrani').hidden = ad !== 'pano';
    $('#cikisBtn').hidden = ad !== 'pano';
    $('#genelDurum').hidden = ad !== 'pano';
    if (ad !== 'pano' && zamanlayici) { clearInterval(zamanlayici); zamanlayici = null; }
    if (ad === 'giris') setTimeout(() => $('#parola').focus(), 30);
  }

  const el = (etiket, sinif, metin) => {
    const e = document.createElement(etiket);
    if (sinif) e.className = sinif;
    if (metin !== undefined && metin !== null) e.textContent = String(metin);
    return e;
  };
  function bilgiCiz(kutu, satirlar) {
    kutu.replaceChildren();
    satirlar.forEach(([a, b]) => { kutu.append(el('dt', '', a), el('dd', '', b)); });
  }
  function sayacCiz(kutu, liste) {
    kutu.replaceChildren();
    liste.forEach(([ad, deger, kotu]) => {
      const d = el('div', 'sayac' + (kotu && deger ? ' kotu' : ''));
      d.append(el('b', '', deger == null ? '—' : deger), el('span', '', ad));
      kutu.append(d);
    });
  }
  const sure = (sn) => {
    if (sn == null) return '—';
    const g = Math.floor(sn / 86400), s = Math.floor(sn % 86400 / 3600), d = Math.floor(sn % 3600 / 60);
    return g ? g + ' gün ' + s + ' sa' : s ? s + ' sa ' + d + ' dk' : d + ' dk ' + Math.floor(sn % 60) + ' sn';
  };
  const saat = (ms) => ms ? new Date(ms).toLocaleTimeString('tr-TR') : '';
  const tarih = (ms) => ms ? new Date(ms).toLocaleString('tr-TR') : '';

  async function tazele() {
    let v;
    try { v = await api('/kontrol/veri?gunluk=' + gunlukSon); } catch (e) {
      if (e.message !== 'oturum' && e.message !== 'kapali') $('#tazelenme').textContent = 'bağlantı yok: ' + e.message;
      return;
    }
    const g = $('#genelDurum');
    g.textContent = v.saglikli ? 'Çalışıyor' : 'Sorunlu';
    g.className = 'rozet ' + (v.saglikli ? 'iyi' : 'kotu');
    $('#tazelenme').textContent = 'tazelendi ' + saat(Date.now());
    const uy = [];
    if (v.kurulumHatasi) uy.push('Kurulum hatası (FCM reddediyor): ' + v.kurulumHatasi);
    if (v.baskaSunucu) uy.push('Aynı veritabanında başka bir sunucu çalışıyor: ' + v.baskaSunucu + '. Eskisini kapat.');
    if (!v.akisBagli) uy.push('Kuyruk akışı bağlı değil; kayıtlar düzenli taramayla işleniyor (gecikmeli).');
    const u = $('#uyarilar');
    u.hidden = !uy.length;
    u.className = 'uyari-kutu' + (v.kurulumHatasi || v.baskaSunucu ? ' kotu' : '');
    u.textContent = uy.join(' ');
    bilgiCiz($('#sunucuBilgi'), [
      ['Sürüm', v.surum], ['Kimlik', v.kimlik], ['Çalışma süresi', sure(v.calismaSuresiSn)],
      ['Kuyruk akışı', v.akisBagli ? 'bağlı' : 'kopuk'],
      ['Son tarama', v.sonBasariliTaramaSnOnce == null ? '—' : v.sonBasariliTaramaSnOnce + ' sn önce'],
      ['Saat farkı', v.saatFarkiMs + ' ms'],
      ['Kuyruk', (v.kuyrukBekleyen == null ? '—' : v.kuyrukBekleyen) + ' bekliyor · ' + v.isleniyor +
                 ' işleniyor · ' + v.yenidenDenenecek + ' tekrar'],
    ]);
    const s = v.sayac || {};
    sayacCiz($('#sayaclar'), [
      ['alınan', s.alinan], ['gönderilen', s.gonderilen], ['başarısız', s.basarisiz, true],
      ['ölü belirteç', s.olu_belirtec], ['bayat', s.eski], ['hız sınırı', s.hiz_siniri, true],
      ['hatalı kayıt', s.hatali, true], ['YZ işi', s.yz],
    ]);
    gunlukEkle(v.gunluk || []);
    if (Date.now() - yzZaman > 20000) yzTazele();
    if (Date.now() - havuzZaman > 10000) havuzTazele();
  }

  function gunlukEkle(satirlar) {
    const ol = $('#gunluk');
    const dipte = ol.scrollHeight - ol.scrollTop - ol.clientHeight < 30;
    satirlar.forEach((s) => {
      gunlukSon = Math.max(gunlukSon, s.n);
      const li = el('li', s.seviye);
      const t = el('time', '', saat(s.ts));
      li.append(t, el('span', 'sv', s.seviye === 'WARNING' ? 'UYARI' : s.seviye === 'INFO' ? 'bilgi' : s.seviye),
                el('span', 'm', s.metin));
      ol.append(li);
    });
    while (ol.children.length > 400) ol.firstChild.remove();
    if (dipte) ol.scrollTop = ol.scrollHeight;
  }

  async function yzTazele() {
    yzZaman = Date.now();
    let v;
    try { v = await api('/kontrol/yz'); } catch (e) { return; }
    const r = $('#yzRozet');
    $('#yzKapali').hidden = !!v.acik;
    $('#yzAcik').hidden = !v.acik;
    if (!v.acik) {
      r.textContent = /^hata/.test(v.durum || '') ? 'Hata' : 'Kapalı';
      r.className = 'rozet ' + (/^hata/.test(v.durum || '') ? 'kotu' : '');
      if (/^hata/.test(v.durum || '')) $('#yzKapali').textContent = 'YZ kapandı: ' + v.durum;
      return;
    }
    if (v.durum === 'anahtar bekliyor') {
      r.textContent = 'Anahtar bekliyor'; r.className = 'rozet uyari';
      $('#yzKapali').hidden = false; $('#yzAcik').hidden = true;
      $('#yzKapali').textContent = 'Havuzda API anahtarı yok. Aşağıdaki “API anahtar havuzu”na en az bir Gemini anahtarı ekle; YZ kendiliğinden açılır (@meridyen hesabı o an kurulur).';
      return;
    }
    const molada = !!v.duraklatildi;
    r.textContent = v.durum !== 'açık' ? 'Kuruluyor' : molada ? 'Molada' : 'Açık';
    r.className = 'rozet ' + (v.durum !== 'açık' ? 'uyari' : molada ? 'uyari' : 'iyi');
    bilgiCiz($('#yzBilgi'), [
      ['Hesap', '@' + v.kullanici + ' (' + v.ad + ')'], ['Model', v.model],
      ['Son hata', v.sonHata || 'yok'],
    ]);
    const s = v.sayac || {};
    sayacCiz($('#yzSayaclar'), [
      ['sohbet', s.sohbet], ['akış', s.etiket], ['kural', s.kural], ['unut', s.unut],
      ['benlik', s.benlik], ['atlanan', s.atlanan], ['sınır', s.sinir, true], ['hata', s.hata, true],
    ]);
    const d = $('#yzDuraklatBtn');
    d.textContent = molada ? 'Sürdür' : 'Duraklat';
    d.className = 'dugme' + (molada ? ' ana' : '');
    d.dataset.molada = molada ? '1' : '';
    const b = v.benlik || {};
    $('#benlikMetin').textContent = b.metin || 'Henüz kendini tanımlamadı (ilk düşünme turunda yazacak).';
    $('#benlikSurum').textContent = b.surum ? b.surum + '. sürüm · ' + tarih(b.guncelleme) : '';
    const ul = $('#kurallar');
    ul.replaceChildren();
    if (!(v.kurallar || []).length) ul.append(el('li', 'bos', 'Kural yok.'));
    (v.kurallar || []).forEach((k) => {
      const li = el('li');
      const sil = el('button', 'dugme hafif tehlike', 'Kaldır');
      sil.addEventListener('click', () => yzEylem({ eylem: 'kural-sil', anahtar: k.anahtar }, sil));
      li.append(el('span', '', k.kural), sil);
      ul.append(li);
    });
  }

  async function yzEylem(g, dugme) {
    $('#yzHata').textContent = '';
    if (dugme) dugme.disabled = true;
    try { const v = await api('/kontrol/eylem', g); await yzTazele(); return v; }
    catch (e) { if (e.message !== 'oturum') $('#yzHata').textContent = e.message; return null; }
    finally { if (dugme) dugme.disabled = false; }
  }

  const DURUM = { hazir: ['Hazır', 'iyi'], dinleniyor: ['Dinleniyor', 'uyari'], gecersiz: ['Geçersiz', 'kotu'],
                  kapali: ['Kapalı', 'kapali'] };
  const once = (ms) => {
    if (!ms) return 'hiç';
    const sn = Math.max(0, (Date.now() - ms) / 1000);
    return sn < 60 ? Math.round(sn) + ' sn önce' : sn < 3600 ? Math.round(sn / 60) + ' dk önce' : Math.round(sn / 3600) + ' sa önce';
  };
  const kalan = (ms) => {
    const sn = Math.max(0, (ms - Date.now()) / 1000);
    return sn < 90 ? Math.round(sn) + ' sn' : sn < 5400 ? Math.round(sn / 60) + ' dk' : (sn / 3600).toFixed(1) + ' sa';
  };
  let havuzZaman = 0, ayarDolduruldu = false;

  async function havuzTazele() {
    havuzZaman = Date.now();
    let v;
    try { v = await api('/kontrol/havuz'); } catch (e) { return; }
    $('#havuzKart').hidden = !v.acik;
    if (!v.acik) return;
    const say = v.sayim || {};
    const r = $('#havuzRozet');
    r.textContent = (say.hazir || 0) + ' / ' + v.toplam + ' hazır';
    r.className = 'rozet ' + (!v.toplam ? 'kotu' : say.hazir ? 'iyi' : 'uyari');
    const sk = $('#havuzSayim');
    sk.replaceChildren();
    ['hazir', 'dinleniyor', 'gecersiz', 'kapali'].forEach((d) => {
      if (!say[d]) return;
      sk.append(el('span', 'rozet ' + DURUM[d][1], say[d] + ' ' + DURUM[d][0].toLowerCase()));
    });
    const ms = $('#modelSerit');
    ms.replaceChildren();
    (v.modeller || []).forEach((md, i) => {
      if (i) ms.append(el('span', 'ok', '→'));
      const c = el('span', 'model ' + md.durum, md.model);
      c.title = md.sonHata || '';
      if (md.birincil) c.prepend(el('b', '', 'birincil'));
      const ek = md.durum === 'yogun' ? 'yoğun' + (md.bitis ? ' · ' + kalan(md.bitis) : '')
        : md.durum === 'yok' ? 'bulunamadı' : (md.basari ? md.basari + ' yanıt' : '');
      if (ek) c.append(el('span', '', ek));
      ms.append(c);
    });
    const ul = $('#anahtarListe');
    ul.replaceChildren();
    if (!v.anahtarlar.length) ul.append(el('li', 'anahtar bos', 'Havuz boş. Aşağıdan en az bir Gemini API anahtarı ekle; YZ kendiliğinden açılır.'));
    v.anahtarlar.forEach((a) => {
      const li = el('li', 'anahtar ' + a.durum);
      const ad = el('div', 'ad', a.ad || (a.ortam ? '.env' : 'Anahtar'));
      ad.append(el('code', '', a.maske));
      const dr = DURUM[a.durum] || [a.durum, ''];
      const rozet = el('span', 'rozet ' + dr[1], dr[0] + (a.durum === 'dinleniyor' && a.dinlenmeBitis ? ' · ' + kalan(a.dinlenmeBitis) : '')
        + (a.yedekteHazir ? ' · yedekte hazır' : ''));
      li.append(ad, rozet);
      li.append(el('div', 'olcu', 'istek ' + a.istek + ' · başarılı ' + a.basari + ' · kota ' + a.sinir +
        ' · hata ' + a.hata + ' · son kullanım ' + once(a.sonKullanim) +
        (a.sonSureMs != null ? ' · ' + (a.sonSureMs / 1000).toFixed(1) + ' sn' : '') +
        (a.kip === 'bearer' ? ' · Bearer ile' : '') + (a.ortam ? ' · .env\'den' : '') +
        kotaMetni(a.dinlenme || [])));
      if (a.sonHata && a.durum !== 'hazir') li.append(el('div', 'sonhata', a.sonHata));
      const ey = el('div', 'eylemler');
      const sina = el('button', 'dugme', 'Sına');
      sina.addEventListener('click', () => havuzEylem({ eylem: 'anahtar-sina', id: a.id }, sina, sinaMetni));
      const ac = el('button', 'dugme', a.acik ? 'Kapat' : 'Aç');
      ac.addEventListener('click', () => havuzEylem({ eylem: 'anahtar-ac', id: a.id, acik: !a.acik }, ac));
      ey.append(sina, ac);
      if (!a.ortam) {
        const sil = el('button', 'dugme hafif tehlike', 'Sil');
        sil.addEventListener('click', () => {
          if (confirm((a.ad || a.maske) + ' havuzdan silinsin mi?')) havuzEylem({ eylem: 'anahtar-sil', id: a.id }, sil);
        });
        ey.append(sil);
      }
      li.append(ey);
      ul.append(li);
    });
    if (!ayarDolduruldu || ![$('#ayarModel'), $('#ayarSaatlik'), $('#ayarYedek')].includes(document.activeElement)) {
      $('#ayarModel').value = v.model || '';
      $('#ayarYedek').value = (v.yedekler || []).join(', ');
      $('#ayarSaatlik').value = v.saatlik || '';
      ayarDolduruldu = true;
    }
  }

  function kotaMetni(dl) {
    if (!dl.length) return '';
    const en = Math.max(...dl.map((x) => x.bitis));
    if (dl.length >= 3) return ' · kotada: ' + dl.length + ' modelde (en geç ' + kalan(en) + ')';
    return ' · kotada: ' + dl.map((x) => x.model + ' ' + kalan(x.bitis)).join(', ');
  }

  function sinaMetni(s) {
    if (s.tamam) return 'Anahtar çalışıyor: ' + s.model + ' (' + (s.sureMs / 1000).toFixed(1) + ' sn)' +
      (s.birincil ? '.' : ' — birincil model kullanılamadı (' + (s.notlar || []).join('; ') + '), yedekle çalıştı.');
    if (s.anahtarGecerli) return s.hata;            // yoğunluk / kota: anahtarın suçu değil
    return 'Anahtar reddedildi: ' + s.hata;
  }

  async function havuzEylem(g, dugme, bildirimMetni) {
    const sonuc = $('#anahtarSonuc');
    sonuc.className = 'kucuk'; sonuc.textContent = '';
    if (dugme) dugme.disabled = true;
    try {
      const v = await api('/kontrol/eylem', g);
      if (bildirimMetni) {
        sonuc.textContent = bildirimMetni(v);
        sonuc.className = 'kucuk ' + (v.tamam === false ? (v.anahtarGecerli ? 'uyari-yazi' : 'hata') : 'soluk');
      }
      await havuzTazele(); yzTazele();
      return v;
    } catch (e) {
      if (e.message !== 'oturum') { sonuc.textContent = e.message; sonuc.className = 'kucuk hata'; }
      return null;
    } finally { if (dugme) dugme.disabled = false; }
  }

  async function kullanicilariYukle() {
    if (kullanicilarYuklendi) return;
    try {
      const v = await api('/kontrol/kullanicilar');
      const s = $('#denemeKisi');
      s.replaceChildren();
      (v.kullanicilar || []).forEach((k) => {
        const o = el('option', '', '@' + k.kullanici + (k.cihaz ? '' : ' (cihaz yok)'));
        o.value = k.uid;
        s.append(o);
      });
      kullanicilarYuklendi = true;
    } catch (e) {}
  }

  function panoyuAc() {
    ekran('pano');
    tazele();
    kullanicilariYukle();
    havuzTazele();
    if (!zamanlayici) zamanlayici = setInterval(tazele, 5000);
  }

  document.addEventListener('DOMContentLoaded', () => {
    $('#girisFormu').addEventListener('submit', async (e) => {
      e.preventDefault();
      $('#girisHata').textContent = '';
      try { await api('/kontrol/giris', { parola: $('#parola').value }); $('#parola').value = ''; panoyuAc(); }
      catch (h) { if (h.message !== 'kapali') $('#girisHata').textContent = h.message; }
    });
    $('#cikisBtn').addEventListener('click', async () => {
      try { await api('/kontrol/cikis', {}); } catch (e) {}
      kullanicilarYuklendi = false;
      ekran('giris');
    });
    $('#yalnizUyari').addEventListener('change', (e) => $('#gunluk').classList.toggle('suz', e.target.checked));
    $('#yzDuraklatBtn').addEventListener('click', (e) =>
      yzEylem({ eylem: e.currentTarget.dataset.molada ? 'yz-surdur' : 'yz-duraklat' }, e.currentTarget));
    $('#benlikBtn').addEventListener('click', async (e) => {
      const b = e.currentTarget; const eski = b.textContent;
      b.textContent = 'Düşünüyor…';
      const v = await yzEylem({ eylem: 'benlik' }, b);
      b.textContent = eski;
      if (v && !v.tamam) $('#yzHata').textContent = 'Yeni bir kimlik yazmadı (henüz kimseyi tanımıyor olabilir).';
    });
    $('#sinaFormu').addEventListener('submit', async (e) => {
      e.preventDefault();
      const kutu = $('#sinaYanit'); const d = e.submitter || e.target.querySelector('button');
      kutu.hidden = false; kutu.textContent = 'Soruluyor…';
      const v = await yzEylem({ eylem: 'yz-sina', soru: $('#sinaSoru').value }, d);
      kutu.textContent = v ? v.yanit + '\n\n— ' + (v.sureMs / 1000).toFixed(1) + ' sn' : 'Yanıt alınamadı.';
    });
    $('#kuralFormu').addEventListener('submit', async (e) => {
      e.preventDefault();
      const m = $('#kuralMetin').value.trim();
      if (!m) return;
      if (await yzEylem({ eylem: 'kural-ekle', kural: m })) $('#kuralMetin').value = '';
    });
    $('#anahtarFormu').addEventListener('submit', async (e) => {
      e.preventDefault();
      const d = e.target.querySelector('button[type=submit]');
      const v = await havuzEylem({ eylem: 'anahtar-ekle', anahtarlar: $('#anahtarMetin').value,
                                   ad: $('#anahtarAd').value, sina: $('#anahtarSina').checked }, d);
      if (!v) return;
      const p = [];
      if (v.eklenen.length) p.push(v.eklenen.length + ' eklendi');
      if (v.tekrar) p.push(v.tekrar + ' zaten havuzda');
      if (v.hatali) p.push(v.hatali + ' biçimi tanınmadı');
      const s = Object.values(v.sinama || {});
      if (s.length) {
        p.push(s.filter((x) => x.tamam).length + '/' + s.length + ' sınamayı geçti');
        const yog = s.filter((x) => !x.tamam && x.anahtarGecerli).length;
        if (yog) p.push(yog + ' anahtar geçerli ama Google tarafı yoğun/kotalı (havuza eklendi, kendiliğinden kullanılacak)');
        const red = s.filter((x) => !x.tamam && !x.anahtarGecerli);
        if (red.length) p.push(red.length + ' reddedildi: ' + red[0].hata);
      }
      const sonuc = $('#anahtarSonuc');
      sonuc.textContent = p.join(' · ') || 'Hiçbir şey eklenmedi.';
      sonuc.className = 'kucuk ' + (v.hatali || s.some((x) => !x.tamam && !x.anahtarGecerli) ? 'hata'
        : s.some((x) => !x.tamam) ? 'uyari-yazi' : 'soluk');
      if (v.eklenen.length) { $('#anahtarMetin').value = ''; $('#anahtarAd').value = ''; }
    });
    $('#hepsiniSinaBtn').addEventListener('click', (e) => havuzEylem({ eylem: 'anahtar-sina-hepsi' }, e.currentTarget, (v) => {
      const s = Object.values(v.sinama || {});
      const yog = s.filter((x) => !x.tamam && x.anahtarGecerli).length;
      return s.filter((x) => x.tamam).length + '/' + s.length + ' anahtar çalışıyor' +
        (yog ? '; ' + yog + ' anahtar geçerli ama Google tarafı şu an yoğun/kotalı' : '') + '.';
    }));
    $('#yzAyarFormu').addEventListener('submit', async (e) => {
      e.preventDefault();
      const d = e.target.querySelector('button');
      const out = $('#ayarSonuc'); out.className = 'kucuk'; out.textContent = '';
      d.disabled = true;
      try {
        const v = await api('/kontrol/eylem', { eylem: 'yz-ayar', model: $('#ayarModel').value.trim(),
                                                saatlik: $('#ayarSaatlik').value, yedekler: $('#ayarYedek').value });
        out.textContent = 'Kaydedildi: ' + v.model + (v.yedekler.length ? ' → ' + v.yedekler.join(' → ') : ' (yedek yok)') +
          ', saatte ' + v.saatlik;
        out.className = 'kucuk soluk';
        havuzTazele();
        yzTazele();
      } catch (h) { out.textContent = h.message; out.className = 'kucuk hata'; }
      finally { d.disabled = false; }
    });
    $('#denemeFormu').addEventListener('submit', async (e) => {
      e.preventDefault();
      const ul = $('#denemeSonuc'); const d = e.target.querySelector('button');
      ul.replaceChildren(el('li', 'bos', 'Gönderiliyor…'));
      d.disabled = true;
      try {
        const v = await api('/kontrol/eylem', { eylem: 'deneme', uid: $('#denemeKisi').value, metin: $('#denemeMetin').value });
        ul.replaceChildren();
        if (v.not) ul.append(el('li', 'kotu', v.not));
        (v.sonuclar || []).forEach((s) => {
          const li = el('li', s.tamam ? 'iyi' : 'kotu');
          li.append(el('span', '', s.tur + ' · ' + s.cihaz + (s.tamam ? ' — gönderildi' : ' — ' + s.hata)));
          ul.append(li);
        });
      } catch (h) { ul.replaceChildren(el('li', 'kotu', h.message)); }
      finally { d.disabled = false; }
    });
    api('/kontrol/veri?gunluk=0').then(() => panoyuAc()).catch(() => {});
  });
})();
"""
