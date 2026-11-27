#!/usr/bin/env python3
"""Medya sunucusu sınaması — gerçek sunucu SÜRECİNE karşı, uçtan uca.

Google'ın yerinde sahte bir anahtar sunucusu var: OpenSSL'in ürettiği RSA
anahtarlarıyla Firebase biçiminde kimlik belirteçleri imzalıyoruz, sunucu
bunları gerçek hayattaki gibi JWK adresinden çektiği açık anahtarla doğruluyor.
Veritabanının yerinde de istekleri kaydeden sahte bir HTTP sunucusu var
(dış adresin sistem/medyaSunucusu'na yazılması için).

  python3 sinama/test_medya.py         (openssl + requests gerekli)
"""
import base64
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
import erisim  # noqa: E402
import kimlik  # noqa: E402
import medya_sunucusu as M  # noqa: E402

PROJE = 'meridyen-sinama'
T = []
GECICI = tempfile.mkdtemp(prefix='meridyen-medya-')


def ok(ad, k, ayrinti=''):
    T.append((ad, bool(k)))
    print(('  ✓ ' if k else '  ✗ ') + ad + ('' if k else '  — ' + str(ayrinti)[:400]))


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def bos_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------- anahtarlar ve belirteçler ----------------

def anahtar_uret():
    pem = subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048'],
                         capture_output=True, check=True).stdout.decode()
    return erisim.ozel_anahtar_coz(pem)


A1, A2, YABANCI = anahtar_uret(), anahtar_uret(), anahtar_uret()
JWK = {'keys': []}


def jwk_ekle(kid, a):
    JWK['keys'].append({'kty': 'RSA', 'alg': 'RS256', 'use': 'sig', 'kid': kid,
                        'n': b64(a['n'].to_bytes((a['n'].bit_length() + 7) // 8, 'big')),
                        'e': b64(a['e'].to_bytes(3, 'big'))})


jwk_ekle('k1', A1)


def belirtec(uid, a=A1, kid='k1', **degis):
    simdi = int(time.time())
    g = {'iss': 'https://securetoken.google.com/' + PROJE, 'aud': PROJE, 'auth_time': simdi - 100,
         'user_id': uid, 'sub': uid, 'iat': simdi - 10, 'exp': simdi + 3600}
    g.update(degis)
    g = {k: v for k, v in g.items() if v is not None}
    b = {'alg': degis.pop('_alg', 'RS256'), 'kid': kid, 'typ': 'JWT'}
    h = b64(json.dumps(b).encode()) + '.' + b64(json.dumps(g).encode())
    return h + '.' + b64(erisim.rs256_imzala(h.encode(), a))


# ---------------- sahte Google + sahte veritabanı ----------------

DB_YAZIMLARI = []
JWK_ISTEK = [0]


class Sahte(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        JWK_ISTEK[0] += 1
        g = json.dumps(JWK).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(g)))
        self.end_headers()
        self.wfile.write(g)

    def do_PUT(self):
        n = int(self.headers.get('Content-Length', 0))
        DB_YAZIMLARI.append((self.path, self.headers.get('Authorization'), json.loads(self.rfile.read(n))))
        self.send_response(200)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'{}')


sahte = ThreadingHTTPServer(('127.0.0.1', 0), Sahte)
threading.Thread(target=sahte.serve_forever, daemon=True).start()
SAHTE = '127.0.0.1:%d' % sahte.server_address[1]


# ---------------- sunucu süreci ----------------

class Surec:
    def __init__(self, **ek):
        self.port = bos_port()
        self.dizin = os.path.join(GECICI, 'sunucu-%d' % self.port)
        os.makedirs(self.dizin)
        for a in ('medya_sunucusu.py', 'kimlik.py', 'ortam.py', 'erisim.py'):
            shutil.copy(os.path.join(KOK, a), self.dizin)
        self.ortam = dict(os.environ, PORT=str(self.port), MEDYA_DINLE='127.0.0.1', MERIDYEN_PROJE=PROJE,
                          MEDYA_JWK_ADRESI='http://%s/jwk' % SAHTE, MEDYA_DEPO=os.path.join(GECICI, 'depo'),
                          MEDYA_MIN_BOS_MB='0', MEDYA_EN_BUYUK_MB='50', MEDYA_PARCA_MB='1',
                          PYTHONUNBUFFERED='1')
        for a in ('FIREBASE_DATABASE_EMULATOR_HOST', 'MERIDYEN_SERVIS_HESABI', 'MEDYA_GENEL_ADRES',
                  'MERIDYEN_SERVIS_HESABI_DOSYASI', 'GOOGLE_APPLICATION_CREDENTIALS'):
            self.ortam.pop(a, None)
        self.ortam.update(ek)
        self.adres = 'http://127.0.0.1:%d' % self.port
        self.gunluk = open(os.path.join(self.dizin, 'sunucu.log'), 'w')
        self.p = subprocess.Popen([sys.executable, 'medya_sunucusu.py'], cwd=self.dizin, env=self.ortam,
                                  stdout=self.gunluk, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                requests.get(self.adres + '/saglik', timeout=1)
                return
            except requests.RequestException:
                time.sleep(0.1)
        raise RuntimeError('sunucu açılmadı: ' + self.gunlugu())

    def gunlugu(self):
        self.gunluk.flush()
        return open(os.path.join(self.dizin, 'sunucu.log')).read()

    def kapat(self):
        self.p.terminate()
        try:
            return self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return None


def O(uid):
    return {'Authorization': 'Bearer ' + belirtec(uid)}


# ================= 1. kimlik.py (birim) =================

def sinama_kimlik():
    print('\n— kimlik doğrulama')
    istek = [0]

    def getir():
        istek[0] += 1
        return JWK, 3600
    d = kimlik.Dogrulayici(PROJE, getir)
    ok('geçerli belirteç → uid', d.dogrula(belirtec('ali')) == 'ali')
    ok('ikinci doğrulama önbellekten (anahtar yeniden çekilmedi)', d.dogrula(belirtec('ali')) == 'ali' and istek[0] == 1)

    def red(ad, t):
        try:
            d.dogrula(t)
            ok(ad, False, 'kabul edildi')
        except kimlik.KimlikHatasi:
            ok(ad, True)
    simdi = int(time.time())
    red('süresi dolmuş', belirtec('ali', exp=simdi - 5))
    red('başka proje (aud)', belirtec('ali', aud='baska-proje'))
    red('yanlış veren (iss)', belirtec('ali', iss='https://securetoken.google.com/baska'))
    red('gelecekte verilmiş (iat)', belirtec('ali', iat=simdi + 3600))
    red('auth_time yok', belirtec('ali', auth_time=None))
    red('sub boş', belirtec('ali', sub=''))
    red('yabancı anahtarla imzalı', belirtec('ali', a=YABANCI))
    t = belirtec('ali')
    h, g, i = t.split('.')
    g2 = b64(json.dumps(dict(json.loads(base64.urlsafe_b64decode(g + '==')), sub='veli')).encode())
    red('gövdesi değiştirilmiş', h + '.' + g2 + '.' + i)
    hn = b64(json.dumps({'alg': 'none', 'kid': 'k1'}).encode())
    red('alg=none', hn + '.' + g + '.')
    red('çöp', 'abc')
    d._son_cekim -= 61
    once = istek[0]
    red('bilinmeyen kid', belirtec('ali', a=A2, kid='k2'))
    ok('bilinmeyen kid anahtarları bir kez yeniden çekti', istek[0] == once + 1, istek[0] - once)
    for _ in range(20):
        red('uydurma kid yağmuru', belirtec('ali', a=A2, kid='uydurma'))
    ok('...ama en çok dakikada bir (Google\'a istek yağdırılamıyor)', istek[0] == once + 1, istek[0] - once)
    T[:] = [t for t in T if t[0] != 'uydurma kid yağmuru' or not t[1]]
    jwk_ekle('k2', A2)                       # Google anahtar döndürdü
    d._son_cekim -= 61                       # bir dakika geçti
    ok('yeni anahtar yayımlanınca onunla imzalı belirteç geçiyor', d.dogrula(belirtec('ali', a=A2, kid='k2')) == 'ali')
    # imza doğrulayıcı uç durumları
    n, e = A1['n'], A1['e']
    imza = erisim.rs256_imzala(b'mesaj', A1)
    ok('rs256: doğru imza', kimlik.rs256_dogrula(b'mesaj', imza, n, e))
    ok('rs256: başka mesaj', not kimlik.rs256_dogrula(b'mesaJ', imza, n, e))
    ok('rs256: kısa imza', not kimlik.rs256_dogrula(b'mesaj', imza[1:], n, e))
    ok('rs256: n\'den büyük imza', not kimlik.rs256_dogrula(b'mesaj', b'\xff' * len(imza), n, e))


# ================= 2. yardımcılar (birim) =================

def sinama_yardimci():
    print('\n— aralık ve tür')
    ok('bytes=0-9', M.aralik_coz('bytes=0-9', 100) == (0, 9))
    ok('bytes=90-', M.aralik_coz('bytes=90-', 100) == (90, 99))
    ok('bytes=-10 (son 10)', M.aralik_coz('bytes=-10', 100) == (90, 99))
    ok('bytes=-500 (dosyadan uzun)', M.aralik_coz('bytes=-500', 100) == (0, 99))
    ok('bytes=50-500 kırpılır', M.aralik_coz('bytes=50-500', 100) == (50, 99))
    ok('bytes=100- karşılanamaz', M.aralik_coz('bytes=100-', 100) == 'yok')
    ok('bytes=9-3 karşılanamaz', M.aralik_coz('bytes=9-3', 100) == 'yok')
    ok('çoklu aralık yok sayılır (tamamı)', M.aralik_coz('bytes=0-1,5-6', 100) is None)
    ok('video/mp4 satır içi', M.guvenli_tur('video/mp4') == ('video/mp4', False))
    ok('image/jpeg satır içi', M.guvenli_tur('IMAGE/JPEG') == ('image/jpeg', False))
    ok('text/html indirme', M.guvenli_tur('text/html') == ('application/octet-stream', True))
    ok('image/svg+xml indirme (betik çalıştırabilir)', M.guvenli_tur('image/svg+xml')[1])
    ok('application/pdf indirme', M.guvenli_tur('application/pdf')[1])


# ================= 3. uçtan uca =================

def baslat(s, uid, boyut, mime='video/mp4', sid=None):
    g = {'boyut': boyut, 'mime': mime}
    if sid:
        g['sid'] = sid
    return requests.post(s.adres + '/yukle', json=g, headers=O(uid), timeout=10)


def yukle(s, uid, veri, mime='video/mp4', sid=None, parca=1 << 20):
    y = baslat(s, uid, len(veri), mime, sid)
    assert y.status_code == 201, y.text
    id_ = y.json()['id']
    for i in range(0, len(veri), parca):
        r = requests.put(s.adres + '/yukle/%s?ofs=%d' % (id_, i), data=veri[i:i + parca], headers=O(uid), timeout=30)
        assert r.status_code == 200, r.text
    r = requests.post(s.adres + '/yukle/%s/bitir' % id_, headers=O(uid), timeout=10)
    assert r.status_code == 200, r.text
    return id_


def sinama_uctan_uca():
    print('\n— uçtan uca (gerçek süreç)')
    s = Surec()
    try:
        ok('/saglik', requests.get(s.adres + '/saglik').json().get('durum') == 'çalışıyor')
        y = requests.post(s.adres + '/yukle', json={'boyut': 10})
        ok('oturumsuz yükleme 401', y.status_code == 401, y.status_code)
        y = requests.post(s.adres + '/yukle', json={'boyut': 10}, headers={'Authorization': 'Bearer ' + belirtec('ali', a=YABANCI)})
        ok('sahte belirteçle yükleme 401', y.status_code == 401, y.status_code)
        ok('çok büyük dosya 413', baslat(s, 'ali', 51 * 1048576).status_code == 413)
        ok('boş dosya 400', baslat(s, 'ali', 0).status_code == 400)
        ok('başkasının sohbetine bağlamak 400', baslat(s, 'ali', 10, sid='veli_zeynep').status_code == 400)

        veri = os.urandom(3 * 1048576 + 12345)
        y = baslat(s, 'ali', len(veri), sid='ali_veli')
        ok('yükleme başladı (201, parça önerisi)', y.status_code == 201 and y.json()['parca'] == 1048576, y.text)
        id_ = y.json()['id']
        ok('kimlik 24 karakter, URL güvenli', len(id_) == 24 and M.KIMLIK_DESENI.match(id_))
        P = 1048576
        r = requests.put(s.adres + '/yukle/%s?ofs=0' % id_, data=veri[:P], headers=O('ali'))
        ok('1. parça', r.status_code == 200 and r.json()['alinan'] == P, r.text)
        r = requests.put(s.adres + '/yukle/%s?ofs=0' % id_, data=veri[:P], headers=O('ali'))
        ok('aynı parça tekrar → 409 + nereden devam', r.status_code == 409 and r.json()['alinan'] == P, r.text)
        r = requests.put(s.adres + '/yukle/%s?ofs=%d' % (id_, P), data=veri[P:2 * P], headers=O('veli'))
        ok('başkası parça ekleyemez 403', r.status_code == 403, r.status_code)
        r = requests.get(s.adres + '/yukle/' + id_, headers=O('ali'))
        ok('durum: kaç bayt alındı', r.json() == {'alinan': P, 'boyut': len(veri)}, r.text)
        r = requests.get(s.adres + '/m/' + id_)
        ok('bitmemiş dosya okunamaz 404', r.status_code == 404, r.status_code)
        r = requests.post(s.adres + '/yukle/%s/bitir' % id_, headers=O('ali'))
        ok('eksikken bitir → 409', r.status_code == 409 and r.json()['alinan'] == P, r.text)

        # Bağlantı parçanın ortasında kopuyor: yarım parça geri alınmalı
        so = socket.create_connection(('127.0.0.1', s.port))
        so.sendall(('PUT /yukle/%s?ofs=%d HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer %s\r\n'
                    'Content-Length: %d\r\n\r\n' % (id_, P, belirtec('ali'), P)).encode() + veri[P:P + 300000])
        time.sleep(0.3)
        so.close()
        time.sleep(0.5)
        r = requests.get(s.adres + '/yukle/' + id_, headers=O('ali'))
        ok('kopan parça geri alındı (alinan değişmedi)', r.json().get('alinan') == P, r.text)

        for i in range(P, len(veri), P):
            r = requests.put(s.adres + '/yukle/%s?ofs=%d' % (id_, i), data=veri[i:i + P], headers=O('ali'))
            assert r.status_code == 200, r.text
        r = requests.put(s.adres + '/yukle/%s?ofs=%d' % (id_, len(veri)), data=b'x', headers=O('ali'))
        ok('bildirilen boyutu aşan parça 400', r.status_code == 400, r.status_code)
        r = requests.post(s.adres + '/yukle/%s/bitir' % id_, headers=O('ali'))
        ok('bitir', r.status_code == 200 and r.json()['boyut'] == len(veri), r.text)
        r = requests.post(s.adres + '/yukle/%s/bitir' % id_, headers=O('ali'))
        ok('bitir ikinci kez (yanıt kaybolmuştu) → yine 200', r.status_code == 200, r.text)

        r = requests.get(s.adres + '/m/' + id_)
        ok('dosya bayt bayt aynı', r.status_code == 200 and r.content == veri)
        ok('tür, önbellek, nosniff başlıkları', r.headers['Content-Type'] == 'video/mp4' and 'immutable' in r.headers['Cache-Control']
           and r.headers.get('X-Content-Type-Options') == 'nosniff' and r.headers.get('Accept-Ranges') == 'bytes', dict(r.headers))
        ok('CORS: her kaynaktan okunabilir', r.headers.get('Access-Control-Allow-Origin') == '*')
        r = requests.get(s.adres + '/m/' + id_, headers={'Range': 'bytes=1000-1999'})
        ok('Range 206 + doğru bayt', r.status_code == 206 and r.content == veri[1000:2000]
           and r.headers['Content-Range'] == 'bytes 1000-1999/%d' % len(veri), r.headers)
        r = requests.get(s.adres + '/m/' + id_, headers={'Range': 'bytes=-100'})
        ok('son 100 bayt', r.status_code == 206 and r.content == veri[-100:])
        r = requests.get(s.adres + '/m/' + id_, headers={'Range': 'bytes=%d-' % len(veri)})
        ok('dosya dışı aralık 416', r.status_code == 416 and r.headers['Content-Range'] == 'bytes */%d' % len(veri))
        r = requests.head(s.adres + '/m/' + id_)
        ok('HEAD: boyut, gövde yok', r.status_code == 200 and int(r.headers['Content-Length']) == len(veri) and not r.content)
        r = requests.get(s.adres + '/m/' + id_, headers={'If-None-Match': '"%s"' % id_})
        ok('If-None-Match → 304', r.status_code == 304)
        r = requests.options(s.adres + '/yukle', headers={'Origin': 'https://localhost', 'Access-Control-Request-Method': 'PUT'})
        ok('CORS ön kontrolü (OPTIONS) 204 + Authorization izinli', r.status_code == 204
           and 'Authorization' in r.headers.get('Access-Control-Allow-Headers', ''))
        ok('geçersiz kimlik 404', requests.get(s.adres + '/m/../../etc/passwd').status_code == 404
           and requests.get(s.adres + '/m/kisa').status_code == 404)

        # Aynı bağlantıda: gövdesi okunmadan reddedilen istekten sonra bağlantı bozulmamalı
        with requests.Session() as o:
            r1 = o.put(s.adres + '/yukle/%s?ofs=0' % ('A' * 24), data=b'z' * 5000, headers=O('ali'))
            r2 = o.get(s.adres + '/saglik')
            ok('reddedilen gövde sonraki isteği bozmuyor (keep-alive)', r1.status_code == 404 and r2.status_code == 200, (r1.status_code, r2.status_code))

        # Tehlikeli tür: indirme olarak, sandbox ile
        html = yukle(s, 'ali', b'<script>alert(1)</script>', mime='text/html')
        r = requests.get(s.adres + '/m/' + html)
        ok('HTML dosyası satır içi GÖSTERİLMİYOR', r.headers['Content-Type'] == 'application/octet-stream'
           and r.headers.get('Content-Disposition') == 'attachment' and 'sandbox' in r.headers.get('Content-Security-Policy', ''), dict(r.headers))

        # Silme yetkisi
        r = requests.delete(s.adres + '/m/' + id_)
        ok('oturumsuz silme 401', r.status_code == 401)
        r = requests.delete(s.adres + '/m/' + id_, headers=O('zeynep'))
        ok('ilgisiz kullanıcı silemez 403', r.status_code == 403)
        r = requests.delete(s.adres + '/m/' + id_, headers=O('veli'))
        ok('sohbetin öbür katılımcısı silebilir (kaybolan mesaj)', r.status_code == 200 and r.json()['silindi'])
        ok('silinen dosya 404', requests.get(s.adres + '/m/' + id_).status_code == 404)
        r = requests.delete(s.adres + '/m/' + id_, headers=O('veli'))
        ok('olmayanı silmek de 200 (yinelenebilir)', r.status_code == 200 and not r.json()['silindi'])
        ok('sahibi kendi dosyasını siler', requests.delete(s.adres + '/m/' + html, headers=O('ali')).json()['silindi'])
        d2 = yukle(s, 'ali', b'abc', mime='image/png')
        ok('sohbetsiz dosyayı başkası silemez', requests.delete(s.adres + '/m/' + d2, headers=O('veli')).status_code == 403)

        # İptal
        y = baslat(s, 'ali', 100)
        iid = y.json()['id']
        ok('yarım yüklemeyi başkası iptal edemez', requests.delete(s.adres + '/yukle/' + iid, headers=O('veli')).status_code == 403)
        ok('sahibi iptal eder', requests.delete(s.adres + '/yukle/' + iid, headers=O('ali')).status_code == 200)
        ok('iptal edilen yükleme yok', requests.get(s.adres + '/yukle/' + iid, headers=O('ali')).status_code == 404)

        # Aynı konuma iki parça aynı anda: biri kazanmalı, dosya bozulmamalı
        v = os.urandom(2 * 1048576)
        iid = baslat(s, 'ali', len(v)).json()['id']
        sonuc = []

        def gonder(p):
            sonuc.append(requests.put(s.adres + '/yukle/%s?ofs=0' % iid, data=p, headers=O('ali')).status_code)
        a, b = v[:1048576], os.urandom(1048576)
        th = [threading.Thread(target=gonder, args=(x,)) for x in (a, b)]
        [t.start() for t in th]
        [t.join() for t in th]
        r = requests.get(s.adres + '/yukle/' + iid, headers=O('ali')).json()
        ok('eşzamanlı aynı konum: biri 200 biri 409, alinan tek parça', sorted(sonuc) == [200, 409] and r['alinan'] == 1048576, (sonuc, r))

        # Kişi başı yarım yükleme sınırı
        ids = [baslat(s, 'can', 10).status_code for _ in range(21)]
        ok('kişi başı en çok 20 yarım yükleme (21. → 429)', ids[:20] == [201] * 20 and ids[20] == 429, ids[-3:])
        s1 = requests.get(s.adres + '/saglik').json()
        ok('sağlık: dosya sayısı', s1['dosya'] == 1 and s1['enBuyukMb'] == 50, s1)
    finally:
        k = s.kapat()
        ok('SIGTERM ile düzgün kapandı', k == 0, (k, s.gunlugu()[-500:]))


def sinama_disk_ve_temizlik():
    print('\n— disk sınırı, yarım yükleme temizliği')
    s = Surec(MEDYA_MIN_BOS_MB=str(10 ** 9))
    try:
        ok('disk dolmak üzereyken 507', baslat(s, 'ali', 10).status_code == 507)
    finally:
        s.kapat()
    s = Surec()
    iid = baslat(s, 'ali', 100).json()['id']
    s.kapat()
    s = Surec(MEDYA_YARIM_OMUR_SAAT='0.00001')
    try:
        time.sleep(0.2)
        ok('eski yarım yükleme açılışta temizlendi', requests.get(s.adres + '/yukle/' + iid, headers=O('ali')).status_code == 404)
    finally:
        s.kapat()


def sinama_yayin():
    print('\n— dış adresin veritabanına yazılması')
    del DB_YAZIMLARI[:]
    s = Surec(FIREBASE_DATABASE_EMULATOR_HOST=SAHTE, MERIDYEN_DB_NS='meridyen-830fb-default-rtdb')
    try:
        time.sleep(1)
        ok('adres yokken hiçbir şey yazılmıyor', not DB_YAZIMLARI, DB_YAZIMLARI)
        with open(os.path.join(s.dizin, '.genel-adres'), 'w') as f:
            f.write('https://ornek-tunel.trycloudflare.com/\n')     # tünel betiği böyle yazıyor
        son = time.time() + 20
        while not DB_YAZIMLARI and time.time() < son:
            time.sleep(0.3)
        ok('tünel adresi gelince yazıldı', bool(DB_YAZIMLARI))
        if DB_YAZIMLARI:
            yol, _, g = DB_YAZIMLARI[-1]
            ok('yol ve içerik', yol.startswith('/sistem/medyaSunucusu.json') and 'ns=meridyen-830fb-default-rtdb' in yol
               and g['url'] == 'https://ornek-tunel.trycloudflare.com' and g['ts'] == {'.sv': 'timestamp'}, DB_YAZIMLARI[-1])
        ok('sağlıkta da görünüyor', requests.get(s.adres + '/saglik').json()['genelAdres'] == 'https://ornek-tunel.trycloudflare.com')
    finally:
        s.kapat()


def sinama_kopyalar():
    print('\n— ortak dosyalar')
    bildirim = os.path.join(os.path.dirname(KOK), 'sunucu')
    for a in ('ortam.py', 'erisim.py'):
        k = os.path.join(bildirim, a)
        if os.path.exists(k):
            ok('%s bildirim sunucusundakiyle aynı' % a,
               hashlib.sha256(open(k, 'rb').read()).digest() == hashlib.sha256(open(os.path.join(KOK, a), 'rb').read()).digest())


if __name__ == '__main__':
    try:
        for f in (sinama_kimlik, sinama_yardimci, sinama_uctan_uca, sinama_disk_ve_temizlik, sinama_yayin, sinama_kopyalar):
            try:
                f()
            except Exception:
                ok(f.__name__ + ' çöktü', False, traceback.format_exc())
    finally:
        shutil.rmtree(GECICI, ignore_errors=True)
    gecen = sum(1 for _, k in T if k)
    print('\n%s (%d/%d)' % ('TUMU GECTI' if gecen == len(T) else 'BASARISIZ', gecen, len(T)))
    sys.exit(0 if gecen == len(T) else 1)
