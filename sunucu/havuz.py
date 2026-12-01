"""Meridyen YZ — API ANAHTAR HAVUZU ve MODEL ZİNCİRİ.

Birden çok Gemini API anahtarı bir arada çalışır; kontrol sayfasından eklenir,
sınanır, kapatılır, silinir. Bir birincil model ve sıralı yedek modeller var.

  - DAĞITIM: her istek o model için en uzun süredir kullanılmayan hazır
    anahtara gider; yük anahtarlara eşit yayılır.
  - KOTA (429) MODEL BAŞINA, ve PROJE BAŞINA (anahtar başına DEĞİL — belge:
    "Rate limits are applied per project, not per API key"). Aynı Google Cloud
    projesinin anahtarları kotayı paylaşır; havuz ancak FARKLI projelerin
    anahtarlarıyla kapasite katar. Yine de takılan anahtar sıradakine geçer. Kotaya takılan anahtar yalnız O MODELDE dinlenir (Google'ın
    RetryInfo süresi; yoksa 1 → 2 → 4 dk … en çok 1 sa; günlük kota 1 → 12 sa)
    ve AYNI istek hemen sıradaki anahtarla denenir. O modelde hiç anahtar
    kalmazsa sıradaki modele geçilir: flash'ın kotası dolan anahtar flash-lite'ta
    çalışmaya devam eder.
  - YOĞUNLUK (503 "high demand"): anahtarın değil modelin sorunu; başka
    anahtar da aynı cevabı alır. Model kısa süre (30 sn → 60 → … 5 dk) "yoğun"
    sayılır, istek hemen sıradaki modele gider. Bütün modeller yoğunsa yine de
    hepsi denenir (yoğunluk çabuk geçebilir).
  - MODEL YOK (404): yanlış/kalkmış model adı 1 saat atlanır.
  - GEÇERSİZ: anahtar geçersiz/yetkisizse işaretlenir; yarım saatte bir
    kendiliğinden ve "Sına" ile yeniden denenir.
  - KALICI: anahtarlar ve durumları `yapay/ayar/anahtarlar` altında (kurallar
    bu düğümü uygulamaya tamamen kapatıyor). `.env`'deki YZ_ANAHTAR da üye.
  - GİZLİLİK: tam anahtar kontrol sayfasına da günlüğe de gitmez (maske).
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
YOGUN_TABAN, YOGUN_TAVAN = 30, 300          # yoğun model: 30 sn → … 5 dk
MODEL_YOK_SN = 3600
HEPSI = '*'                                  # eski kayıtlardaki model ayırmayan dinlenme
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


def model_anahtari(model: str) -> str:
    """Model adı veritabanı anahtarı olarak ('.' kullanılamaz)."""
    return re.sub(r'[.#$\[\]/]', '_', str(model or ''))[:80] or '_'


def dinlenme_bitisi(k: dict, model) -> float:
    """Anahtarın bu modeldeki dinlenme bitişi (ms; yoksa 0). model None: hepsinin en geçi."""
    d = k.get('dinlenme') if isinstance(k.get('dinlenme'), dict) else {}
    if model is None:
        return max([b for b in d.values() if isinstance(b, (int, float))] or [0])
    return max(d.get(model) or 0, d.get(HEPSI) or 0)


def durum_adi(k: dict, simdi_ms: float, model=None) -> str:
    if not k.get('acik', True):
        return 'kapali'
    if k.get('gecersiz'):
        return 'gecersiz'
    if dinlenme_bitisi(k, model) > simdi_ms:
        return 'dinleniyor'
    return 'hazir'


def yogun_sn(ard_arda: int) -> float:
    return float(min(YOGUN_TAVAN, YOGUN_TABAN * 2 ** (max(1, int(ard_arda)) - 1)))


def pasifik_gece_yarisina_sn(simdi_ms: float) -> float:
    """Günlük kota (RPD) "Pasifik saatiyle gece yarısı" sıfırlanıyor (aistudio.google.com/docs/rate-limits).
    Saat dilimi verisi yoksa (bazı Termux/Pi kurulumları) UTC-8 varsayılır (yaz saatinde 1 sa erken: zararsız)."""
    import datetime as _dt
    an = _dt.datetime.fromtimestamp(simdi_ms / 1000.0, _dt.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        yerel = an.astimezone(ZoneInfo('America/Los_Angeles'))
    except Exception:
        yerel = an.astimezone(_dt.timezone(_dt.timedelta(hours=-8)))
    yarin = (yerel + _dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(60.0, (yarin - yerel).total_seconds())


def dinlenme_sn(tur: str, google_sn, ard_arda: int, simdi_ms: float = None) -> float:
    """Kotaya takılan anahtar (bu modelde) ne kadar dinlensin. ard_arda: üst üste kaçıncı (1'den)."""
    n = max(1, int(ard_arda))
    if tur == 'gunluk':
        if simdi_ms is not None:
            # Günlük kota gece yarısı (Pasifik) sıfırlanır: tam o ana kadar (+1 dk pay).
            return float(max(google_sn or 0, pasifik_gece_yarisina_sn(simdi_ms) + 60))
        return float(max(google_sn or 0, min(GUNLUK_TAVAN, GUNLUK_TABAN * 2 ** (n - 1))))
    kendi = min(SINIR_TAVAN, SINIR_TABAN * 2 ** (n - 1))
    if google_sn:
        return float(max(5.0, min(SINIR_TAVAN, google_sn)))
    return float(kendi)


def _dinlenme_yukle(v: dict) -> dict:
    """Veritabanındaki dinlenme kaydı → {model: bitiş}. Eski tek alanlı kayıt (dinlenmeBitis) bütün modellere."""
    d = {}
    ham = v.get('dinlenme')
    if isinstance(ham, dict):
        for x in ham.values():
            if isinstance(x, dict) and isinstance(x.get('m'), str) and isinstance(x.get('b'), (int, float)):
                d[x['m']] = x['b']
    if isinstance(v.get('dinlenmeBitis'), (int, float)):
        d[HEPSI] = max(d.get(HEPSI) or 0, v['dinlenmeBitis'])
    return d


# ================= HAVUZ =================

class HavuzBos(Exception):
    pass


class AnahtarHavuzu:
    """db: Veritabani; simdi: ms veren işlev; cagiran: .cagir(anahtar, model, sistem, icerik, kip=, **k);
    model: birincil model adını veren işlev; yedekler: yedek model listesini veren işlev."""

    def __init__(self, db, simdi, cagiran, model, ortam_anahtari='', yedekler=None):
        self.db, self.simdi, self.cagiran, self.model = db, simdi, cagiran, model
        self.yedekler = yedekler or (lambda: [])
        self.k = threading.RLock()
        self.kayitlar = {}          # kimlik → {ad, anahtar, acik, eklendi, gecersiz, dinlenme{model:bitiş}, sonHata, ortam, kip}
        self.ist = {}               # kimlik → {istek, basari, sinir, hata, sonKullanim, sonSureMs, sira}
        self.ard = {}               # (kimlik, model) → üst üste kota takılması
        self.modeller = {}          # model → {yogunBitis, yokBitis, ard, basari, yogun, sonHata}
        self.son_model = None       # son başarılı yanıtın modeli
        self._sira = 0              # her kullanımda artar: sıra zamana değil buna bağlı
        self.yuklendi = False
        if ortam_anahtari:
            self.kayitlar[ORTAM_ID] = {'ad': '.env (YZ_ANAHTAR)', 'anahtar': ortam_anahtari, 'acik': True,
                                       'ortam': True, 'eklendi': None, 'dinlenme': {}}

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
                        o = self.kayitlar[ORTAM_ID]
                        for alan in ('gecersiz', 'sonHata', 'kip'):
                            if alan in v:
                                o[alan] = v[alan]
                        o['dinlenme'] = _dinlenme_yukle(v)
                    continue
                if isinstance(v, dict) and bicim_gecerli(v.get('anahtar')):
                    self.kayitlar[kid] = {
                        'ad': str(v.get('ad') or '')[:60], 'anahtar': v['anahtar'], 'acik': v.get('acik') is not False,
                        'eklendi': v.get('eklendi'), 'gecersiz': bool(v.get('gecersiz')),
                        'dinlenme': _dinlenme_yukle(v), 'sonHata': v.get('sonHata'), 'ortam': False,
                        'kip': v.get('kip') if v.get('kip') in KIPLER else None}
            self.yuklendi = True
        return len(self.kayitlar)

    def _durumu_yaz(self, kid):
        k = self.kayitlar.get(kid)
        if not k:
            return
        simdi = self.simdi()
        d = {model_anahtari(m if m != HEPSI else 'hepsi'): {'m': m, 'b': int(b)}
             for m, b in (k.get('dinlenme') or {}).items() if isinstance(b, (int, float)) and b > simdi}
        try:
            self.db.guncelle(YOL + '/' + kid, {'gecersiz': True if k.get('gecersiz') else None,
                                               'dinlenme': d or None, 'dinlenmeBitis': None,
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
                         'gecersiz': False, 'dinlenme': {}, 'sonHata': None, 'ortam': False}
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

    # ---- modeller ----

    def model_sirasi(self) -> list:
        sira = []
        for m in [self.model()] + list(self.yedekler() or []):
            m = str(m or '').strip()
            if m and m not in sira:
                sira.append(m)
        return sira

    def _md(self, model):
        return self.modeller.setdefault(model, {'yogunBitis': None, 'yokBitis': None, 'ard': 0,
                                                'basari': 0, 'yogun': 0, 'sonHata': None})

    def _model_durumu(self, model, simdi) -> str:
        d = self.modeller.get(model) or {}
        if (d.get('yokBitis') or 0) > simdi:
            return 'yok'
        if (d.get('yogunBitis') or 0) > simdi:
            return 'yogun'
        return 'hazir'

    def _model_hatasi(self, model, hata):
        """Yoğunluk / model yok: modelin durumuna yaz (anahtarın suçu değil)."""
        with self.k:
            d = self._md(model)
            d['sonHata'] = str(hata)[:200]
            if hata.tur == 'yogun':
                d['ard'] += 1
                d['yogun'] += 1
                sn = max(yogun_sn(d['ard']), min(YOGUN_TAVAN, hata.bekle_sn or 0))
                d['yogunBitis'] = int(self.simdi() + sn * 1000)
                log.warning('model %s yoğun (Google 503), %d sn yedek modeller kullanılacak', model, sn)
            elif hata.tur == 'model_yok':
                d['yokBitis'] = int(self.simdi() + MODEL_YOK_SN * 1000)
                log.warning('model %s bulunamadı (404); 1 saat atlanacak: %s', model, str(hata)[:120])

    def _model_basari(self, model):
        with self.k:
            d = self._md(model)
            d.update(ard=0, yogunBitis=None, yokBitis=None)
            d['basari'] += 1
            self.son_model = model

    # ---- kullanım ----

    def var_mi(self) -> bool:
        with self.k:
            return any(v.get('acik', True) for v in self.kayitlar.values())

    def sirali_hazir(self, model=None) -> list:
        simdi = self.simdi()
        model = model or self.model()
        with self.k:
            hazir = [kid for kid, v in self.kayitlar.items() if durum_adi(v, simdi, model) == 'hazir']
            return sorted(hazir, key=lambda kid: (self.ist.get(kid, {}).get('sira') or 0, kid))

    def _say(self, kid, alan, n=1):
        d = self.ist.setdefault(kid, {'istek': 0, 'basari': 0, 'sinir': 0, 'hata': 0,
                                      'sonKullanim': None, 'sonSureMs': None})
        d[alan] = d.get(alan, 0) + n
        return d

    def _kullanildi(self, kid):
        with self.k:
            d = self._say(kid, 'istek')
            d['sonKullanim'] = int(self.simdi())
            self._sira += 1
            d['sira'] = self._sira

    def _sonuc_isle(self, kid, hata, model):
        """Bir çağrının sonucunu anahtarın durumuna yansıt. True: başka anahtar denensin."""
        from yz import YzHatasi  # döngüsel içe aktarma olmasın diye burada
        with self.k:
            k = self.kayitlar.get(kid)
            if k is None:
                return True
            if hata is None:
                self._say(kid, 'basari')
                self.ard.pop((kid, model), None)
                dl = k.setdefault('dinlenme', {})
                degisti = k.get('gecersiz') or k.get('sonHata') or model in dl or HEPSI in dl
                dl.pop(model, None)
                dl.pop(HEPSI, None)
                k.update(gecersiz=False, sonHata=None)
                if degisti:
                    self._durumu_yaz(kid)
                return False
            assert isinstance(hata, YzHatasi)
            if hata.tur in ('sinir', 'gunluk'):
                k['sonHata'] = '%s: %s' % (model, str(hata)[:180])
                self._say(kid, 'sinir')
                n = self.ard[(kid, model)] = self.ard.get((kid, model), 0) + 1
                sn = dinlenme_sn(hata.tur, hata.bekle_sn, n, self.simdi())
                k.setdefault('dinlenme', {})[model] = int(self.simdi() + sn * 1000)
                log.warning('anahtar %s %s modelinde kotada (%s), %d sn dinlenecek', kid, model, hata.tur, sn)
                self._durumu_yaz(kid)
                return True
            self._say(kid, 'hata')
            if hata.tur == 'gecersiz':
                k['sonHata'] = str(hata)[:200]
                k['gecersiz'] = True
                log.error('anahtar %s geçersiz/yetkisiz işaretlendi: %s', kid, str(hata)[:120])
                self._durumu_yaz(kid)
                return True
            k['sonHata'] = str(hata)[:200]
            return hata.tur == 'gecici'       # ağ/5xx: başka anahtarla bir şans daha

    def _cagir(self, kid, anahtar, model, sistem, icerik, **k):
        """Anahtarın kimlik doğrulama yoluyla çağır; yol henüz bilinmiyorsa öğren.

        Yeni biçimli anahtarlar (AQ.…) için hangi başlığın gerektiği kesin değil:
        önce x-goog-api-key, Google "geçersiz/yetkisiz" derse aynı istek bir kez
        Authorization: Bearer ile. İşleyen yol anahtara yazılır, sonra hep o kullanılır."""
        from yz import YzHatasi
        with self.k:
            kayit = self.kayitlar.get(kid) or {}
            kip = kayit.get('kip')
        if kip in KIPLER or eski_bicim_mi(anahtar):
            return self.cagiran.cagir(anahtar, model, sistem, icerik, kip=kip or 'anahtar', **k)
        try:
            metin = self.cagiran.cagir(anahtar, model, sistem, icerik, kip='anahtar', **k)
            yeni = 'anahtar'
        except YzHatasi as e:
            if e.tur != 'gecersiz':
                raise
            try:
                metin = self.cagiran.cagir(anahtar, model, sistem, icerik, kip='bearer', **k)
            except YzHatasi as e2:
                raise e if e2.tur == 'gecersiz' else e2
            yeni = 'bearer'
        with self.k:
            if kid in self.kayitlar:
                self.kayitlar[kid]['kip'] = yeni
                self._durumu_yaz(kid)
        log.info('anahtar %s: kimlik doğrulama yolu %s', kid, 'Bearer' if yeni == 'bearer' else 'x-goog-api-key')
        return metin

    def _model_ile(self, model, sistem, icerik, **k) -> str:
        """Bu modelle, hazır anahtarları sırayla dene. Yoğun/model yok → hemen yükselt (model değişsin)."""
        from yz import YzHatasi
        denenen, son = set(), None
        gecici_hak = 1
        while True:
            sira = [kid for kid in self.sirali_hazir(model) if kid not in denenen]
            if not sira:
                break
            kid = sira[0]
            denenen.add(kid)
            with self.k:
                anahtar = self.kayitlar[kid]['anahtar']
            self._kullanildi(kid)
            bas = time.monotonic()
            try:
                metin = self._cagir(kid, anahtar, model, sistem, icerik, **k)
            except YzHatasi as e:
                son = e
                if e.tur in ('yogun', 'model_yok'):
                    self._model_hatasi(model, e)
                    raise
                devam = self._sonuc_isle(kid, e, model)
                if e.tur == 'gecici':
                    if gecici_hak <= 0:
                        raise
                    gecici_hak -= 1
                if not devam:
                    raise
                continue
            with self.k:
                self.ist[kid]['sonSureMs'] = int((time.monotonic() - bas) * 1000)
            self._sonuc_isle(kid, None, model)
            self._model_basari(model)
            return metin
        if son is not None and son.tur == 'diger':
            raise son
        raise YzHatasi(self._bos_mesaji(son, model), gecici=True, tur='havuz')

    def uret(self, sistem, icerik, **k) -> str:
        """Model zinciri × anahtar havuzu. Birincil model yoğun/kotasız/yoksa sıradaki model."""
        from yz import YzHatasi
        simdi = self.simdi()
        zincir = self.model_sirasi()
        with self.k:
            uygun = [m for m in zincir if self._model_durumu(m, simdi) == 'hazir']
            if not uygun:
                # Hepsi yoğun (ya da yok): yoğunluk çabuk geçebilir, bilinen modelleri yine de dene.
                uygun = [m for m in zincir if self._model_durumu(m, simdi) != 'yok'] or zincir
        son, yogun, havuz = None, [], None
        for model in uygun:
            try:
                return self._model_ile(model, sistem, icerik, **k)
            except YzHatasi as e:
                son = e
                if e.tur == 'yogun':
                    yogun.append(model)
                elif e.tur == 'havuz':
                    havuz = havuz or e          # bu modelde anahtar kalmadı: sıradaki model
                elif e.tur in ('model_yok', 'gecici'):
                    pass
                else:
                    raise                        # isteğin kendisi (diger) ya da beklenmeyen
        if yogun:
            raise YzHatasi('Gemini şu an çok yoğun (denenen: %s); biraz sonra yine denenecek' % ', '.join(yogun),
                           gecici=True, tur='yogun')
        if havuz is not None:
            raise havuz
        if son is not None:
            raise son
        raise YzHatasi(self._bos_mesaji(None, zincir[0] if zincir else None), gecici=True, tur='havuz')

    def _bos_mesaji(self, son=None, model=None):
        simdi = self.simdi()
        with self.k:
            if not self.kayitlar:
                return 'havuzda API anahtarı yok (kontrol sayfasından ekle)'
            bitisler = [dinlenme_bitisi(v, model) for v in self.kayitlar.values()
                        if durum_adi(v, simdi, model) == 'dinleniyor']
        ek = (' (son: %s)' % str(son)[:80]) if son is not None else ''
        if bitisler:
            return 'havuzdaki bütün anahtarlar %skotada; ilki %d sn sonra açılıyor%s' % (
                (model + ' için ') if model else '', max(1, (min(bitisler) - simdi) / 1000), ek)
        return 'havuzda kullanılabilir anahtar yok (hepsi geçersiz ya da kapalı)%s' % ek

    def sina(self, kid: str) -> dict:
        """Tek bir anahtarı, durumuna bakmadan dene; model yoğunsa/kotalıysa yedek modellerle.

        Sonuç ayırt edici: anahtar reddedildi mi (geçersiz), yoksa Google tarafı mı
        yoğun / kota mı dolu — "olmadı" deyip anahtarı suçlamasın."""
        from yz import YzHatasi
        with self.k:
            k = self.kayitlar.get(kid)
            if not k:
                raise ValueError('böyle bir anahtar yok')
            anahtar = k['anahtar']
        notlar, turler = [], []
        bas = time.monotonic()
        simdi = self.simdi()
        zincir = [m for m in self.model_sirasi() if self._model_durumu(m, simdi) != 'yok'] or self.model_sirasi()
        for model in zincir:
            self._kullanildi(kid)
            try:
                self._cagir(kid, anahtar, model, 'Yalnız "tamam" yaz.',
                            [{'role': 'user', 'parts': [{'text': 'sınama'}]}], json_cikti=False, en_cok=64)
            except YzHatasi as e:
                turler.append(e.tur)
                if e.tur in ('yogun', 'model_yok'):
                    self._model_hatasi(model, e)
                    notlar.append('%s: %s' % (model, 'yoğun' if e.tur == 'yogun' else 'bulunamadı'))
                    continue
                self._sonuc_isle(kid, e, model)
                if e.tur in ('sinir', 'gunluk', 'gecici'):
                    notlar.append('%s: %s' % (model, 'kota dolu' if e.tur != 'gecici' else 'geçici hata'))
                    continue
                return {'tamam': False, 'tur': e.tur, 'hata': str(e)[:200],
                        'sureMs': int((time.monotonic() - bas) * 1000)}
            sure = int((time.monotonic() - bas) * 1000)
            with self.k:
                self.ist[kid]['sonSureMs'] = sure
            self._sonuc_isle(kid, None, model)
            self._model_basari(model)
            return {'tamam': True, 'model': model, 'birincil': model == zincir[0], 'notlar': notlar, 'sureMs': sure}
        sure = int((time.monotonic() - bas) * 1000)
        if any(t in ('sinir', 'gunluk') for t in turler):
            return {'tamam': False, 'tur': 'sinir', 'anahtarGecerli': True, 'notlar': notlar, 'sureMs': sure,
                    'hata': 'Anahtar geçerli ama kotası dolu (' + '; '.join(notlar) + ')'}
        if any(t == 'yogun' for t in turler):
            return {'tamam': False, 'tur': 'yogun', 'anahtarGecerli': True, 'notlar': notlar, 'sureMs': sure,
                    'hata': 'Anahtar reddedilmedi; Google tarafında modeller şu an yoğun (' + '; '.join(notlar) + ')'}
        return {'tamam': False, 'tur': turler[-1] if turler else 'havuz', 'notlar': notlar, 'sureMs': sure,
                'hata': 'Denenecek model kalmadı (' + '; '.join(notlar) + ')'}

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
        birincil = self.model()
        zincir = self.model_sirasi()
        with self.k:
            liste = []
            for kid, v in sorted(self.kayitlar.items(), key=lambda kv: (not kv[1].get('ortam'), kv[1].get('eklendi') or 0, kv[0])):
                d = self.ist.get(kid, {})
                durum = durum_adi(v, simdi, birincil)
                dl = [{'model': ('hepsi' if m == HEPSI else m), 'bitis': b} for m, b in sorted((v.get('dinlenme') or {}).items())
                      if isinstance(b, (int, float)) and b > simdi]
                liste.append({
                    'id': kid, 'ad': v.get('ad') or '', 'maske': maske(v['anahtar']), 'ortam': bool(v.get('ortam')),
                    'durum': durum, 'acik': v.get('acik', True),
                    'dinlenmeBitis': dinlenme_bitisi(v, birincil) if durum == 'dinleniyor' else None,
                    'dinlenme': dl,
                    'yedekteHazir': durum == 'dinleniyor' and any(durum_adi(v, simdi, m) == 'hazir' for m in zincir[1:]),
                    'sonHata': v.get('sonHata'), 'eklendi': v.get('eklendi'),
                    'istek': d.get('istek', 0), 'basari': d.get('basari', 0), 'sinir': d.get('sinir', 0),
                    'hata': d.get('hata', 0), 'sonKullanim': d.get('sonKullanim'), 'sonSureMs': d.get('sonSureMs'),
                    'kip': v.get('kip'), 'bicim': 'AIza' if eski_bicim_mi(v['anahtar']) else 'yeni'})
            modeller = []
            for i, m in enumerate(zincir):
                md = self.modeller.get(m) or {}
                durum = self._model_durumu(m, simdi)
                modeller.append({'model': m, 'birincil': i == 0, 'durum': durum,
                                 'bitis': md.get('yogunBitis') if durum == 'yogun' else (md.get('yokBitis') if durum == 'yok' else None),
                                 'basari': md.get('basari', 0), 'yogun': md.get('yogun', 0), 'sonHata': md.get('sonHata')})
        sayim = {}
        for x in liste:
            sayim[x['durum']] = sayim.get(x['durum'], 0) + 1
        return {'anahtarlar': liste, 'sayim': sayim, 'toplam': len(liste), 'modeller': modeller,
                'sonModel': self.son_model}
