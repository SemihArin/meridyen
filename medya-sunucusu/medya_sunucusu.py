#!/usr/bin/env python3
"""Meridyen medya sunucusu — fotoğraf, video, ses ve dosyaları tutar.

NEDEN: medya Firebase Realtime Database'in içinde, base64 dilimler hâlinde
duruyordu. Ücretsiz kota 1 GB (birkaç video doldurabiliyor), her bayt %33
şişiyor ve bir JSON düğümünden bayt aralığı istenemediği için videoda atlama
yalnız taklit edilebiliyordu. Bu sunucu dosyaları kendi diskinde tutuyor.

SÖZLEŞME (uygulama bununla konuşuyor):
  POST   /yukle                     yeni yükleme başlat      [oturum]
         {"boyut": N, "mime": "video/mp4", "sid": "uidA_uidB"?}
         → 201 {"id", "parca"}      (parca: önerilen parça boyutu)
  PUT    /yukle/<id>?ofs=K          K. bayttan itibaren parça [oturum, sahibi]
         → 200 {"alinan"} | 409 {"alinan"} (yanlış yerden: oradan devam et)
  GET    /yukle/<id>                kaç bayt alındı          [oturum, sahibi]
  POST   /yukle/<id>/bitir          yüklemeyi kapat          [oturum, sahibi]
  DELETE /yukle/<id>                yarım yüklemeyi iptal    [oturum, sahibi]
  GET    /m/<id>  (HEAD de)         dosyayı ver; Range destekli
  DELETE /m/<id>                    sil: sahibi ya da yüklendiği sohbetin
                                    katılımcısı (kaybolan mesajlar)  [oturum]
  GET    /saglik                    durum

  [oturum]: Authorization: Bearer <Firebase kimlik belirteci>

ERİŞİM MODELİ: yüklemek ve silmek oturum ister. OKUMAK, Firebase Storage'ın
indirme adresleri gibi, adresi bilen herkese açık: kimlik 144 bitlik
rastgele bir değer, tahmin edilemez ve adres yalnız mesajın içinde (kuralların
korduğu yerde) duruyor. Böylece <img> ve <video> doğrudan, başlık eklemeden
ve Range ile çalışıyor.

Bağımlılık: yalnız requests (adresi veritabanına yazmak ve Google'ın açık
anahtarlarını çekmek için). Hiçbir şey derlenmiyor.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import kimlik
import ortam as env_dosyasi

SURUM = '1.0'
VARSAYILAN_DB = 'https://meridyen-830fb-default-rtdb.europe-west1.firebasedatabase.app'
VARSAYILAN_PROJE = 'meridyen-830fb'
KIMLIK_DESENI = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
OKUMA_PARCASI = 64 * 1024
log = logging.getLogger('medya')


# ================= AYARLAR =================

class Ayar:
    def __init__(self, o=os.environ):
        burasi = os.path.dirname(os.path.abspath(__file__))
        self.port = int(o.get('PORT', '8090'))
        self.adres = o.get('MEDYA_DINLE', '0.0.0.0')
        self.depo = os.path.abspath(o.get('MEDYA_DEPO') or os.path.join(burasi, 'depo'))
        self.en_buyuk = int(float(o.get('MEDYA_EN_BUYUK_MB', '2048')) * 1024 * 1024)
        self.parca = int(float(o.get('MEDYA_PARCA_MB', '4')) * 1024 * 1024)
        self.parca_tavan = 16 * 1024 * 1024
        self.min_bos = int(float(o.get('MEDYA_MIN_BOS_MB', '1024')) * 1024 * 1024)
        self.yarim_omur_sn = float(o.get('MEDYA_YARIM_OMUR_SAAT', '48')) * 3600
        self.yarim_kisi_basi = int(o.get('MEDYA_YARIM_KISI_BASI', '20'))
        self.proje = o.get('MERIDYEN_PROJE', VARSAYILAN_PROJE)
        self.jwk_adresi = o.get('MEDYA_JWK_ADRESI') or kimlik.JWK_ADRESI   # sınama
        self.izinli = o.get('MEDYA_IZINLI_KAYNAK', '*')
        # Uygulamanın ulaşacağı dış adres (HTTPS). Tünel kullanılıyorsa onun
        # betiği adresi bu dosyaya yazıyor; sunucu değişince veritabanına bildiriyor.
        self.genel_adres = (o.get('MEDYA_GENEL_ADRES') or '').rstrip('/')
        self.genel_adres_dosyasi = o.get('MEDYA_GENEL_ADRES_DOSYASI') or os.path.join(burasi, '.genel-adres')
        self.db = o.get('MERIDYEN_DB', VARSAYILAN_DB).rstrip('/')
        self.emulator = o.get('FIREBASE_DATABASE_EMULATOR_HOST')
        self.ns = o.get('MERIDYEN_DB_NS') or (urlparse(self.db).hostname or '').split('.')[0]
        self.servis_hesabi = None
        yol = o.get('MERIDYEN_SERVIS_HESABI_DOSYASI') or o.get('GOOGLE_APPLICATION_CREDENTIALS')
        if o.get('MERIDYEN_SERVIS_HESABI'):
            self.servis_hesabi = json.loads(o['MERIDYEN_SERVIS_HESABI'])
        elif yol:
            with open(yol, encoding='utf-8') as f:
                self.servis_hesabi = json.load(f)


# ================= DEPO =================

class Depo:
    """Dosyalar: <depo>/d/<ilk iki harf>/<id> (+ .json üstveri).
    Yarım yüklemeler: <depo>/yarim/<id>.parca (+ .json). Bitince TEK bir
    rename ile yerine taşınıyor: okuyucu hiçbir zaman yarım dosya görmüyor."""

    def __init__(self, kok: str):
        self.kok = kok
        os.makedirs(os.path.join(kok, 'd'), exist_ok=True)
        os.makedirs(os.path.join(kok, 'yarim'), exist_ok=True)
        self._kilitler = {}
        self._genel = threading.Lock()

    def kilit(self, id_: str) -> threading.Lock:
        with self._genel:
            k = self._kilitler.get(id_)
            if k is None:
                if len(self._kilitler) > 10000:
                    self._kilitler = {a: b for a, b in self._kilitler.items() if b.locked()}
                k = self._kilitler[id_] = threading.Lock()
            return k

    def yol(self, id_):
        return os.path.join(self.kok, 'd', id_[:2], id_)

    def yarim_yol(self, id_):
        return os.path.join(self.kok, 'yarim', id_ + '.parca')

    @staticmethod
    def _ustveri_oku(yol):
        try:
            with open(yol + '.json', encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _ustveri_yaz(yol, u):
        gecici = yol + '.json.yeni'
        with open(gecici, 'w', encoding='utf-8') as f:
            json.dump(u, f)
        os.replace(gecici, yol + '.json')

    def dosya(self, id_):
        return self._ustveri_oku(self.yol(id_))

    def yarim(self, id_):
        return self._ustveri_oku(self.yarim_yol(id_))

    def bos_alan(self):
        return shutil.disk_usage(self.kok).free

    def yarim_listesi(self):
        d = os.path.join(self.kok, 'yarim')
        return [a[:-len('.parca.json')] for a in os.listdir(d) if a.endswith('.parca.json')]

    def baslat(self, sahip, boyut, mime, sid):
        id_ = secrets.token_urlsafe(18)          # 24 karakter, 144 bit
        yol = self.yarim_yol(id_)
        open(yol, 'wb').close()
        self._ustveri_yaz(yol, {'id': id_, 'sahip': sahip, 'boyut': boyut, 'mime': mime,
                                'sid': sid, 'basladi': time.time()})
        return id_

    def bitir(self, id_, u):
        kaynak = self.yarim_yol(id_)
        hedef = self.yol(id_)
        os.makedirs(os.path.dirname(hedef), exist_ok=True)
        u = dict(u, ts=time.time())
        self._ustveri_yaz(hedef, u)           # önce üstveri: dosya hiç üstverisiz görünmesin
        os.replace(kaynak, hedef)
        try:
            os.remove(kaynak + '.json')
        except OSError:
            pass

    def yarim_sil(self, id_):
        for y in (self.yarim_yol(id_), self.yarim_yol(id_) + '.json'):
            try:
                os.remove(y)
            except OSError:
                pass

    def sil(self, id_):
        for y in (self.yol(id_), self.yol(id_) + '.json'):
            try:
                os.remove(y)
            except OSError:
                pass

    def sayim(self):
        dosya = toplam = 0
        for kok, _, adlar in os.walk(os.path.join(self.kok, 'd')):
            for a in adlar:
                if not a.endswith('.json') and not a.endswith('.yeni'):
                    dosya += 1
                    try:
                        toplam += os.path.getsize(os.path.join(kok, a))
                    except OSError:
                        pass
        return dosya, toplam


# ================= İÇERİK GÜVENLİĞİ =================

# Tarayıcının kendi içinde çalıştırabileceği türler (HTML, SVG, JS…) GÖSTERİLMEZ:
# sunucunun adresinden açılan bir HTML dosyası o adreste betik çalıştırırdı.
# Yalnız resim/video/ses satır içi; geri kalan her şey indirme olarak gider.
_SATIR_ICI = re.compile(r'^(image/(png|jpeg|gif|webp|avif|heic|heif|bmp)|video/[a-z0-9.+-]+|audio/[a-z0-9.+-]+)$')


def guvenli_tur(mime: str):
    mime = (mime or '').lower().split(';')[0].strip()
    if _SATIR_ICI.match(mime):
        return mime, False
    return 'application/octet-stream', True


def aralik_coz(baslik: str, boyut: int):
    """'bytes=a-b' → (bas, son) dahil; geçersizse None; karşılanamazsa 'yok'."""
    m = re.match(r'^bytes=(\d*)-(\d*)$', (baslik or '').strip())
    if not m or (m.group(1) == '' and m.group(2) == ''):
        return None
    if m.group(1) == '':                      # son N bayt
        n = int(m.group(2))
        if n == 0:
            return 'yok'
        return max(0, boyut - n), boyut - 1
    bas = int(m.group(1))
    son = int(m.group(2)) if m.group(2) else boyut - 1
    if bas >= boyut or son < bas:
        return 'yok'
    return bas, min(son, boyut - 1)


# ================= HTTP =================

class HttpHatasi(Exception):
    def __init__(self, kod, mesaj, **ek):
        super().__init__(mesaj)
        self.kod, self.mesaj, self.ek = kod, mesaj, ek


class Sunucu:
    def __init__(self, ayar: Ayar):
        self.ayar = ayar
        self.depo = Depo(ayar.depo)
        getir = None
        if ayar.jwk_adresi != kimlik.JWK_ADRESI:
            def getir():
                import requests
                y = requests.get(ayar.jwk_adresi, timeout=(5, 10))
                y.raise_for_status()
                return y.json(), 300
        self.dogrulayici = kimlik.Dogrulayici(ayar.proje, getir)
        self.dur = threading.Event()
        self.basladi = time.time()

    # ---- kimlik ----
    def kullanici(self, istek) -> str:
        b = istek.headers.get('Authorization', '')
        if not b.startswith('Bearer '):
            raise HttpHatasi(401, 'oturum gerekli')
        try:
            return self.dogrulayici.dogrula(b[7:].strip())
        except kimlik.KimlikHatasi as e:
            raise HttpHatasi(401, 'oturum geçersiz: %s' % e)
        except Exception as e:
            log.warning('belirteç doğrulanamadı (anahtarlar alınamadı?): %s', e)
            raise HttpHatasi(503, 'oturum şu an doğrulanamıyor')

    # ---- yükleme ----
    def yukle_baslat(self, uid, govde):
        try:
            boyut = int(govde.get('boyut'))
        except (TypeError, ValueError):
            raise HttpHatasi(400, 'boyut eksik')
        if boyut <= 0:
            raise HttpHatasi(400, 'boş dosya')
        if boyut > self.ayar.en_buyuk:
            raise HttpHatasi(413, 'dosya çok büyük (en çok %d MB)' % (self.ayar.en_buyuk // 1048576))
        if self.depo.bos_alan() - boyut < self.ayar.min_bos:
            raise HttpHatasi(507, 'sunucuda yer kalmadı')
        sid = govde.get('sid')
        if sid is not None and (not isinstance(sid, str) or len(sid) > 200 or uid not in sid.split('_')):
            raise HttpHatasi(400, 'sohbet kimliği geçersiz')       # yalnız kendi sohbetine bağlayabilir
        yarimlar = sum(1 for i in self.depo.yarim_listesi() if (self.depo.yarim(i) or {}).get('sahip') == uid)
        if yarimlar >= self.ayar.yarim_kisi_basi:
            raise HttpHatasi(429, 'bitmemiş yüklemen çok fazla')
        mime = str(govde.get('mime') or 'application/octet-stream')[:100]
        id_ = self.depo.baslat(uid, boyut, mime, sid)
        return 201, {'id': id_, 'parca': self.ayar.parca}

    def _yarim_sahibi(self, uid, id_):
        u = self.depo.yarim(id_)
        if u is None:
            if self.depo.dosya(id_):
                raise HttpHatasi(409, 'yükleme zaten bitmiş', bitti=True)
            raise HttpHatasi(404, 'böyle bir yükleme yok')
        if u.get('sahip') != uid:
            raise HttpHatasi(403, 'bu yükleme senin değil')
        return u

    def yukle_parca(self, uid, id_, ofs, istek):
        u = self._yarim_sahibi(uid, id_)
        try:
            uzunluk = int(istek.headers.get('Content-Length', ''))
        except ValueError:
            raise HttpHatasi(411, 'Content-Length gerekli')
        if uzunluk <= 0 or uzunluk > self.ayar.parca_tavan:
            raise HttpHatasi(413, 'parça boyutu geçersiz')
        with self.depo.kilit(id_):
            yol = self.depo.yarim_yol(id_)
            alinan = os.path.getsize(yol)
            if ofs != alinan:
                istek.govdeyi_at(uzunluk)
                raise HttpHatasi(409, 'yanlış konum', alinan=alinan)
            if alinan + uzunluk > u['boyut']:
                istek.govdeyi_at(uzunluk)
                raise HttpHatasi(400, 'bildirilen boyutu aşıyor')
            kalan = uzunluk
            istek._okundu = True
            with open(yol, 'ab') as f:
                try:
                    while kalan:
                        p = istek.rfile.read(min(OKUMA_PARCASI, kalan))
                        if not p:
                            break
                        f.write(p)
                        kalan -= len(p)
                finally:
                    f.flush()
                    if kalan:
                        # Bağlantı parçanın ortasında koptu: yarım parçayı geri al,
                        # istemci aynı konumdan yeniden göndersin.
                        f.truncate(alinan)
            if kalan:
                raise HttpHatasi(400, 'parça yarım geldi')
            return 200, {'alinan': alinan + uzunluk}

    def yukle_durum(self, uid, id_):
        u = self._yarim_sahibi(uid, id_)
        return 200, {'alinan': os.path.getsize(self.depo.yarim_yol(id_)), 'boyut': u['boyut']}

    def yukle_bitir(self, uid, id_):
        with self.depo.kilit(id_):
            if self.depo.dosya(id_) and not self.depo.yarim(id_):
                u = self.depo.dosya(id_)
                if u.get('sahip') == uid:
                    return 200, {'id': id_, 'boyut': u['boyut']}      # aynı istek ikinci kez geldi
            u = self._yarim_sahibi(uid, id_)
            alinan = os.path.getsize(self.depo.yarim_yol(id_))
            if alinan != u['boyut']:
                raise HttpHatasi(409, 'dosya eksik', alinan=alinan)
            self.depo.bitir(id_, u)
        log.info('yüklendi: %s %s %.1f MB (%s)', id_, u['mime'], u['boyut'] / 1048576, uid[:8])
        return 200, {'id': id_, 'boyut': u['boyut']}

    def yukle_iptal(self, uid, id_):
        with self.depo.kilit(id_):
            self._yarim_sahibi(uid, id_)
            self.depo.yarim_sil(id_)
        return 200, {'silindi': True}

    def dosya_sil(self, uid, id_):
        u = self.depo.dosya(id_)
        if u is None:
            return 200, {'silindi': False}       # zaten yok: silme her iki yönden de "tamam"
        sid = u.get('sid') or ''
        if u.get('sahip') != uid and uid not in sid.split('_'):
            raise HttpHatasi(403, 'bu dosyayı silemezsin')
        with self.depo.kilit(id_):
            self.depo.sil(id_)
        log.info('silindi: %s (%s)', id_, uid[:8])
        return 200, {'silindi': True}

    # ---- bakım ----
    def yarimlari_temizle(self):
        simdi = time.time()
        for id_ in self.depo.yarim_listesi():
            u = self.depo.yarim(id_) or {}
            if simdi - u.get('basladi', 0) > self.ayar.yarim_omur_sn:
                with self.depo.kilit(id_):
                    self.depo.yarim_sil(id_)
                log.info('yarım kalmış yükleme temizlendi: %s', id_)

    def _bakim_dongusu(self):
        while not self.dur.wait(3600):
            try:
                self.yarimlari_temizle()
            except Exception as e:
                log.warning('temizlik: %s', e)

    def saglik(self):
        dosya, toplam = self.depo.sayim()
        return {'durum': 'çalışıyor', 'surum': SURUM, 'calismaSuresiSn': int(time.time() - self.basladi),
                'dosya': dosya, 'toplamMb': round(toplam / 1048576, 1),
                'bosAlanMb': int(self.depo.bos_alan() / 1048576),
                'enBuyukMb': self.ayar.en_buyuk // 1048576, 'genelAdres': self.genel_adres()}

    # ---- dış adres ----
    def genel_adres(self):
        if self.ayar.genel_adres:
            return self.ayar.genel_adres
        try:
            with open(self.ayar.genel_adres_dosyasi, encoding='utf-8') as f:
                return f.read().strip().rstrip('/') or None
        except OSError:
            return None

    def _yayin_dongusu(self):
        """Dış adresi veritabanına (sistem/medyaSunucusu) yazar; uygulama
        medyayı oradan bulduğu adrese yüklüyor ve oradan okuyor. Adres değişirse
        (tünel yeniden başladı) en geç 15 sn içinde, değişmese de 5 dk'da bir
        (canlılık) yazılıyor."""
        if not self.ayar.servis_hesabi and not self.ayar.emulator:
            log.info('servis hesabı yok: dış adres veritabanına yazılmayacak '
                     '(uygulamada adres elle ayarlanmalı)')
            return
        import requests
        import erisim
        hesap = erisim.ServisHesabi(self.ayar.servis_hesabi, [
            'https://www.googleapis.com/auth/firebase.database',
            'https://www.googleapis.com/auth/userinfo.email']) if self.ayar.servis_hesabi else None
        if self.ayar.emulator:
            url = 'http://%s/sistem/medyaSunucusu.json' % self.ayar.emulator
            params = {'ns': self.ayar.ns}
        else:
            url, params = self.ayar.db + '/sistem/medyaSunucusu.json', {}
        son_adres, son_yazim = None, 0.0
        while not self.dur.is_set():
            adres = self.genel_adres()
            if adres and (adres != son_adres or time.time() - son_yazim > 300):
                try:
                    b = {'Authorization': 'Bearer ' + (hesap.belirtec() if hesap else 'owner')}
                    y = requests.put(url, params=params, headers=b, timeout=(10, 20), json={
                        'url': adres, 'ts': {'.sv': 'timestamp'}, 'surum': SURUM,
                        'enBuyukMb': self.ayar.en_buyuk // 1048576,
                        'bosAlanMb': int(self.depo.bos_alan() / 1048576)})
                    y.raise_for_status()
                    if adres != son_adres:
                        log.info('dış adres veritabanına yazıldı: %s', adres)
                    son_adres, son_yazim = adres, time.time()
                except Exception as e:
                    log.warning('dış adres yazılamadı: %s', e)
            self.dur.wait(15)


def isleyici_kur(s: Sunucu):
    class Isleyici(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        timeout = 120                         # yavaş/ölü bağlantı iş parçacığını sonsuza kadar tutmasın
        server_version = 'meridyen-medya/' + SURUM
        sys_version = ''

        def log_message(self, *a):
            pass

        _okundu = False

        def govdeyi_at(self, n):
            self._okundu = True
            while n > 0:
                p = self.rfile.read(min(OKUMA_PARCASI, n))
                if not p:
                    break
                n -= len(p)

        def _cors(self):
            self.send_header('Access-Control-Allow-Origin', s.ayar.izinli)
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type, Range')
            self.send_header('Access-Control-Allow-Methods', 'GET, HEAD, POST, PUT, DELETE, OPTIONS')
            self.send_header('Access-Control-Expose-Headers', 'Content-Length, Content-Range, Accept-Ranges, ETag')
            self.send_header('Access-Control-Max-Age', '86400')

        def _json(self, kod, veri):
            g = json.dumps(veri, ensure_ascii=False).encode('utf-8')
            self.send_response(kod)
            self._cors()
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(g)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(g)

        def _govde_json(self):
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                n = 0
            if n > 4096:
                raise HttpHatasi(413, 'istek çok büyük')
            self._okundu = True
            try:
                return json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                raise HttpHatasi(400, 'geçersiz JSON')

        def _okunmayani_at(self):
            # Hata, gövde okunmadan çıktıysa (oturum yok, yükleme başkasının…):
            # HTTP/1.1 bağlantısı açık kalırsa okunmamış gövde bir sonraki istek
            # sanılır. Küçükse oku-at (istemci yanıtı görebilsin), büyükse kapat.
            if self._okundu or self.command not in ('PUT', 'POST'):
                return
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                n = -1
            if 0 <= n <= s.ayar.parca_tavan:
                self.govdeyi_at(n)
            else:
                self.close_connection = True

        def _calistir(self, is_):
            self._okundu = False
            try:
                kod, veri = is_()
                self._json(kod, veri)
            except HttpHatasi as e:
                try:
                    self._okunmayani_at()
                except Exception:
                    self.close_connection = True
                self._json(e.kod, dict({'hata': e.mesaj}, **e.ek))
            except (ConnectionError, TimeoutError):
                self.close_connection = True
            except Exception as e:
                log.exception('beklenmeyen hata: %s', e)
                try:
                    self._json(500, {'hata': 'sunucu hatası'})
                except Exception:
                    self.close_connection = True

        def _yol(self):
            u = urlparse(self.path)
            return [p for p in u.path.split('/') if p], parse_qs(u.query)

        @staticmethod
        def _kimlik_denetle(id_):
            if not KIMLIK_DESENI.match(id_):
                raise HttpHatasi(404, 'bulunamadı')
            return id_

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header('Content-Length', '0')
            self.end_headers()

        def do_POST(self):
            p, _ = self._yol()
            if p == ['yukle']:
                return self._calistir(lambda: s.yukle_baslat(s.kullanici(self), self._govde_json()))
            if len(p) == 3 and p[0] == 'yukle' and p[2] == 'bitir':
                return self._calistir(lambda: s.yukle_bitir(s.kullanici(self), self._kimlik_denetle(p[1])))
            self._calistir(lambda: (_ for _ in ()).throw(HttpHatasi(404, 'bulunamadı')))

        def do_PUT(self):
            p, q = self._yol()
            if len(p) == 2 and p[0] == 'yukle':
                def is_():
                    uid = s.kullanici(self)
                    try:
                        ofs = int(q.get('ofs', ['x'])[0])
                    except ValueError:
                        raise HttpHatasi(400, 'ofs gerekli')
                    return s.yukle_parca(uid, self._kimlik_denetle(p[1]), ofs, self)
                return self._calistir(is_)
            self._calistir(lambda: (_ for _ in ()).throw(HttpHatasi(404, 'bulunamadı')))

        def do_DELETE(self):
            p, _ = self._yol()
            if len(p) == 2 and p[0] == 'yukle':
                return self._calistir(lambda: s.yukle_iptal(s.kullanici(self), self._kimlik_denetle(p[1])))
            if len(p) == 2 and p[0] == 'm':
                return self._calistir(lambda: s.dosya_sil(s.kullanici(self), self._kimlik_denetle(p[1])))
            self._calistir(lambda: (_ for _ in ()).throw(HttpHatasi(404, 'bulunamadı')))

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            p, _ = self._yol()
            if p == ['saglik'] or p == []:
                return self._json(200, s.saglik())
            if len(p) == 2 and p[0] == 'yukle':
                return self._calistir(lambda: s.yukle_durum(s.kullanici(self), self._kimlik_denetle(p[1])))
            if len(p) == 2 and p[0] == 'm':
                return self._dosya_ver(p[1])
            self._json(404, {'hata': 'bulunamadı'})

        def _dosya_ver(self, id_):
            if not KIMLIK_DESENI.match(id_):
                return self._json(404, {'hata': 'bulunamadı'})
            u = s.depo.dosya(id_)
            yol = s.depo.yol(id_)
            try:
                f = open(yol, 'rb')
            except OSError:
                return self._json(404, {'hata': 'bulunamadı'})
            with f:
                boyut = os.fstat(f.fileno()).st_size
                tur, indir = guvenli_tur((u or {}).get('mime'))
                etiket = '"%s"' % id_
                if self.headers.get('If-None-Match') == etiket:
                    self.send_response(304)
                    self._cors()
                    self.send_header('ETag', etiket)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                aralik = aralik_coz(self.headers.get('Range'), boyut) if self.headers.get('Range') else None
                if aralik == 'yok':
                    self.send_response(416)
                    self._cors()
                    self.send_header('Content-Range', 'bytes */%d' % boyut)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                bas, son = aralik if aralik else (0, boyut - 1)
                uzunluk = son - bas + 1 if boyut else 0
                self.send_response(206 if aralik else 200)
                self._cors()
                self.send_header('Content-Type', tur)
                self.send_header('Content-Length', str(uzunluk))
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('ETag', etiket)
                self.send_header('Cache-Control', 'public, max-age=31536000, immutable')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Content-Security-Policy', "default-src 'none'; sandbox")
                if indir:
                    self.send_header('Content-Disposition', 'attachment')
                if aralik:
                    self.send_header('Content-Range', 'bytes %d-%d/%d' % (bas, son, boyut))
                self.end_headers()
                if self.command == 'HEAD' or not uzunluk:
                    return
                f.seek(bas)
                kalan = uzunluk
                try:
                    while kalan:
                        p = f.read(min(256 * 1024, kalan))
                        if not p:
                            break
                        self.wfile.write(p)
                        kalan -= len(p)
                except (ConnectionError, TimeoutError):
                    self.close_connection = True      # izleyen videoyu kapattı: olağan

    return Isleyici


def main():
    okunan = env_dosyasi.yukle()
    logging.basicConfig(level=os.environ.get('MERIDYEN_GUNLUK', 'INFO'),
                        format='%(asctime)s %(levelname)s %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    if okunan:
        log.info('ayarlar okundu: %s', okunan)
    ayar = Ayar()
    s = Sunucu(ayar)
    http = ThreadingHTTPServer((ayar.adres, ayar.port), isleyici_kur(s))
    http.daemon_threads = True

    def durdur(*_):
        log.info('kapanıyor…')
        s.dur.set()
        threading.Thread(target=http.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, durdur)
    signal.signal(signal.SIGINT, durdur)

    threading.Thread(target=s._bakim_dongusu, name='bakim', daemon=True).start()
    threading.Thread(target=s._yayin_dongusu, name='yayin', daemon=True).start()
    try:
        s.yarimlari_temizle()
    except Exception as e:
        log.warning('temizlik: %s', e)
    log.info('Meridyen medya sunucusu %s: http://%s:%d  depo=%s  (boş %d MB)', SURUM, ayar.adres,
             http.server_address[1], ayar.depo, s.depo.bos_alan() // 1048576)
    http.serve_forever()
    log.info('kapandı')


if __name__ == '__main__':
    main()
