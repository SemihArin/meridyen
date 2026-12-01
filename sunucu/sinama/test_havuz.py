#!/usr/bin/env python3
"""API anahtar havuzu — saf sınama (ağ yok; sahte veritabanı, sahte model, sahte saat).

  python3 sinama/test_havuz.py
"""
import copy
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import havuz as H  # noqa: E402
import yz as Y  # noqa: E402

T = []


def ok(ad, kosul, ayrinti=''):
    T.append((ad, bool(kosul)))
    print(('  ✓ ' if kosul else '  ✗ ') + ad + ('' if kosul or not ayrinti else '  — ' + repr(ayrinti)[:300]))


class SahteDb:
    """Realtime Database'in yol mantığı: oku/yaz/sil/guncelle (çok yollu, None = sil)."""

    def __init__(self):
        self.kok = {}
        self.yazimlar = 0

    def _parca(self, yol):
        return [p for p in yol.strip('/').split('/') if p]

    def oku(self, yol, shallow=False):
        d = self.kok
        for p in self._parca(yol):
            if not isinstance(d, dict) or p not in d:
                return None
            d = d[p]
        if shallow and isinstance(d, dict):
            return {k: True for k in d}
        return copy.deepcopy(d)

    def yaz(self, yol, deger):
        self.yazimlar += 1
        p = self._parca(yol)
        d = self.kok
        for x in p[:-1]:
            d = d.setdefault(x, {})
        if deger is None:
            d.pop(p[-1], None)
        else:
            d[p[-1]] = copy.deepcopy(deger)

    def sil(self, yol):
        self.yaz(yol, None)

    def guncelle(self, yol, yollar):
        for alt, v in yollar.items():
            self.yaz((yol.strip('/') + '/' + alt).strip('/'), v)


class Saat:
    def __init__(self):
        self.ms = 1_800_000_000_000

    def __call__(self):
        return self.ms

    def ilerle(self, sn):
        self.ms += sn * 1000


class SahteModel:
    """Anahtara göre davranır: 'KOTA'→429 (RetryInfo), 'GUN'→günlük 429, 'BOZUK'→geçersiz,
    'AG'→ağ hatası, 'ISTEK'→isteğin kendisi hatalı (400)."""

    def __init__(self):
        self.cagrilar = []
        self.kipler = []
        self.kota_bitti = set()
        self.yogun = set()          # bu modeller 503 "high demand"
        self.yok = set()            # bu modeller 404
        self.kota_model = set()     # (anahtar, model) kotada

    def cagir(self, anahtar, model, sistem, icerik, **k):
        self.cagrilar.append((anahtar, model))
        self.kipler.append((anahtar, k.get('kip')))
        if model in self.yok:
            raise Y.YzHatasi('404 NOT_FOUND models/%s is not found' % model, tur='model_yok', kod=404)
        if model in self.yogun:
            raise Y.YzHatasi('503 UNAVAILABLE This model is currently experiencing high demand.', gecici=True,
                             tur='yogun', kod=503)
        if (anahtar, model) in self.kota_model:
            raise Y.YzHatasi('429 RESOURCE_EXHAUSTED', gecici=True, tur='sinir', bekle_sn=30, kod=429)
        if 'YALNIZBEARER' in anahtar and k.get('kip') != 'bearer':
            raise Y.YzHatasi('401 UNAUTHENTICATED Expected OAuth 2 access token', tur='gecersiz', kod=401)
        if 'BOZUK' in anahtar:
            raise Y.YzHatasi('400 INVALID_ARGUMENT API key not valid', tur='gecersiz', kod=400)
        if 'KOTA' in anahtar or anahtar in self.kota_bitti:
            raise Y.YzHatasi('429 RESOURCE_EXHAUSTED', gecici=True, tur='sinir', bekle_sn=30, kod=429)
        if 'GUN' in anahtar:
            raise Y.YzHatasi('429 günlük', gecici=True, tur='gunluk', kod=429)
        if 'AG' in anahtar:
            raise Y.YzHatasi('ağ: ConnectionError', gecici=True, tur='gecici')
        if 'ISTEK' in anahtar:
            raise Y.YzHatasi('400 içerik engellendi', tur='diger', kod=400)
        return 'yanıt:' + anahtar[-4:]


def anahtar(etiket, n=0):
    """Biçimi gerçeğe benzer; son 4 harf (maske) etikete göre farklı."""
    return 'AIzaSy' + 'x' * 20 + '%s%03d' % (etiket, n)


def isit(h, etiket):
    """Bu etiketli anahtarı "az önce kullanıldı" yap: sırada en sona düşsün (sıra kesin olsun)."""
    for kid, v in h.kayitlar.items():
        if etiket in v['anahtar']:
            h._sira += 1
            d = h._say(kid, 'istek', 0)
            d['sonKullanim'] = h.simdi()
            d['sira'] = h._sira


def kur(ortam='', yedekler=None):
    db, saat, m = SahteDb(), Saat(), SahteModel()
    h = H.AnahtarHavuzu(db, saat, m, lambda: 'gemini-2.5-flash', ortam, yedekler=lambda: list(yedekler or []))
    return db, saat, m, h


print('Google hata gövdesi ayrıştırma')
govde_429 = {'error': {'code': 429, 'status': 'RESOURCE_EXHAUSTED', 'message': 'quota', 'details': [
    {'@type': 'type.googleapis.com/google.rpc.QuotaFailure',
     'violations': [{'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'}]},
    {'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '37s'}]}}
ok('429 → sinir, 37 sn', Y.gemini_hatasi_coz(429, govde_429)[:2] == ('sinir', 37.0))
g = json.loads(json.dumps(govde_429))
g['error']['details'][0]['violations'][0]['quotaId'] = 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'
ok('günlük kota → gunluk', Y.gemini_hatasi_coz(429, g)[0] == 'gunluk')
ok('ondalıklı retryDelay', Y._sure_sn('1.5s') == 1.5 and Y._sure_sn('x') is None)
gec = {'error': {'code': 400, 'status': 'INVALID_ARGUMENT', 'message': 'API key not valid. Please pass a valid API key.',
                 'details': [{'@type': 'type.googleapis.com/google.rpc.ErrorInfo', 'reason': 'API_KEY_INVALID'}]}}
ok('API_KEY_INVALID → gecersiz', Y.gemini_hatasi_coz(400, gec)[0] == 'gecersiz')
ok('403 PERMISSION_DENIED → gecersiz', Y.gemini_hatasi_coz(403, {'error': {'status': 'PERMISSION_DENIED'}})[0] == 'gecersiz')
ok('503 UNAVAILABLE → yoğun (model)', Y.gemini_hatasi_coz(503, {'error': {'status': 'UNAVAILABLE'}})[0] == 'yogun')
ok('502/504 → geçici', Y.gemini_hatasi_coz(502, None)[0] == 'gecici' and Y.gemini_hatasi_coz(504, None)[0] == 'gecici')
ok('başka 400 (istek) → diger, anahtar suçlanmaz',
   Y.gemini_hatasi_coz(400, {'error': {'status': 'INVALID_ARGUMENT', 'message': 'contents is empty'}})[0] == 'diger')
ok('gövde bozuk → çökmez', Y.gemini_hatasi_coz(500, None)[0] == 'yogun' and Y.gemini_hatasi_coz(429, 'x')[0] == 'sinir')

print('saf yardımcılar')
ok('maske tam anahtarı göstermez', H.maske('AIzaSyABCDEFGHIJKLMNOP1234') == 'AIza…1234')
ok('kısa değer tamamen gizli', H.maske('abc') == '•••')
ok('biçim', H.bicim_gecerli(anahtar('A')) and not H.bicim_gecerli('kısa') and not H.bicim_gecerli('AIza boşluklu anahtar 123456'))
ok('satırlara böl: satır/virgül/boşluk, tırnak, tekrar',
   H.satirlara_bol(' "a1" \n b2, c3;a1\n\n') == ['a1', 'b2', 'c3'])
ok('kimlik anahtarı içermez, kararlı', H.anahtar_kimligi(anahtar('A')) == H.anahtar_kimligi(anahtar('A'))
   and anahtar('A')[6:] not in H.anahtar_kimligi(anahtar('A')))
ok('dinlenme: Google süresi', H.dinlenme_sn('sinir', 30, 1) == 30)
ok('dinlenme: süre yoksa 60 → 120 → 240, tavan 1 sa',
   [H.dinlenme_sn('sinir', None, n) for n in (1, 2, 3, 9)] == [60, 120, 240, 3600])
ok('günlük: 1 sa → 2 sa …, tavan 12 sa', [H.dinlenme_sn('gunluk', None, n) for n in (1, 2, 9)] == [3600, 7200, 43200])
ok('Google çok kısa derse en az 5 sn', H.dinlenme_sn('sinir', 0.2, 1) == 5)

print('ekleme / silme / kalıcılık')
db, saat, m, h = kur(ortam=anahtar('ORTAM'))
r = h.ekle('\n'.join([anahtar('A'), anahtar('B'), anahtar('A'), 'kisa', anahtar('ORTAM')]), 'hesap 1')
ok('2 eklendi, 2 tekrar (biri .env), 1 hatalı', (len(r['eklenen']), r['tekrar'], r['hatali']) == (2, 2, 1), r)
kayit = db.oku(H.YOL)
ok('veritabanında (ortam anahtarı YAZILMADI)', len(kayit) == 2 and all(v['anahtar'] != anahtar('ORTAM') for v in kayit.values()))
oz = json.dumps(h.ozet(), ensure_ascii=False)
ok('özet tam anahtar içermiyor', anahtar('A') not in oz and anahtar('B') not in oz and anahtar('ORTAM') not in oz)
ok('özette .env üyesi işaretli, başta', h.ozet()['anahtarlar'][0]['ortam'] is True)
try:
    h.sil(H.ORTAM_ID)
    ok('.env anahtarı silinemez', False)
except ValueError:
    ok('.env anahtarı silinemez', True)
h2 = H.AnahtarHavuzu(db, saat, m, lambda: 'gemini-2.5-flash')
h2.yukle()
ok('yeniden yüklemede anahtarlar geri geliyor', len(h2.kayitlar) == 2 and h2.kayitlar[r['eklenen'][0]]['ad'] == 'hesap 1')
h.sil(r['eklenen'][1])
ok('sil: veritabanından da', len(db.oku(H.YOL)) == 1)
db.yaz(H.YOL + '/bozuk', {'anahtar': 'kısa'})
h2.yukle()
ok('bozuk kayıt yüklenmez, silinen gider', set(h2.kayitlar) == {r['eklenen'][0]})

print('dağıtım ve geçiş')
db, saat, m, h = kur()
h.ekle('\n'.join(anahtar('IYI', i) for i in range(3)))
for _ in range(9):
    h.uret('s', [])
    saat.ilerle(1)
kullanim = {}
for a, _ in m.cagrilar:
    kullanim[a] = kullanim.get(a, 0) + 1
ok('9 istek 3 anahtara eşit (3/3/3)', sorted(kullanim.values()) == [3, 3, 3], kullanim)
ok('model her çağrıda havuzdan', all(md == 'gemini-2.5-flash' for _, md in m.cagrilar))
db, saat, m, h = kur()
h.ekle('\n'.join(anahtar('ESIT', i) for i in range(3)))
for _ in range(6):
    h.uret('s', [])                 # saat HİÇ ilerlemiyor: aynı milisaniyede 6 istek
k_ = [a for a, _ in m.cagrilar]
ok('aynı milisaniyede gelen istekler de eşit dağılıyor (2/2/2)', sorted(k_.count(x) for x in set(k_)) == [2, 2, 2], k_)

db, saat, m, h = kur()
h.ekle('\n'.join([anahtar('KOTA'), anahtar('BOZUK'), anahtar('IYI')]))
isit(h, 'IYI')                      # önce kotalı ve geçersiz denensin
m.cagrilar.clear()
y = h.uret('s', [])
ok('üç anahtar sırayla denendi', [a for a, _ in m.cagrilar] [-1] == anahtar('IYI') and len(m.cagrilar) == 3, m.cagrilar)
ok('kotalı ve geçersiz atlanıp AYNI istekte iyiye geçildi', y.startswith('yanıt:') and m.cagrilar[-1][0] == anahtar('IYI'),
   m.cagrilar)
d = {x['maske']: x for x in h.ozet()['anahtarlar']}
ok('kotalı: dinleniyor (30 sn)', d[H.maske(anahtar('KOTA'))]['durum'] == 'dinleniyor'
   and d[H.maske(anahtar('KOTA'))]['dinlenmeBitis'] == saat() + 30000)
ok('bozuk: geçersiz', d[H.maske(anahtar('BOZUK'))]['durum'] == 'gecersiz')
ok('durum veritabanına yazıldı (dinlenme model başına)', any(v.get('gecersiz') for v in db.oku(H.YOL).values())
   and any((v.get('dinlenme') or {}).get('gemini-2_5-flash', {}).get('m') == 'gemini-2.5-flash'
           for v in db.oku(H.YOL).values()), db.oku(H.YOL))
m.cagrilar.clear()
h.uret('s', [])
ok('sonraki istekte kotalı/geçersize HİÇ gidilmedi', [a for a, _ in m.cagrilar] == [anahtar('IYI')], m.cagrilar)
saat.ilerle(31)
m.cagrilar.clear()
h.uret('s', [])
h.uret('s', [])
ok('dinlenme bitince yeniden sıraya girdi', anahtar('KOTA') in [a for a, _ in m.cagrilar])
h3 = H.AnahtarHavuzu(db, saat, m, lambda: 'gemini-2.5-flash')
h3.yukle()
ok('geçersizlik yeniden başlatmada kalıcı', {x['durum'] for x in h3.ozet()['anahtarlar']} >= {'gecersiz'})

print('üst üste kota: dinlenme uzuyor; başarı sıfırlıyor')
db, saat, m, h = kur()
h.ekle(anahtar('TEK'))
kid = list(h.kayitlar)[0]
m.kota_bitti.add(anahtar('TEK'))
for i in range(3):
    try:
        h.uret('s', [])
    except Y.YzHatasi:
        pass
    saat.ms = H.dinlenme_bitisi(h.kayitlar[kid], 'gemini-2.5-flash') + 1
ok('3 kez kotada → sayaç 3', h.ard[(kid, 'gemini-2.5-flash')] == 3)
m.kota_bitti.clear()
h.uret('s', [])
ok('başarı: sayaç sıfır, dinlenme ve son hata temiz', (kid, 'gemini-2.5-flash') not in h.ard
   and not h.kayitlar[kid]['dinlenme'] and h.kayitlar[kid]['sonHata'] is None)

print('hepsi kullanılamazken açıklayıcı hata')
db, saat, m, h = kur()
try:
    h.uret('s', [])
    ok('boş havuz hata vermeli', False)
except Y.YzHatasi as e:
    ok('boş havuz: "anahtar yok", geçici', 'API anahtarı yok' in str(e) and e.gecici)
h.ekle(anahtar('KOTA'))
try:
    h.uret('s', [])
except Y.YzHatasi:
    pass
try:
    h.uret('s', [])
    ok('hepsi kotada hata vermeli', False)
except Y.YzHatasi as e:
    ok('hepsi kotada: kaç sn sonra açılacağı', 'kotada' in str(e) and 'sn sonra' in str(e), str(e))
db, saat, m, h = kur()
h.ekle(anahtar('BOZUK'))
try:
    h.uret('s', [])
except Y.YzHatasi as e:
    ok('hepsi geçersiz: söyleniyor', 'geçersiz' in str(e), str(e))

print('ağ hatası, istek hatası, kapatma, sınama')
db, saat, m, h = kur()
h.ekle('\n'.join([anahtar('AG'), anahtar('IYI')]))
isit(h, 'IYI')
m.cagrilar.clear()
ok('ağ hatasında bir kez başka anahtar', h.uret('s', []).startswith('yanıt:') and len(m.cagrilar) == 2, m.cagrilar)
ok('ağ hatası anahtarı geçersiz saymadı', all(x['durum'] == 'hazir' for x in h.ozet()['anahtarlar']))
db, saat, m, h = kur()
h.ekle('\n'.join([anahtar('ISTEK'), anahtar('IYI')]))
isit(h, 'IYI')
m.cagrilar.clear()
try:
    h.uret('s', [])
    ok('istek hatası yükselmeli', False)
except Y.YzHatasi as e:
    ok('isteğin kendisi hatalıysa başka anahtar denenmez', e.tur == 'diger' and len(m.cagrilar) == 1)
db, saat, m, h = kur()
h.ekle('\n'.join([anahtar('IYI', 1), anahtar('IYI', 2)]))
k1, k2 = sorted(h.kayitlar, key=lambda k: h.kayitlar[k]['anahtar'])
h.ac(k1, False)
m.cagrilar.clear()
for _ in range(3):
    h.uret('s', [])
ok('kapatılan anahtar kullanılmaz', {a for a, _ in m.cagrilar} == {anahtar('IYI', 2)})
ok('kapatma kalıcı', db.oku(H.YOL + '/' + k1 + '/acik') is False)
h.kayitlar[k2]['gecersiz'] = True
r = h.sina(k2)
ok('sına başarılı → geçersizlik kalkar', r['tamam'] and not h.kayitlar[k2]['gecersiz'])
h.ekle(anahtar('BOZUK', 7))
kb = [k for k, v in h.kayitlar.items() if 'BOZUK' in v['anahtar']][0]
r = h.sina(kb)
ok('sına başarısız → tür ve hata', not r['tamam'] and r['tur'] == 'gecersiz' and h.kayitlar[kb]['gecersiz'])
ok('var_mi: açık anahtar varsa', h.var_mi())
db2, saat2, m2, h2 = kur()
h2.ekle(anahtar('IYI', 5))
kg = list(h2.kayitlar)[0]
h2.kayitlar[kg]['gecersiz'] = True
h2._say(kg, 'istek', 0)['sonKullanim'] = saat2()
ok('yoklama: aralık dolmadan sınamaz', h2.gecersizleri_yokla(1800) == 0 and h2.kayitlar[kg]['gecersiz'])
saat2.ilerle(1801)
ok('yoklama: aralık dolunca sınar, düzelen havuza döner', h2.gecersizleri_yokla(1800) == 1 and not h2.kayitlar[kg]['gecersiz'])
for k in list(h.kayitlar):
    h.ac(k, False)
ok('var_mi: hepsi kapalıysa hayır', not h.var_mi())

print('yarış: yeniden yükleme sırasında eklenen anahtar kaybolmamalı')
import threading  # noqa: E402
db, saat, m, h = kur()
h.ekle(anahtar('ILK'))
asil_oku = db.oku
yaris = {}


def gecikmeli_oku(yol, shallow=False):
    eski = asil_oku(yol, shallow)          # veri okundu (ekleme ÖNCESİ)
    if yol == H.YOL and 'bitti' not in yaris:
        yaris['bitti'] = True
        t = threading.Thread(target=lambda: h.ekle(anahtar('YARIS')))
        t.start()
        t.join(0.3)                         # kilit yoksa ekleme bu arada biter
    return eski


db.oku = gecikmeli_oku
h.yukle()
db.oku = asil_oku
for _ in range(30):
    if any('YARIS' in v['anahtar'] for v in h.kayitlar.values()):
        break
    time.sleep(0.05)
ok('yükleme sırasında eklenen anahtar bellekte duruyor', any('YARIS' in v['anahtar'] for v in h.kayitlar.values()),
   [v['anahtar'][-8:] for v in h.kayitlar.values()])
ok('ve veritabanında', any('YARIS' in v['anahtar'] for v in (db.oku(H.YOL) or {}).values()))

print('yeni biçim anahtarlar (AQ.…)')
AQ = 'AQ.Ab8RN6Kq' + 'Zx' * 30 + '.dE-f_9'
AQB = 'AQ.Ab8YALNIZBEARER' + 'Q' * 40 + '.Zz'
AQX = 'AQ.Ab8BOZUK' + 'W' * 40
ok('AQ. biçimi (nokta, uzun) kabul', H.bicim_gecerli(AQ) and H.bicim_gecerli('AQ.' + 'a' * 600))
ok('başlığa zarar verecek karakter reddedilir', not H.bicim_gecerli('AQ.Ab8' + 'x' * 30 + '\r\nX: y')
   and not H.bicim_gecerli('AQ.Ab8' + 'x' * 30 + ' boşluk') and not H.bicim_gecerli('AQ.' + 'a' * 3000))
ok('AQ. maskesi', H.maske(AQ) == 'AQ.A…-f_9')
ok('yapıştırırken noktalar bölünmez', H.satirlara_bol(AQ + '\n' + AQB) == [AQ, AQB])
ok('eski biçim tanıma', H.eski_bicim_mi('AIzaSyX') and not H.eski_bicim_mi(AQ))
db, saat, m, h = kur()
r_ = h.ekle('\n'.join([AQ, AQB]))
ok('iki AQ. anahtar eklendi', len(r_['eklenen']) == 2 and r_['hatali'] == 0, r_)
kq = {v['anahtar']: kid for kid, v in h.kayitlar.items()}
m.kipler.clear()
ok('AQ. normal: x-goog-api-key ile çalışıyor', h.sina(kq[AQ])['tamam'] and m.kipler == [(AQ, 'anahtar')], m.kipler)
ok('yolu öğrendi: anahtar', h.kayitlar[kq[AQ]]['kip'] == 'anahtar')
m.kipler.clear()
ok('AQ. yalnız Bearer: önce anahtar, sonra Bearer, çalışıyor', h.sina(kq[AQB])['tamam']
   and m.kipler == [(AQB, 'anahtar'), (AQB, 'bearer')], m.kipler)
ok('yolu öğrendi: bearer, geçersiz SAYILMADI', h.kayitlar[kq[AQB]]['kip'] == 'bearer' and not h.kayitlar[kq[AQB]].get('gecersiz'))
ok('öğrenilen yol veritabanında', db.oku(H.YOL + '/' + kq[AQB] + '/kip') == 'bearer')
m.kipler.clear()
for _ in range(4):
    h.uret('s', [])
ok('sonraki çağrılar tek denemede, doğru yolla', sorted(set(m.kipler)) == sorted({(AQ, 'anahtar'), (AQB, 'bearer')})
   and len(m.kipler) == 4, m.kipler)
h4 = H.AnahtarHavuzu(db, saat, m, lambda: 'gemini-2.5-flash')
h4.yukle()
ok('yol yeniden başlatmada kalıcı', h4.kayitlar[kq[AQB]]['kip'] == 'bearer')
ok('özette yol ve biçim', {x['maske']: (x['kip'], x['bicim']) for x in h.ozet()['anahtarlar']}[H.maske(AQB)] == ('bearer', 'yeni'))
h.ekle(AQX)
kx = [k for k, v in h.kayitlar.items() if v['anahtar'] == AQX][0]
m.kipler.clear()
r_ = h.sina(kx)
ok('iki yol da reddederse: geçersiz, ASIL (ilk) hata', not r_['tamam'] and h.kayitlar[kx]['gecersiz']
   and m.kipler == [(AQX, 'anahtar'), (AQX, 'bearer')] and 'API key not valid' in r_['hata'], (m.kipler, r_))
db, saat, m, h = kur()
h.ekle(anahtar('BOZUK'))
m.kipler.clear()
h.sina(list(h.kayitlar)[0])
ok('eski biçim (AIza) Bearer\'a hiç düşmez', m.kipler == [(anahtar('BOZUK'), 'anahtar')], m.kipler)

print('model zinciri: yoğunluk (503), model yok (404), kota model başına')
ok('503 high demand → yogun', Y.gemini_hatasi_coz(503, {'error': {'code': 503, 'status': 'UNAVAILABLE',
   'message': 'This model is currently experiencing high demand. Spikes in demand are usually temporary.'}})[0] == 'yogun')
ok('404 → model_yok', Y.gemini_hatasi_coz(404, {'error': {'status': 'NOT_FOUND', 'message': 'models/x is not found'}})[0] == 'model_yok')
ok('500 → yoğun (belge: model değiştir)', Y.gemini_hatasi_coz(500, {'error': {'status': 'INTERNAL'}})[0] == 'yogun')
ok('günlük kota: Pasifik gece yarısına kadar (00:00 PST → 24 sa)',
   abs(H.dinlenme_sn('gunluk', None, 1, 1764576000000) - (24 * 3600 + 60)) < 2)
ok('günlük kota: 16:00 PST → 8 sa', abs(H.dinlenme_sn('gunluk', None, 1, 1764633600000) - (8 * 3600 + 60)) < 2)
YED = ['gemini-flash-latest', 'gemini-2.5-flash-lite']
db, saat, m, h = kur(yedekler=YED)
h.ekle('\n'.join([anahtar('IYI', 1), anahtar('IYI', 2)]))
m.yogun.add('gemini-2.5-flash')
m.cagrilar.clear()
y = h.uret('s', [])
ok('birincil yoğun: AYNI istekte yedek modelle yanıt', y.startswith('yanıt:') and
   [md for _, md in m.cagrilar] == ['gemini-2.5-flash', 'gemini-flash-latest'], m.cagrilar)
ok('yoğunlukta başka ANAHTAR denenmedi (anahtarın suçu değil)', len(m.cagrilar) == 2)
ok('anahtarlar yoğunluktan etkilenmedi', all(x['durum'] == 'hazir' and not x['sonHata'] for x in h.ozet()['anahtarlar']))
mz = {x['model']: x for x in h.ozet()['modeller']}
ok('birincil yoğun 30 sn', mz['gemini-2.5-flash']['durum'] == 'yogun' and mz['gemini-2.5-flash']['bitis'] == saat() + 30000)
ok('son model yedek', h.ozet()['sonModel'] == 'gemini-flash-latest')
m.cagrilar.clear()
h.uret('s', [])
ok('yoğun süre içinde birincile HİÇ gidilmedi', [md for _, md in m.cagrilar] == ['gemini-flash-latest'], m.cagrilar)
saat.ilerle(31)
m.yogun.clear()
m.cagrilar.clear()
h.uret('s', [])
ok('süre dolunca birincil yeniden denendi ve düzeldi', [md for _, md in m.cagrilar] == ['gemini-2.5-flash']
   and {x['model']: x['durum'] for x in h.ozet()['modeller']}['gemini-2.5-flash'] == 'hazir')
m.yogun.add('gemini-2.5-flash')
for _ in range(2):
    h.uret('s', [])
    saat.ms = h.modeller['gemini-2.5-flash']['yogunBitis'] + 1
ok('üst üste yoğun: 30 → 60 sn', h.modeller['gemini-2.5-flash']['ard'] == 2)
m.yogun.update(['gemini-2.5-flash', 'gemini-flash-latest', 'gemini-2.5-flash-lite'])
m.cagrilar.clear()
try:
    h.uret('s', [])
    ok('hepsi yoğun hata vermeli', False)
except Y.YzHatasi as e:
    ok('hepsi yoğun: "çok yoğun", geçici, denenen modeller yazıyor', e.tur == 'yogun' and e.gecici
       and 'yoğun' in str(e) and 'gemini-2.5-flash-lite' in str(e), str(e))
m.cagrilar.clear()
try:
    h.uret('s', [])
except Y.YzHatasi:
    pass
ok('hepsi yoğun kayıtlıyken bile yine HEPSİ denenir (geçebilir)', len(m.cagrilar) == 3, m.cagrilar)
m.yogun.clear()

db, saat, m, h = kur(yedekler=['gemini-yok-model', 'gemini-2.5-flash-lite'])
h.ekle(anahtar('IYI'))
m.yogun.add('gemini-2.5-flash')
m.yok.add('gemini-yok-model')
m.cagrilar.clear()
ok('404 model atlanıp sıradakiyle yanıt', h.uret('s', []).startswith('yanıt:')
   and [md for _, md in m.cagrilar] == ['gemini-2.5-flash', 'gemini-yok-model', 'gemini-2.5-flash-lite'], m.cagrilar)
m.cagrilar.clear()
saat.ilerle(31)
m.yogun.clear()
m.kota_model.add((anahtar('IYI'), 'gemini-2.5-flash'))
h.uret('s', [])
ok('bulunamayan model 1 saat hiç denenmiyor', 'gemini-yok-model' not in [md for _, md in m.cagrilar], m.cagrilar)
ok('özet: bulunamadı', {x['model']: x['durum'] for x in h.ozet()['modeller']}['gemini-yok-model'] == 'yok')

print('kota model başına: tek anahtar, flash dolu → flash-lite ile devam')
db, saat, m, h = kur(yedekler=['gemini-2.5-flash-lite'])
h.ekle(anahtar('TEK'))
kid = list(h.kayitlar)[0]
m.kota_model.add((anahtar('TEK'), 'gemini-2.5-flash'))
m.cagrilar.clear()
ok('aynı anahtar yedek modelde yanıt verdi', h.uret('s', []).startswith('yanıt:')
   and m.cagrilar == [(anahtar('TEK'), 'gemini-2.5-flash'), (anahtar('TEK'), 'gemini-2.5-flash-lite')], m.cagrilar)
a = h.ozet()['anahtarlar'][0]
ok('anahtar birincilde dinleniyor, yedekte hazır', a['durum'] == 'dinleniyor' and a['yedekteHazir']
   and [x['model'] for x in a['dinlenme']] == ['gemini-2.5-flash'], a)
m.cagrilar.clear()
h.uret('s', [])
ok('dinlenme süresince birincil denenmeden yedek', m.cagrilar == [(anahtar('TEK'), 'gemini-2.5-flash-lite')], m.cagrilar)
h5 = H.AnahtarHavuzu(db, saat, m, lambda: 'gemini-2.5-flash', yedekler=lambda: ['gemini-2.5-flash-lite'])
h5.yukle()
ok('model başına dinlenme yeniden başlatmada kalıcı',
   H.dinlenme_bitisi(h5.kayitlar[kid], 'gemini-2.5-flash') > saat() and H.dinlenme_bitisi(h5.kayitlar[kid], 'gemini-2.5-flash-lite') == 0)
db.yaz(H.YOL + '/' + kid, {'anahtar': anahtar('TEK'), 'dinlenmeBitis': saat() + 50_000})
h5.yukle()
ok('eski kayıt (dinlenmeBitis) bütün modellere uygulanır',
   all(H.durum_adi(h5.kayitlar[kid], saat(), md) == 'dinleniyor' for md in ('gemini-2.5-flash', 'gemini-2.5-flash-lite')))

print('sına: yoğunluk/kota anahtarı suçlamıyor')
db, saat, m, h = kur(yedekler=['gemini-2.5-flash-lite'])
h.ekle(anahtar('IYI'))
kid = list(h.kayitlar)[0]
m.yogun.add('gemini-2.5-flash')
r_ = h.sina(kid)
ok('birincil yoğun → yedekle çalışıyor', r_['tamam'] and r_['model'] == 'gemini-2.5-flash-lite' and r_['birincil'] is False
   and 'yoğun' in ' '.join(r_['notlar']), r_)
m.yogun.add('gemini-2.5-flash-lite')
r_ = h.sina(kid)
ok('hepsi yoğun → tamam değil AMA anahtar geçerli, tür yoğun', r_['tamam'] is False and r_['anahtarGecerli']
   and r_['tur'] == 'yogun' and 'reddedilmedi' in r_['hata'], r_)
ok('yoğunluk anahtarı geçersiz/dinlenmede yapmadı', h.ozet()['anahtarlar'][0]['durum'] == 'hazir')
m.yogun.clear()
m.kota_model.update({(anahtar('IYI'), 'gemini-2.5-flash'), (anahtar('IYI'), 'gemini-2.5-flash-lite')})
r_ = h.sina(kid)
ok('her modelde kota → "geçerli ama kotası dolu"', r_['tamam'] is False and r_['anahtarGecerli'] and r_['tur'] == 'sinir', r_)
h.ekle(anahtar('BOZUK'))
kb = [k for k, v in h.kayitlar.items() if 'BOZUK' in v['anahtar']][0]
r_ = h.sina(kb)
ok('gerçekten geçersiz → reddedildi, yedek model denenmez', r_['tamam'] is False and not r_.get('anahtarGecerli')
   and r_['tur'] == 'gecersiz', r_)

kotu = [a for a, k in T if not k]
print('\n  %d BAŞARISIZ / %d' % (len(kotu), len(T)) if kotu else '\n  TUMU GECTI (%d)' % len(T))
sys.exit(1 if kotu else 0)
