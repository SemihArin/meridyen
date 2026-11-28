"""Firebase kimlik belirtecini (ID token) doğrular — saf Python.

Uygulama, yükleme isteğine kullanıcının Firebase oturum belirtecini koyuyor
(`auth.currentUser.getIdToken()`). Sunucu bunun gerçekten Google tarafından
Meridyen projesi için verildiğini, süresinin dolmadığını ve kime ait
olduğunu kendisi doğruluyor; Firebase'in gizli anahtarı GEREKMİYOR.

Belirteç RS256 ile imzalı bir JWT. Google'ın açık anahtarları JWK olarak
yayımlanıyor; imza doğrulaması RSASSA-PKCS1-v1_5 (SHA-256) — bu iş tek bir
modüler üs alma ve bir karşılaştırma. Firebase'in tarif ettiği denetimler:
alg=RS256, kid bilinen bir anahtar, aud=proje, iss=securetoken/proje,
exp gelecekte, iat ve auth_time geçmişte, sub boş değil.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time

JWK_ADRESI = 'https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com'
_SHA256_ONEK = bytes.fromhex('3031300d060960864801650304020105000420')
SAAT_PAYI_SN = 300      # cihaz saatleri arasındaki makul fark
YENIDEN_CEKME_SN = 60


class KimlikHatasi(Exception):
    pass


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def rs256_dogrula(mesaj: bytes, imza: bytes, n: int, e: int) -> bool:
    """RSASSA-PKCS1-v1_5 SHA-256 imza doğrulaması."""
    k = (n.bit_length() + 7) // 8
    if len(imza) != k:
        return False
    s = int.from_bytes(imza, 'big')
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, 'big')
    t = _SHA256_ONEK + hashlib.sha256(mesaj).digest()
    if k < len(t) + 11:
        return False
    beklenen = b'\x00\x01' + b'\xff' * (k - len(t) - 3) + b'\x00' + t
    return hmac.compare_digest(em, beklenen)


class Dogrulayici:
    """Google'ın açık anahtarlarını önbellekleyip belirteç doğrular.
    getir: () -> (jwk_sozlugu, gecerlilik_sn) — sınamada sahtesi veriliyor."""

    def __init__(self, proje: str, getir=None):
        self.proje = proje
        self._getir = getir or _google_jwk_getir
        self._anahtarlar = {}
        self._bitis = 0.0
        self._son_cekim = 0.0
        self._kilit = threading.Lock()
        self._onbellek = {}          # belirteç -> (uid, exp): her parça isteğinde yeniden doğrulamayalım

    def _anahtar(self, kid: str):
        with self._kilit:
            simdi = time.time()
            # Bilinmeyen kid: Google anahtar döndürmüş olabilir, yeniden çek —
            # ama en çok dakikada bir: uydurma kid'li belirteç yağdıran biri her
            # isteğinde sunucuya Google'a istek attırmasın.
            if simdi > self._bitis or (kid not in self._anahtarlar and simdi - self._son_cekim > YENIDEN_CEKME_SN):
                self._son_cekim = simdi
                try:
                    veri, omur = self._getir()
                except Exception:
                    # Google'a o an ulaşılamıyor (DNS/modem): elde anahtar varsa
                    # onlarla devam et, birkaç dakika sonra yeniden dene. Eskiden
                    # süre ilerlemediği için HER istek kilit altında 30 sn'lik bir
                    # çekim deniyor, saatlik belirtecini yenileyen herkes 503 alıyordu.
                    if not self._anahtarlar:
                        raise
                    self._bitis = simdi + 300
                    return self._anahtarlar.get(kid)
                self._anahtarlar = {k['kid']: (int.from_bytes(_b64(k['n']), 'big'), int.from_bytes(_b64(k['e']), 'big'))
                                    for k in veri.get('keys', []) if k.get('kty') == 'RSA' and k.get('kid')}
                self._bitis = simdi + max(60, min(omur, 6 * 3600))
            return self._anahtarlar.get(kid)

    def dogrula(self, belirtec: str, simdi: float | None = None) -> str:
        """Geçerliyse kullanıcının uid'ini döndürür, değilse KimlikHatasi."""
        simdi = time.time() if simdi is None else simdi
        o = self._onbellek.get(belirtec)
        if o and o[1] > simdi:
            return o[0]
        try:
            h64, g64, i64 = belirtec.split('.')
            baslik, govde, imza = json.loads(_b64(h64)), json.loads(_b64(g64)), _b64(i64)
        except Exception:
            raise KimlikHatasi('belirteç çözülemedi')
        if baslik.get('alg') != 'RS256':
            raise KimlikHatasi('beklenmeyen imza türü')
        anahtar = self._anahtar(str(baslik.get('kid')))
        if anahtar is None:
            raise KimlikHatasi('bilinmeyen imza anahtarı')
        if not rs256_dogrula((h64 + '.' + g64).encode('ascii'), imza, *anahtar):
            raise KimlikHatasi('imza geçersiz')
        if govde.get('aud') != self.proje:
            raise KimlikHatasi('başka bir projenin belirteci')
        if govde.get('iss') != 'https://securetoken.google.com/' + self.proje:
            raise KimlikHatasi('belirteci veren yanlış')
        exp = govde.get('exp')
        if not isinstance(exp, (int, float)) or exp <= simdi:
            raise KimlikHatasi('belirtecin süresi dolmuş')
        for alan in ('iat', 'auth_time'):
            v = govde.get(alan)
            if not isinstance(v, (int, float)) or v > simdi + SAAT_PAYI_SN:
                raise KimlikHatasi('belirteç zamanı geçersiz (%s)' % alan)
        uid = govde.get('sub')
        if not isinstance(uid, str) or not uid or len(uid) > 128:
            raise KimlikHatasi('kullanıcı kimliği yok')
        if len(self._onbellek) > 2000:
            self._onbellek = {k: v for k, v in self._onbellek.items() if v[1] > simdi}
        self._onbellek[belirtec] = (uid, exp)
        return uid


def _google_jwk_getir():
    import requests
    y = requests.get(JWK_ADRESI, timeout=(10, 20))
    y.raise_for_status()
    omur = 3600
    for parca in y.headers.get('Cache-Control', '').split(','):
        parca = parca.strip()
        if parca.startswith('max-age='):
            try:
                omur = int(parca[8:])
            except ValueError:
                pass
    return y.json(), omur
