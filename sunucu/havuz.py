"""Meridyen YZ — API ANAHTAR HAVUZU.

Birden çok Gemini API anahtarı bir arada çalışır; kontrol sayfasından eklenir,
sınanır, kapatılır, silinir.

  - DAĞITIM: her istek en uzun süredir kullanılmayan hazır anahtara gider;
    yük anahtarlara eşit yayılır (ücretsiz katmanın dakikalık/günlük
    kotası anahtar başına).
  - GEÇİŞ: bir anahtar kotaya takılınca (429) AYNI istek hemen sıradaki
    anahtarla yeniden denenir; kullanıcı beklemez.
  - DİNLENME: kotası dolan anahtar Google'ın söylediği süre (RetryInfo)
    kadar, söylemezse 1 dk → 2 → 4 … (en çok 1 saat) dinlenir; günlük kota
    dolduysa 1 saatten başlayıp 12 saate kadar. Başarılı bir istek sayacı sıfırlar.
  - GEÇERSİZ: anahtar geçersiz/yetkisizse işaretlenir ve kullanılmaz;
    kontrol sayfasında "sına" başarılı olunca geri gelir.
  - KALICI: anahtarlar ve durumları (geçersiz, dinlenme bitişi, son hata)
    `yapay/ayar/anahtarlar` altında. Kurallar bu düğümü uygulamaya tamamen
    kapatıyor; yalnız sunucu (servis hesabı) okuyor. Yeniden yüklemede kaybolmaz.
  - `.env`'deki YZ_ANAHTAR da havuzun bir üyesidir ("ortam"): silinemez,
    kapatılabilir (yalnız bu çalışma süresince).
  - GİZLİLİK: tam anahtar kontrol sayfasına da günlüğe de gitmez; yalnız
    maskeli hâli (AIza…x9Qk).
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time

log = logging.getLogger('meridyen.havuz')

YOL = 'yapay/ayar/anahtarlar'
ORTAM_ID = 'ortam'
SINIR_TABAN, SINIR_TAVAN = 60, 3600
GUNLUK_TABAN, GUNLUK_TAVAN = 3600, 12 * 3600
# Eski biçim "AIza…" (39 harf); yeni biçim "AQ.Ab8…" nokta içeriyor ve daha uzun olabiliyor.
# Başlığa güvenle konabilecek karakterler: harf, rakam, . _ - ~ + / =  (boşluk/satır sonu yok).
_BICIM = re.compile(r'^[A-Za-z0-9._~+/=\-]{20,2048}$')
KIPLER = ('anahtar', 'bearer')       # x-goog-api-key başlığı | Authorization: Bearer


# ================= SAF =================

def maske(anahtar: str) -> str:
    a = str(anahtar or '')
    if len(a) <= 10:
        return '•' * len(a)
    return a[:4] + '…' + a[-4:]


def bicim_gecerli(anahtar: str) -> bool:
    return bool(_BICIM.match(str(anahtar or '')))


def eski_bicim_mi(anahtar: str) -> bool:
    """Klasik API anahtarı (AIza…): her zaman x-goog-api-key ile gider, Bearer denenmez."""
    return str(anahtar or '').startswith('AIza')


def anahtar_kimligi(anahtar: str) -> str:
    """Anahtardan türeyen kısa kimlik: aynı anahtar iki kez eklenemez,
    kimlik anahtarı açığa vermez."""
    return 'k' + hashlib.sha256(anahtar.encode('utf-8')).hexdigest()[:12]


def satirlara_bol(metin: str, tekil=True) -> list:
    """Yapıştırılan metin → anahtarlar (satır, boşluk, virgül, noktalı virgülle ayrılmış)."""
    cikti, gorulen = [], set()
    for p in re.split(r'[\s,;]+', str(metin or '')):
        p = p.strip().strip('"\'')
        if p and (not tekil or p not in gorulen):
            gorulen.add(p)
            cikti.append(p)
    return cikti


def dinlenme_sn(tur: str, google_sn, ard_arda: int) -> float:
    """Kotaya takılan anahtar ne kadar dinlensin. ard_arda: üst üste kaçıncı takılma (1'den)."""
    n = max(1, int(ard_arda))
    if tur == 'gunluk':
        return float(max(google_sn or 0, min(GUNLUK_TAVAN, GUNLUK_TABAN * 2 ** (n - 1))))
    kendi = min(SINIR_TAVAN, SINIR_TABAN * 2 ** (n - 1))
    if google_sn:
        return float(max(5.0, min(SINIR_TAVAN, google_sn)))
    return float(kendi)


def durum_adi(k: dict, simdi_ms: float) -> str:
    if not k.get('acik', True):
        return 'kapali'
    if k.get('gecersiz'):
        return 'gecersiz'
    b = k.get('dinlenmeBitis')
    if isinstance(b, (int, float)) and b > simdi_ms:
        return 'dinleniyor'
    return 'hazir'


# ================= HAVUZ =================

class HavuzBos(Exception):
    pass


class AnahtarHavuzu:
    """db: Veritabani; simdi: ms veren işlev; cagiran: .cagir(anahtar, model, sistem, icerik, **k);
    model: o anki model adını veren işlev."""

    def __init__(self, db, simdi, cagiran, model, ortam_anahtari=''):
        self.db, self.simdi, self.cagiran, self.model = db, simdi, cagiran, model
        self.k = threading.RLock()
        self.kayitlar = {}          # kimlik → {ad, anahtar, acik, eklendi, gecersiz, dinlenmeBitis, sonHata, ortam}
        self.ist = {}               # kimlik → {istek, basari, sinir, hata, sonKullanim, sonSureMs}
        self.ard = {}               # kimlik → üst üste kota takılması
        self._sira = 0              # her kullanımda artar: sıra zamana değil buna bağlı (aynı ms'de eşitlik olmasın)
        self.yuklendi = False
        if ortam_anahtari:
            self.kayitlar[ORTAM_ID] = {'ad': '.env (YZ_ANAHTAR)', 'anahtar': ortam_anahtari, 'acik': True,
                                       'ortam': True, 'eklendi': None}

    # ---- kalıcılık ----

    def yukle(self):
        # Okuma da KİLİDİN İÇİNDE: ekle() yazmayı kilitle yapıyor. Okuma dışarıda
        # kalınca, okuma sırasında eklenen anahtar "veritabanında yok" sanılıp
        # bellekten atılıyordu (art arda eklerken anahtar kayboluyordu).
        with self.k:
            veri = self.db.oku(YOL) or {}
            for kid in [k for k, v in self.kayitlar.items() if not v.get('ortam')]:
                if kid not in veri:
                    del self.kayitlar[kid]
            for kid, v in (veri.items() if isinstance(veri, dict) else []):
                if kid == ORTAM_ID:
                    # ortam anahtarının yalnız durumu saklanır
                    if ORTAM_ID in self.kayitlar and isinstance(v, dict):
                        for alan in ('gecersiz', 'dinlenmeBitis', 'sonHata', 'kip'):
                            if alan in v:
                                self.kayitlar[ORTAM_ID][alan] = v[alan]
                    continue
                if isinstance(v, dict) and bicim_gecerli(v.get('anahtar')):
                    self.kayitlar[kid] = {
                        'ad': str(v.get('ad') or '')[:60], 'anahtar': v['anahtar'], 'acik': v.get('acik') is not False,
                        'eklendi': v.get('eklendi'), 'gecersiz': bool(v.get('gecersiz')),
                        'dinlenmeBitis': v.get('dinlenmeBitis'), 'sonHata': v.get('sonHata'), 'ortam': False,
                        'kip': v.get('kip') if v.get('kip') in KIPLER else None}
            self.yuklendi = True
        return len(self.kayitlar)

    def _durumu_yaz(self, kid):
        k = self.kayitlar.get(kid)
        if not k:
            return
        try:
            self.db.guncelle(YOL + '/' + kid, {'gecersiz': True if k.get('gecersiz') else None,
                                               'dinlenmeBitis': k.get('dinlenmeBitis'),
                                               'sonHata': k.get('sonHata'),
                                               'kip': k.get('kip') if k.get('kip') in KIPLER else None})
        except Exception as e:
            log.warning('anahtar durumu yazılamadı (%s): %s', kid, e)

    # ---- yönetim ----

    def ekle(self, metin: str, ad: str = '') -> dict:
        eklenen, tekrar, hatali = [], 0, 0
        ad = ' '.join(str(ad or '').split())[:60]
        with self.k:
            mevcut = {v['anahtar'] for v in self.kayitlar.values()}
            yollar = {}
            for a in satirlara_bol(metin, tekil=False):   # yapıştırmadaki tekrar da "tekrar" sayılsın
                if not bicim_gecerli(a):
                    hatali += 1
                    continue
                if a in mevcut:
                    tekrar += 1
                    continue
                kid = anahtar_kimligi(a)
                mevcut.add(a)
                kayit = {'ad': ad, 'anahtar': a, 'acik': True, 'eklendi': int(self.simdi()),
                         'gecersiz': False, 'dinlenmeBitis': None, 'sonHata': None, 'ortam': False}
                self.kayitlar[kid] = kayit
                yollar[YOL + '/' + kid] = {'ad': ad or None, 'anahtar': a, 'acik': True, 'eklendi': int(self.simdi())}
                eklenen.append(kid)
            if yollar:
                self.db.guncelle('', yollar)
        if eklenen:
            log.info('havuza %d anahtar eklendi (%s)', len(eklenen), ', '.join(eklenen))
        return {'eklenen': eklenen, 'tekrar': tekrar, 'hatali': hatali}

    def sil(self, kid: str):
        with self.k:
            k = self.kayitlar.get(kid)
            if not k:
                raise ValueError('böyle bir anahtar yok')
            if k.get('ortam'):
                raise ValueError('.env anahtarı buradan silinemez; .env\'den kaldır (kapatabilirsin)')
            self.db.sil(YOL + '/' + kid)
            del self.kayitlar[kid]
            self.ist.pop(kid, None)
        log.info('havuzdan anahtar silindi (%s)', kid)

    def ac(self, kid: str, acik: bool):
        with self.k:
            k = self.kayitlar.get(kid)
            if not k:
                raise ValueError('böyle bir anahtar yok')
            k['acik'] = bool(acik)
            if not k.get('ortam'):
                self.db.yaz(YOL + '/' + kid + '/acik', bool(acik))
        log.info('anahtar %s %s', kid, 'açıldı' if acik else 'kapatıldı')

    def yeniden_adlandir(self, kid: str, ad: str):
        with self.k:
            k = self.kayitlar.get(kid)
            if not k or k.get('ortam'):
                raise ValueError('bu anahtarın adı değiştirilemez')
            k['ad'] = ' '.join(str(ad or '').split())[:60]
            if k['ad']:
                self.db.yaz(YOL + '/' + kid + '/ad', k['ad'])
            else:
                self.db.sil(YOL + '/' + kid + '/ad')

    # ---- kullanım ----

    def var_mi(self) -> bool:
        with self.k:
            return any(v.get('acik', True) for v in self.kayitlar.values())

    def sirali_hazir(self) -> list:
        simdi = self.simdi()
        with self.k:
            hazir = [kid for kid, v in self.kayitlar.items() if durum_adi(v, simdi) == 'hazir']
            return sorted(hazir, key=lambda kid: (self.ist.get(kid, {}).get('sira') or 0, kid))

    def _say(self, kid, alan, n=1):
        d = self.ist.setdefault(kid, {'istek': 0, 'basari': 0, 'sinir': 0, 'hata': 0,
                                      'sonKullanim': None, 'sonSureMs': None})
        d[alan] = d.get(alan, 0) + n
        return d

    def _sonuc_isle(self, kid, hata):
        """Bir çağrının sonucunu anahtarın durumuna yansıt. True: başka anahtar denensin."""
        from yz import YzHatasi  # döngüsel içe aktarma olmasın diye burada
        with self.k:
            k = self.kayitlar.get(kid)
            if k is None:
                return True
            if hata is None:
                self._say(kid, 'basari')
                self.ard[kid] = 0
                degisti = k.get('gecersiz') or k.get('dinlenmeBitis') or k.get('sonHata')
                k.update(gecersiz=False, dinlenmeBitis=None, sonHata=None)
                if degisti:
                    self._durumu_yaz(kid)
                return False
            assert isinstance(hata, YzHatasi)
            k['sonHata'] = str(hata)[:200]
            if hata.tur in ('sinir', 'gunluk'):
                self._say(kid, 'sinir')
                self.ard[kid] = self.ard.get(kid, 0) + 1
                sn = dinlenme_sn(hata.tur, hata.bekle_sn, self.ard[kid])
                k['dinlenmeBitis'] = int(self.simdi() + sn * 1000)
                log.warning('anahtar %s kotada (%s), %d sn dinlenecek', kid, hata.tur, sn)
                self._durumu_yaz(kid)
                return True
            self._say(kid, 'hata')
            if hata.tur == 'gecersiz':
                k['gecersiz'] = True
                log.error('anahtar %s geçersiz/yetkisiz işaretlendi: %s', kid, str(hata)[:120])
                self._durumu_yaz(kid)
                return True
            return hata.tur == 'gecici'       # ağ/5xx: başka anahtarla bir şans daha

    def _cagir(self, kid, anahtar, sistem, icerik, **k):
        """Anahtarın kimlik doğrulama yoluyla çağır; yol henüz bilinmiyorsa öğren.

        Yeni biçimli anahtarlar (AQ.…) için hangi başlığın gerektiği kesin değil:
        önce x-goog-api-key, Google "geçersiz/yetkisiz" derse aynı istek bir kez
        Authorization: Bearer ile. İşleyen yol anahtara yazılır, sonra hep o kullanılır."""
        from yz import YzHatasi
        with self.k:
            kayit = self.kayitlar.get(kid) or {}
            kip = kayit.get('kip')
        if kip in KIPLER or eski_bicim_mi(anahtar):
            return self.cagiran.cagir(anahtar, self.model(), sistem, icerik, kip=kip or 'anahtar', **k)
        try:
            metin = self.cagiran.cagir(anahtar, self.model(), sistem, icerik, kip='anahtar', **k)
            yeni = 'anahtar'
        except YzHatasi as e:
            if e.tur != 'gecersiz':
                raise
            try:
                metin = self.cagiran.cagir(anahtar, self.model(), sistem, icerik, kip='bearer', **k)
            except YzHatasi as e2:
                raise e if e2.tur == 'gecersiz' else e2
            yeni = 'bearer'
        with self.k:
            if kid in self.kayitlar:
                self.kayitlar[kid]['kip'] = yeni
                self._durumu_yaz(kid)
        log.info('anahtar %s: kimlik doğrulama yolu %s', kid, 'Bearer' if yeni == 'bearer' else 'x-goog-api-key')
        return metin

    def uret(self, sistem, icerik, **k) -> str:
        """Havuzdan anahtar seçip çağır; kotada/geçersizse sıradakine geç."""
        from yz import YzHatasi
        denenen, son = set(), None
        gecici_hak = 1
        while True:
            sira = [kid for kid in self.sirali_hazir() if kid not in denenen]
            if not sira:
                break
            kid = sira[0]
            denenen.add(kid)
            with self.k:
                anahtar = self.kayitlar[kid]['anahtar']
                d = self._say(kid, 'istek')
                d['sonKullanim'] = int(self.simdi())
                self._sira += 1
                d['sira'] = self._sira
            bas = time.monotonic()
            try:
                metin = self._cagir(kid, anahtar, sistem, icerik, **k)
            except YzHatasi as e:
                son = e
                devam = self._sonuc_isle(kid, e)
                if e.tur == 'gecici':
                    if gecici_hak <= 0:
                        raise
                    gecici_hak -= 1
                if not devam:
                    raise
                continue
            with self.k:
                self.ist[kid]['sonSureMs'] = int((time.monotonic() - bas) * 1000)
            self._sonuc_isle(kid, None)
            return metin
        if son is not None and son.tur == 'diger':
            raise son
        raise YzHatasi(self._bos_mesaji(son), gecici=True, tur='havuz')

    def _bos_mesaji(self, son=None):
        simdi = self.simdi()
        with self.k:
            if not self.kayitlar:
                return 'havuzda API anahtarı yok (kontrol sayfasından ekle)'
            bitisler = [v.get('dinlenmeBitis') for v in self.kayitlar.values()
                        if durum_adi(v, simdi) == 'dinleniyor']
        ek = (' (son: %s)' % str(son)[:80]) if son is not None else ''
        if bitisler:
            return 'havuzdaki bütün anahtarlar kotada; ilki %d sn sonra açılıyor%s' % (
                max(1, (min(bitisler) - simdi) / 1000), ek)
        return 'havuzda kullanılabilir anahtar yok (hepsi geçersiz ya da kapalı)%s' % ek

    def sina(self, kid: str) -> dict:
        """Tek bir anahtarı, durumuna bakmadan dene. Başarılıysa geçersiz/dinlenme kalkar."""
        from yz import YzHatasi
        with self.k:
            k = self.kayitlar.get(kid)
            if not k:
                raise ValueError('böyle bir anahtar yok')
            anahtar = k['anahtar']
            d = self._say(kid, 'istek')
            d['sonKullanim'] = int(self.simdi())
            self._sira += 1
            d['sira'] = self._sira
        bas = time.monotonic()
        try:
            self._cagir(kid, anahtar, 'Yalnız "tamam" yaz.',
                        [{'role': 'user', 'parts': [{'text': 'sınama'}]}], json_cikti=False, en_cok=16)
        except YzHatasi as e:
            self._sonuc_isle(kid, e)
            return {'tamam': False, 'tur': e.tur, 'hata': str(e)[:200],
                    'sureMs': int((time.monotonic() - bas) * 1000)}
        sure = int((time.monotonic() - bas) * 1000)
        with self.k:
            self.ist[kid]['sonSureMs'] = sure
        self._sonuc_isle(kid, None)
        return {'tamam': True, 'sureMs': sure}

    def gecersizleri_yokla(self, aralik_sn=1800) -> int:
        """Geçersiz işaretli anahtarları ara sıra kendiliğinden yeniden sına: yanlışlıkla
        (geçici bir yetki sorunuyla) işaretlenen tek anahtar YZ'yi sonsuza kadar susturmasın."""
        simdi = self.simdi()
        with self.k:
            adaylar = [kid for kid, v in self.kayitlar.items()
                       if v.get('gecersiz') and v.get('acik', True)
                       and simdi - (self.ist.get(kid, {}).get('sonKullanim') or 0) >= aralik_sn * 1000]
        geri = 0
        for kid in adaylar:
            if self.sina(kid).get('tamam'):
                geri += 1
                log.info('anahtar %s yeniden çalışıyor; havuza döndü', kid)
        return geri

    # ---- kontrol sayfası ----

    def ozet(self) -> dict:
        simdi = self.simdi()
        with self.k:
            liste = []
            for kid, v in sorted(self.kayitlar.items(), key=lambda kv: (not kv[1].get('ortam'), kv[1].get('eklendi') or 0, kv[0])):
                d = self.ist.get(kid, {})
                liste.append({
                    'id': kid, 'ad': v.get('ad') or '', 'maske': maske(v['anahtar']), 'ortam': bool(v.get('ortam')),
                    'durum': durum_adi(v, simdi), 'acik': v.get('acik', True),
                    'dinlenmeBitis': v.get('dinlenmeBitis') if durum_adi(v, simdi) == 'dinleniyor' else None,
                    'sonHata': v.get('sonHata'), 'eklendi': v.get('eklendi'),
                    'istek': d.get('istek', 0), 'basari': d.get('basari', 0), 'sinir': d.get('sinir', 0),
                    'hata': d.get('hata', 0), 'sonKullanim': d.get('sonKullanim'), 'sonSureMs': d.get('sonSureMs'),
                    'kip': v.get('kip'), 'bicim': 'AIza' if eski_bicim_mi(v['anahtar']) else 'yeni'})
        sayim = {}
        for x in liste:
            sayim[x['durum']] = sayim.get(x['durum'], 0) + 1
        return {'anahtarlar': liste, 'sayim': sayim, 'toplam': len(liste)}
