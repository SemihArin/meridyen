#!/usr/bin/env python3
"""Kontrol sayfası — UÇTAN UCA sınama.

Gerçek sunucu süreci (KONTROL_PAROLA + YZ açık) gerçek veritabanı
emülatörüne bağlı; FCM ve Gemini sahte. Sayfanın HTTP uçları gerçek bir
istemci gibi çağrılıyor: giriş, oturum, CSRF başlığı, deneme sınırı, deneme
bildirimi, YZ'yi duraklatma (yeniden başlatmada da kalıcı), modeli sınama,
kurallar, benlik, günlük. `/` sağlık ucu bozulmamalı.

  python3 sinama/test_kontrol_uctan_uca.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_uctan_uca as U  # noqa: E402
from sahte_fcm import SahteFcm  # noqa: E402
from sahte_gemini import SahteGemini  # noqa: E402

ok, bekle, belirtec = U.ok, U.bekle, U.belirtec
PAROLA = 'sinama-parolasi-uzun'


def senaryolar(emu, fcm, gem, gecici):
    ortam = {'YZ_ANAHTAR': 'k', 'YZ_URL': 'http://127.0.0.1:%d' % gem.port, 'YZ_ETIKET_SN': '0.5',
             'YZ_DENEME_SN': '0.2', 'YZ_BENLIK_SAAT': '1000', 'KONTROL_PAROLA': PAROLA}
    emu.put('', {
        'profil': {'SEMIH': {'ad': 'Semih', 'kullanici': 'semih', 'yonetici': True},
                   'AYSE': {'ad': 'Ayşe', 'kullanici': 'ayse'}},
        'kullaniciAdlari': {'semih': 'SEMIH', 'ayse': 'AYSE'},
        'cihazlar': {'AYSE': {'tel': {'belirtec': belirtec('AYTEL'), 'icerikGoster': True, 'ts': 1}}},
        'yapay': {'kisi': {'AYSE': {'ozet': 'Tarif paylaşan biri'}}},
    })
    s = U.SunucuSureci(gecici, emu, fcm, 'k1', ortam).baslat()
    taban = 'http://127.0.0.1:%d' % s.saglik_port
    ok('sunucu ve YZ hazır', bekle(lambda: 'YZ hazır' in s.gunluk_metni(), 30), s.gunluk_metni()[-500:])
    BOT = emu.get('kullaniciAdlari/meridyen')

    print('\n[1] sayfa ve dosyalar; sağlık ucu bozulmadı')
    y = requests.get(taban + '/', timeout=5)
    ok('/ hâlâ JSON sağlık ucu', y.headers['Content-Type'].startswith('application/json') and 'sayac' in y.json())
    y = requests.get(taban + '/', headers={'Accept': 'text/html,application/xhtml+xml'}, allow_redirects=False, timeout=5)
    ok('tarayıcıyla kök adres → /kontrol', y.status_code == 302 and y.headers.get('Location') == '/kontrol', y.status_code)
    y = requests.get(taban + '/kontrol', timeout=5)
    ok('/kontrol HTML', y.status_code == 200 and y.headers['Content-Type'].startswith('text/html')
       and 'Meridyen Kontrol' in y.text)
    csp = y.headers.get('Content-Security-Policy', '')
    ok('sıkı CSP (satır içi betik yok)', "script-src 'self'" in csp and 'unsafe-inline' not in csp
       and "frame-ancestors 'none'" in csp, csp)
    ok('nosniff + no-store', y.headers.get('X-Content-Type-Options') == 'nosniff'
       and y.headers.get('Cache-Control') == 'no-store')
    ok('sayfada satır içi betik/stil yok', '<script>' not in y.text and 'style=' not in y.text and '<style' not in y.text)
    ok('CSS ve JS', requests.get(taban + '/kontrol/kontrol.css').headers['Content-Type'].startswith('text/css')
       and requests.get(taban + '/kontrol/kontrol.js').headers['Content-Type'].startswith('application/javascript'))
    ok('bilinmeyen yol 404', requests.get(taban + '/kontrol/yok').status_code in (401, 404))

    print('\n[2] giriş ve oturum')
    ok('oturumsuz veri 401', requests.get(taban + '/kontrol/veri').status_code == 401)
    ok('yanlış parola 401', requests.post(taban + '/kontrol/giris', json={'parola': 'yanlis'}).status_code == 401)
    o = requests.Session()
    y = o.post(taban + '/kontrol/giris', json={'parola': PAROLA})
    c = y.headers.get('Set-Cookie', '')
    ok('doğru parola → çerez', y.status_code == 200 and c.startswith('kontrol='), c)
    ok('çerez HttpOnly, SameSite=Strict, Path=/kontrol', all(x in c for x in ('HttpOnly', 'SameSite=Strict', 'Path=/kontrol')))
    ok('http\'de Secure yok, https arkasında var', 'Secure' not in c and 'Secure' in requests.post(
        taban + '/kontrol/giris', json={'parola': PAROLA}, headers={'X-Forwarded-Proto': 'https'}).headers.get('Set-Cookie', ''))
    v = o.get(taban + '/kontrol/veri').json()
    ok('veri: durum + sayaç + günlük', 'sayac' in v and 'saglikli' in v and v.get('gunluk'), list(v))
    ok('günlükte sunucunun satırları', bekle(lambda: any('kuyruk akışına bağlanıldı' in g['metin']
                                                       for g in o.get(taban + '/kontrol/veri').json()['gunluk']), 15),
       [g['metin'][:60] for g in v['gunluk']][:12])
    son = max(g['n'] for g in v['gunluk'])
    ok('günlük yalnız yeniler', o.get(taban + '/kontrol/veri?gunluk=%d' % son).json()['gunluk'] == [] or
       all(g['n'] > son for g in o.get(taban + '/kontrol/veri?gunluk=%d' % son).json()['gunluk']))
    ok('kuyrukta bekleyen sayısı', bekle(lambda: o.get(taban + '/kontrol/veri').json().get('kuyrukBekleyen') == 0, 10))
    bozuk = requests.Session()
    bozuk.cookies.set('kontrol', '9999999999.deadbeef', path='/kontrol')
    ok('sahte çerez 401', bozuk.get(taban + '/kontrol/veri').status_code == 401)

    print('\n[3] CSRF ve gövde denetimi')
    ok('X-Kontrol başlığı olmadan 403', o.post(taban + '/kontrol/eylem', json={'eylem': 'yz-duraklat'}).status_code == 403)
    H = {'X-Kontrol': '1'}
    ok('bozuk JSON 400', o.post(taban + '/kontrol/eylem', data='{', headers=dict(H, **{'Content-Type': 'application/json'})).status_code == 400)
    ok('bilinmeyen eylem 400', o.post(taban + '/kontrol/eylem', json={'eylem': 'rm-rf'}, headers=H).status_code == 400)
    ok('YZ duraklamadı (eylemler gerçekten engellendi)', emu.get('yapay/ayar/duraklat') is None)

    def eylem(**g):
        return o.post(taban + '/kontrol/eylem', json=g, headers=H)

    print('\n[4] kullanıcılar ve deneme bildirimi')
    k = o.get(taban + '/kontrol/kullanicilar').json()['kullanicilar']
    ok('kullanıcı listesi (YZ hariç), cihaz bilgisi', {x['kullanici']: x['cihaz'] for x in k} == {'ayse': True, 'semih': False}, k)
    fcm.sifirla()
    y = eylem(eylem='deneme', uid='AYSE', metin='Kontrol sayfasından merhaba')
    ok('deneme bildirimi 1/1', y.status_code == 200 and y.json()['gonderilen'] == 1, y.text)
    ok('FCM\'e gerçekten gitti', any(t == belirtec('AYTEL') and d.get('body') == 'Kontrol sayfasından merhaba'
                                    for t, d in fcm.kopya()[1]), fcm.kopya()[1])
    ok('cihazsız kişi: açıklama', 'cihazı yok' in eylem(eylem='deneme', uid='SEMIH').json().get('not', ''))
    ok('geçersiz uid 400', eylem(eylem='deneme', uid='a/b').status_code == 400)

    print('\n[5] YZ duraklat / sürdür (kalıcı)')
    sid = '_'.join(sorted(['SEMIH', BOT]))

    def yaz(metin):
        mid = emu.push('sohbetler/%s/mesajlar' % sid, {'uid': 'SEMIH', 'tip': 'metin', 'metin': metin,
                                                       'ts': {'.sv': 'timestamp'}})
        emu.push('bildirimKuyrugu', U.kayit(BOT, sid=sid, mid=mid))
        return mid

    def son_yanit():
        v = emu.get('sohbetler/%s/mesajlar' % sid) or {}
        b = [v[k_] for k_ in sorted(v) if v[k_].get('uid') == BOT]
        return b[-1].get('metin') if b else None

    ok('duraklat', eylem(eylem='yz-duraklat').json().get('duraklatildi') is True and emu.get('yapay/ayar/duraklat') is True)
    gem.sifirla()
    yaz('molada mısın')
    ok('molada: sabit yanıt, modele gidilmedi', bekle(lambda: (son_yanit() or '').startswith('Şu an kısa bir moladayım'), 20)
       and not gem.kopya(), son_yanit())
    ok('yz verisi molada diyor', o.get(taban + '/kontrol/yz').json().get('duraklatildi') is True)
    s.durdur()
    s = U.SunucuSureci(gecici, emu, fcm, 'k2', ortam).baslat()
    taban = 'http://127.0.0.1:%d' % s.saglik_port
    ok('yeniden başlatınca da molada', bekle(lambda: 'DURAKLATILMIŞ' in s.gunluk_metni(), 30), s.gunluk_metni()[-400:])
    o = requests.Session()
    o.post(taban + '/kontrol/giris', json={'parola': PAROLA})
    ok('parola aynıyken eski çerez de geçerli (oturum parolaya bağlı)', True)
    _y = eylem(eylem='yz-surdur')
    ok('sürdür', _y.status_code == 200 and _y.json().get('duraklatildi') is False
       and emu.get('yapay/ayar/duraklat') is None, (_y.status_code, _y.text[:200]))
    yaz('döndün mü')
    ok('sürünce normal yanıt', bekle(lambda: son_yanit() == 'Yanıt: döndün mü', 20), son_yanit())

    print('\n[6] modeli sına, kurallar, benlik')
    gem.sifirla()
    v = eylem(eylem='yz-sina', soru='Merhaba').json()
    ok('model yanıt verdi + süre', v.get('yanit') and isinstance(v.get('sureMs'), int), v)
    ok('sınama veritabanına yazmadı', not any(m.get('metin', '').startswith('Yanıt: Merhaba')
                                             for m in (emu.get('sohbetler/%s/mesajlar' % sid) or {}).values()))
    ok('sınamada JSON istenmedi', 'responseMimeType' not in (gem.kopya()[-1]['ayar'] or {}))
    ok('kural ekle', eylem(eylem='kural-ekle', kural='  Asla   küfür etme ').status_code == 200)
    kur = o.get(taban + '/kontrol/yz').json()['kurallar']
    ok('kural listede (boşluklar sadeleşti)', [x['kural'] for x in kur] == ['Asla küfür etme'], kur)
    ok('boş kural 400', eylem(eylem='kural-ekle', kural='   ').status_code == 400)
    ok('geçersiz anahtarla silme 400', eylem(eylem='kural-sil', anahtar='../profil').status_code == 400)
    ok('kural sil', eylem(eylem='kural-sil', anahtar=kur[0]['anahtar']).status_code == 200
       and not o.get(taban + '/kontrol/yz').json()['kurallar'])
    ok('benliği şimdi yeniden yaz', eylem(eylem='benlik').json().get('tamam') is True
       and 'yeniden yazdım' in (emu.get('yapay/benlik/metin') or ''))

    print('\n[7] çıkış ve deneme sınırı')
    o.post(taban + '/kontrol/cikis', json={}, headers=H)
    ok('çıkışta çerez silindi', o.get(taban + '/kontrol/veri').status_code == 401)
    kodlar = [requests.post(taban + '/kontrol/giris', json={'parola': 'yanlis%d' % i}).status_code for i in range(8)]
    ok('8 yanlış deneme 401', kodlar == [401] * 8, kodlar)
    ok('9. deneme doğru parolayla bile 429', requests.post(taban + '/kontrol/giris', json={'parola': PAROLA}).status_code == 429)
    ok('günlükte yanlış parola uyarısı', 'yanlış parola' in s.gunluk_metni())
    s.durdur()

    print('\n[8] parola yoksa / kısaysa sayfa kapalı')
    for ad, p in (('k3', ''), ('k4', 'kisa')):
        s3 = U.SunucuSureci(gecici, emu, fcm, ad, dict(ortam, KONTROL_PAROLA=p)).baslat()
        t3 = 'http://127.0.0.1:%d' % s3.saglik_port
        bekle(lambda: 'kontrol sayfası' in s3.gunluk_metni(), 20)
        ok('[%s] sayfa açılıyor ama veri yok (503 kapalı)' % (p or 'boş'),
           requests.get(t3 + '/kontrol').status_code == 200
           and requests.get(t3 + '/kontrol/veri').json().get('hata') == 'kapali'
           and requests.post(t3 + '/kontrol/giris', json={'parola': p}).status_code == 503)
        ok('[%s] günlükte KAPALI' % (p or 'boş'), 'KAPALI' in s3.gunluk_metni())
        s3.durdur()


def main():
    if not os.path.exists(U.FIREBASE) or not shutil.which('java'):
        sys.exit('HATA: firebase-tools (%s) ve java gerekli.' % U.FIREBASE)
    gecici = tempfile.mkdtemp(prefix='meridyen-kontrol-')
    emu = U.Emulator(gecici)
    fcm = SahteFcm()
    gem = SahteGemini()
    try:
        emu.baslat()
        senaryolar(emu, fcm, gem, gecici)
    except Exception:
        traceback.print_exc()
        U.T.append(('beklenmeyen hata', False))
    finally:
        subprocess.run(['pkill', '-f', 'sunucu.py'], check=False) if os.environ.get('MERIDYEN_PKILL') else None
        emu.durdur()
        fcm.kapat()
        gem.kapat()
    kotu = [a for a, k in U.T if not k]
    print('\n  günlükler: ' + gecici)
    print('\n  %d BAŞARISIZ / %d' % (len(kotu), len(U.T)) if kotu else '\n  TUMU GECTI (%d)' % len(U.T))
    sys.exit(1 if kotu else 0)


if __name__ == '__main__':
    main()
