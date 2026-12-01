#!/usr/bin/env python3
"""API anahtar havuzu — UÇTAN UCA (gerçek sunucu + emülatör + sahte Gemini/FCM).

Sunucu .env'de HİÇ anahtar olmadan başlıyor; her şey kontrol sayfasından:
anahtar ekleme (toplu, sınamalı), YZ'nin kendiliğinden açılması, kotalı
anahtarın dinlenmeye, geçersizin devre dışına alınması, iyi anahtarlara
dağıtım, kapatma/silme, model/sınır ayarı, yeniden başlatmada kalıcılık.
Tam anahtar hiçbir yanıtta ve günlükte görünmemeli.

  python3 sinama/test_havuz_uctan_uca.py
"""
import json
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
PAROLA = 'havuz-sinama-parolasi'
IYI1 = 'AIzaSyIYIBIR_aaaaaaaaaaaaaaaaaaaaaa01'
IYI2 = 'AIzaSyIYIIKI_bbbbbbbbbbbbbbbbbbbbbb02'
LIMIT = 'AIzaSyLIMITKEY_cccccccccccccccccccc03'
GEC = 'AIzaSyGECERSIZKEY_dddddddddddddddddd04'
GUN = 'AIzaSyGUNLUKKEY_eeeeeeeeeeeeeeeeeeee05'
HEPSI = (IYI1, IYI2, LIMIT, GEC, GUN)
AQ1 = 'AQ.Ab8RN6KqYENIBICIM' + 'Zx' * 20 + '.dE-f_9'          # yeni biçim, x-goog-api-key ile
AQ2 = 'AQ.Ab8BEARERKEY' + 'Qw' * 24 + '.Zz'                    # yeni biçim, yalnız Bearer kabul


def senaryolar(emu, fcm, gem, gecici):
    ortam = {'YZ_ANAHTAR': '', 'GEMINI_API_KEY': '', 'YZ_URL': 'http://127.0.0.1:%d' % gem.port,
             'YZ_ETIKET_SN': '0.5', 'YZ_DENEME_SN': '0.1', 'YZ_BENLIK_SAAT': '1000', 'KONTROL_PAROLA': PAROLA}
    emu.put('', {'profil': {'SEMIH': {'ad': 'Semih', 'kullanici': 'semih', 'yonetici': True}},
                 'kullaniciAdlari': {'semih': 'SEMIH'},
                 'cihazlar': {'SEMIH': {'tel': {'belirtec': belirtec('SEMTEL'), 'icerikGoster': True, 'ts': 1}}}})
    s = U.SunucuSureci(gecici, emu, fcm, 'h1', ortam).baslat()
    taban = ['http://127.0.0.1:%d' % s.saglik_port]
    o = requests.Session()
    H = {'X-Kontrol': '1'}

    def giris():
        o.cookies.clear()
        return o.post(taban[0] + '/kontrol/giris', json={'parola': PAROLA}).status_code == 200

    def eylem(**g):
        return o.post(taban[0] + '/kontrol/eylem', json=g, headers=H)

    def havuz():
        return o.get(taban[0] + '/kontrol/havuz').json()

    def durumlar():
        return {a['maske']: a['durum'] for a in havuz()['anahtarlar']}

    def m(a):
        return a[:4] + '…' + a[-4:]

    print('\n[1] anahtarsız başlangıç')
    ok('sunucu "anahtar bekliyor"', bekle(lambda: 'YZ anahtar bekliyor' in s.gunluk_metni(), 20), s.gunluk_metni()[-400:])
    ok('YZ hesabı henüz AÇILMADI', emu.get('kullaniciAdlari/meridyen') is None)
    ok('giriş', giris())
    v = havuz()
    ok('havuz boş, sayfa açık', v.get('acik') and v.get('toplam') == 0 and v.get('yzDurum') == 'anahtar bekliyor', v)
    ok('yz verisi de "anahtar bekliyor"', o.get(taban[0] + '/kontrol/yz').json().get('durum') == 'anahtar bekliyor')

    print('\n[2] toplu ekleme + sınama → YZ kendiliğinden açılıyor')
    r = eylem(eylem='anahtar-ekle', anahtarlar='\n'.join(HEPSI) + '\n' + IYI1 + '\nbozuk', ad='hesaplar', sina=True)
    v = r.json()
    ok('5 eklendi, 1 tekrar, 1 hatalı', r.status_code == 200 and (len(v['eklenen']), v['tekrar'], v['hatali']) == (5, 1, 1), v)
    sn = v.get('sinama') or {}
    ok('sınama: 2 iyi geçti, 3 geçmedi', sorted(x['tamam'] for x in sn.values()) == [False, False, False, True, True], sn)
    ok('yanıtta tam anahtar YOK', not any(a in r.text for a in HEPSI))
    d = durumlar()
    ok('durumlar: iyi hazır, limit dinleniyor, geçersiz geçersiz, günlük dinleniyor',
       d.get(m(IYI1)) == 'hazir' and d.get(m(IYI2)) == 'hazir' and d.get(m(LIMIT)) == 'dinleniyor'
       and d.get(m(GEC)) == 'gecersiz' and d.get(m(GUN)) == 'dinleniyor', d)
    lim = [a for a in havuz()['anahtarlar'] if a['maske'] == m(LIMIT)][0]
    ok('limit: Google\'ın dediği ~30 sn dinlenme', 20_000 < lim['dinlenmeBitis'] - U.simdi_ms() <= 31_000, lim)
    gun = [a for a in havuz()['anahtarlar'] if a['maske'] == m(GUN)][0]
    ok('günlük kota: en az 1 saat dinlenme', gun['dinlenmeBitis'] - U.simdi_ms() > 3_500_000, gun)
    ok('geçersizin son hatası görünüyor', 'API key not valid' in ([a for a in havuz()['anahtarlar'] if a['maske'] == m(GEC)][0]['sonHata'] or ''))
    ok('YZ hesabı açıldı (beklemeden)', bekle(lambda: isinstance(emu.get('kullaniciAdlari/meridyen'), str), 10))
    BOT = emu.get('kullaniciAdlari/meridyen')
    ok('veritabanında anahtarlar (yapay/ayar/anahtarlar)', len(emu.get('yapay/ayar/anahtarlar') or {}) == 5)

    print('\n[3] sohbet yanıtları yalnız iyi anahtarlara, eşit dağılarak')
    sid = '_'.join(sorted(['SEMIH', BOT]))
    gem.sifirla()

    def yaz(metin):
        mid = emu.push('sohbetler/%s/mesajlar' % sid, {'uid': 'SEMIH', 'tip': 'metin', 'metin': metin,
                                                       'ts': {'.sv': 'timestamp'}})
        emu.push('bildirimKuyrugu', U.kayit(BOT, sid=sid, mid=mid))
        return mid

    def yanitlar():
        v_ = emu.get('sohbetler/%s/mesajlar' % sid) or {}
        return [v_[k]['metin'] for k in sorted(v_) if v_[k].get('uid') == BOT]

    for i in range(4):
        yaz('mesaj %d' % i)
        bekle(lambda: len(yanitlar()) == i + 1, 15)
    ok('4 mesaja 4 yanıt', yanitlar() == ['Yanıt: mesaj %d' % i for i in range(4)], yanitlar())
    kul = [i['anahtar'] for i in gem.kopya() if 'kimlik metnini' not in i['sistem']]
    ok('kotalı/geçersiz anahtara hiç gidilmedi', set(kul) <= {IYI1, IYI2}, set(kul) - {IYI1, IYI2})
    ok('iki iyi anahtar eşit (2/2)', sorted([kul.count(IYI1), kul.count(IYI2)]) == [2, 2], (kul.count(IYI1), kul.count(IYI2)))
    st = {a['maske']: a for a in havuz()['anahtarlar']}
    ok('sayaçlar: iyi anahtarlarda istek/başarı', st[m(IYI1)]['basari'] >= 2 and st[m(IYI2)]['basari'] >= 2, st[m(IYI1)])

    print('\n[4] kapatma ve otomatik geçiş')
    kid = {a['maske']: a['id'] for a in havuz()['anahtarlar']}
    ok('IYI1 kapat', eylem(eylem='anahtar-ac', id=kid[m(IYI1)], acik=False).status_code == 200)
    gem.sifirla()
    yaz('kapattıktan sonra')
    ok('yanıt geldi', bekle(lambda: yanitlar()[-1:] == ['Yanıt: kapattıktan sonra'], 15))
    ok('yalnız IYI2 kullanıldı', {i['anahtar'] for i in gem.kopya()} == {IYI2})
    ok('IYI2 de kapanınca: özür, sessiz değil', eylem(eylem='anahtar-ac', id=kid[m(IYI2)], acik=False).status_code == 200)
    yaz('hepsi kapalı')
    ok('YZ "toparlayamıyorum" dedi', bekle(lambda: 'toparlayamıyorum' in (yanitlar()[-1:] or [''])[0], 20), yanitlar()[-1:])
    ok('nabız/YZ son hatası havuzu söylüyor', 'havuz' in str(o.get(taban[0] + '/kontrol/yz').json().get('sonHata')))
    for a in (IYI1, IYI2):
        eylem(eylem='anahtar-ac', id=kid[m(a)], acik=True)

    print('\n[5] model ve sınır ayarı (kalıcı)')
    r = eylem(eylem='yz-ayar', model='gemini-2.5-flash-lite', saatlik=25)   # 2.5 Flash-Lite hâlâ hizmette (belge)
    ok('kaydedildi', r.status_code == 200 and {k: r.json().get(k) for k in ('tamam', 'model', 'saatlik')}
       == {'tamam': True, 'model': 'gemini-2.5-flash-lite', 'saatlik': 25}, r.text)
    ok('geçersiz model adı 400', eylem(eylem='yz-ayar', model='../etc').status_code == 400)
    ok('sınır aralık dışı 400', eylem(eylem='yz-ayar', saatlik=0).status_code == 400)
    gem.sifirla()
    yaz('yeni model')
    ok('istek yeni modelle gitti', bekle(lambda: any('gemini-2.5-flash-lite' in i['yol'] for i in gem.kopya()), 15),
       [i['yol'] for i in gem.kopya()])

    print('\n[6] yeniden başlatma: anahtarlar ve durumlar kalıcı')
    s.durdur()
    s = U.SunucuSureci(gecici, emu, fcm, 'h2', ortam).baslat()
    taban[0] = 'http://127.0.0.1:%d' % s.saglik_port
    ok('anahtar beklemeden YZ hazır (havuz veritabanından)', bekle(lambda: 'YZ hazır' in s.gunluk_metni(), 20)
       and 'anahtar bekliyor' not in s.gunluk_metni(), s.gunluk_metni()[-400:])
    giris()
    d = durumlar()
    ok('5 anahtar geri geldi', len(d) == 5, d)
    ok('geçersiz hâlâ geçersiz, günlük hâlâ dinleniyor', d.get(m(GEC)) == 'gecersiz' and d.get(m(GUN)) == 'dinleniyor', d)
    ok('model ve sınır kalıcı', havuz().get('model') == 'gemini-2.5-flash-lite' and havuz().get('saatlik') == 25)

    print('\n[7] sına, ad, sil; gizlilik')
    r = eylem(eylem='anahtar-sina', id=kid[m(GEC)]).json()
    ok('geçersizi sına: hâlâ olmuyor, açıklama', r.get('tamam') is False and 'API key not valid' in r.get('hata', ''), r)
    ok('ad değiştir', eylem(eylem='anahtar-ad', id=kid[m(IYI1)], ad='Ana hesap').status_code == 200
       and [a for a in havuz()['anahtarlar'] if a['id'] == kid[m(IYI1)]][0]['ad'] == 'Ana hesap')
    ok('sil', eylem(eylem='anahtar-sil', id=kid[m(GEC)]).status_code == 200 and m(GEC) not in durumlar())
    ok('veritabanından da silindi', kid[m(GEC)] not in (emu.get('yapay/ayar/anahtarlar') or {}))
    ok('olmayan anahtarı silmek 400', eylem(eylem='anahtar-sil', id='kyok').status_code == 400)
    r = eylem(eylem='anahtar-sina-hepsi').json()
    ok('hepsini sına', len(r.get('sinama') or {}) == 4)
    gunluk = s.gunluk_metni() + open(os.path.join(gecici, 'h1.log'), encoding='utf-8').read()
    ok('günlükte tam anahtar YOK', not any(a in gunluk for a in HEPSI))
    sayfa = json.dumps([o.get(taban[0] + yol).json() for yol in ('/kontrol/havuz', '/kontrol/yz', '/kontrol/veri')])
    ok('sayfa uçlarında tam anahtar YOK', not any(a in sayfa for a in HEPSI))
    ok('oturumsuz havuz 401', requests.get(taban[0] + '/kontrol/havuz').status_code == 401)
    ok('CSRF başlığı olmadan ekleme 403', o.post(taban[0] + '/kontrol/eylem', json={'eylem': 'anahtar-ekle', 'anahtarlar': IYI1}).status_code == 403)

    print('\n[8] yeni biçim anahtarlar (AQ.…)')
    for a in (IYI1, IYI2, LIMIT, GUN):          # yalnız yeni anahtarlar kalsın
        eylem(eylem='anahtar-sil', id=kid[m(a)])
    gem.sifirla()
    r = eylem(eylem='anahtar-ekle', anahtarlar=AQ1 + '\n' + AQ2, ad='yeni biçim', sina=True)
    v = r.json()
    ok('iki AQ. anahtar kabul edildi (biçim hatası yok)', r.status_code == 200 and len(v['eklenen']) == 2 and v['hatali'] == 0, v)
    ok('ikisi de sınamayı geçti', [x['tamam'] for x in (v.get('sinama') or {}).values()] == [True, True], v.get('sinama'))
    yollar = [(i['anahtar'], i['kip']) for i in gem.kopya()]
    ok('AQ1 x-goog-api-key ile gitti', (AQ1, 'anahtar') in yollar and (AQ1, 'bearer') not in yollar, yollar)
    ok('AQ2 önce başlık (401), sonra Bearer ile', yollar.count((AQ2, 'anahtar')) == 1 and (AQ2, 'bearer') in yollar, yollar)
    oz = {a['maske']: a for a in havuz()['anahtarlar']}
    ok('ikisi de hazır; AQ2 için Bearer öğrenildi', oz[m(AQ1)]['durum'] == 'hazir' and oz[m(AQ2)]['durum'] == 'hazir'
       and oz[m(AQ2)]['kip'] == 'bearer' and oz[m(AQ1)]['kip'] == 'anahtar', {k: (x['durum'], x['kip']) for k, x in oz.items()})
    gem.sifirla()
    for i in range(4):
        yaz('yeni biçim %d' % i)
        bekle(lambda: (yanitlar()[-1:] or [''])[0] == 'Yanıt: yeni biçim %d' % i, 15)
    yollar = [(i['anahtar'], i['kip']) for i in gem.kopya()]
    ok('mesajlar iki AQ. anahtara dağıldı, her biri doğru yolla, deneme kaybı yok',
       sorted(set(yollar)) == sorted({(AQ1, 'anahtar'), (AQ2, 'bearer')}) and len(yollar) == 4, yollar)
    ok('AQ. anahtarlar günlükte/sayfada açık değil',
       not any(a in s.gunluk_metni() for a in (AQ1, AQ2)) and not any(a in json.dumps(havuz()) for a in (AQ1, AQ2)))
    s.durdur()
    s = U.SunucuSureci(gecici, emu, fcm, 'h3', ortam).baslat()
    taban[0] = 'http://127.0.0.1:%d' % s.saglik_port
    bekle(lambda: 'YZ hazır' in s.gunluk_metni(), 20)
    giris()
    ok('yeniden başlatınca Bearer yolu hatırlanıyor', {a['maske']: a['kip'] for a in havuz()['anahtarlar']}.get(m(AQ2)) == 'bearer')

    print('\n[9] model yoğun (Google 503 "high demand") → yedek model')
    ok('kapanmış model adı reddediliyor, karşılığı söyleniyor',
       eylem(eylem='yz-ayar', model='gemini-2.5-flash').status_code == 400
       and 'gemini-3.8-flash' in eylem(eylem='yz-ayar', model='gemini-2.5-flash').json().get('hata', ''))
    r = eylem(eylem='yz-ayar', model='gemini-3.8-flash', yedekler='gemini-yok-model, gemini-3.5-flash-lite')
    ok('yedek modeller kaydedildi', r.status_code == 200 and r.json()['yedekler'] == ['gemini-yok-model', 'gemini-3.5-flash-lite'], r.text)
    gem.sifirla()
    gem.yogun_modeller = {'gemini-3.8-flash'}
    gem.yok_modeller = {'gemini-yok-model'}
    yaz('yoğunken')
    ok('yoğunken yanıt geldi (yedekle)', bekle(lambda: (yanitlar()[-1:] or [''])[0] == 'Yanıt: yoğunken', 20), yanitlar()[-1:])
    md = [i['yol'].split('/models/')[1].split(':')[0] for i in gem.kopya()]
    ok('sıra: 3.8-flash (503) → yok-model (404) → 3.5-flash-lite', md == ['gemini-3.8-flash', 'gemini-yok-model', 'gemini-3.5-flash-lite'], md)
    ayar_ = {i['yol'].split('/models/')[1].split(':')[0]: i['ayar'] for i in gem.kopya()}
    ok('belgeye uygun gövde: Gemini 3+ için thinkingLevel LOW, temperature YOK',
       all(ayar_[m_].get('thinkingConfig') == {'thinkingLevel': 'LOW'} and 'temperature' not in ayar_[m_]
           for m_ in ('gemini-3.8-flash', 'gemini-3.5-flash-lite')), ayar_)
    ok('sürümsüz/tanınmayan ada düşünme ayarı gönderilmiyor (hata riski yok)',
       'thinkingConfig' not in ayar_['gemini-yok-model'] and 'temperature' not in ayar_['gemini-yok-model'])
    hv = havuz()
    mz = {x['model']: x for x in hv['modeller']}
    ok('kontrol sayfası: 3.8 yoğun, yok-model bulunamadı, son model 3.5-flash-lite',
       mz['gemini-3.8-flash']['durum'] == 'yogun' and mz['gemini-yok-model']['durum'] == 'yok'
       and hv['sonModel'] == 'gemini-3.5-flash-lite', {k: v['durum'] for k, v in mz.items()})
    ok('anahtarlar yoğunluktan etkilenmedi (hepsi hazır)', all(a['durum'] == 'hazir' for a in hv['anahtarlar']),
       [(a['maske'], a['durum']) for a in hv['anahtarlar']])
    r = eylem(eylem='anahtar-sina', id=hv['anahtarlar'][0]['id']).json()
    ok('Sına: çalışıyor, yedek modelle (birincil yoğun)', r.get('tamam') and r.get('model') == 'gemini-3.5-flash-lite'
       and r.get('birincil') is False, r)
    gem.yogun_modeller = {'gemini-3.8-flash', 'gemini-3.5-flash-lite'}
    r = eylem(eylem='anahtar-sina', id=hv['anahtarlar'][0]['id']).json()
    ok('Sına hepsi yoğunken: "anahtar reddedilmedi, Google yoğun" (anahtar suçlanmıyor)',
       r.get('tamam') is False and r.get('anahtarGecerli') and r.get('tur') == 'yogun', r)
    yaz('hepsi yoğun')
    ok('hepsi yoğunken: özür, sessiz değil', bekle(lambda: 'toparlayamıyorum' in (yanitlar()[-1:] or [''])[0], 30), yanitlar()[-1:])
    ok('anahtarlar hâlâ hazır', all(a['durum'] == 'hazir' for a in havuz()['anahtarlar']))
    gem.yogun_modeller = set()
    s.durdur()
    emu.put('yapay/ayar/model', 'gemini-2.5-flash')           # eski sürümden kalmış ayar
    emu.put('yapay/ayar/yedekModeller', ['gemini-yok-model', 'gemini-2.0-flash', 'gemini-3.5-flash-lite'])
    s = U.SunucuSureci(gecici, emu, fcm, 'h4', ortam).baslat()
    taban[0] = 'http://127.0.0.1:%d' % s.saglik_port
    bekle(lambda: 'YZ hazır' in s.gunluk_metni(), 20)
    giris()
    ok('kaydedilmiş kapanmış model taşındı (gemini-2.5-flash → 3.8-flash), günlükte yazıyor',
       havuz().get('model') == 'gemini-3.8-flash' and emu.get('yapay/ayar/model') == 'gemini-3.8-flash'
       and 'kullanımdan kalktı' in s.gunluk_metni(), havuz().get('model'))
    ok('yedeklerdeki kapanmış model de taşındı', havuz().get('yedekler') == ['gemini-yok-model', 'gemini-3.6-flash', 'gemini-3.5-flash-lite']
       and emu.get('yapay/ayar/yedekModeller') == ['gemini-yok-model', 'gemini-3.6-flash', 'gemini-3.5-flash-lite'], havuz().get('yedekler'))
    gem.sifirla()
    yaz('yoğunluk geçti')
    ok('yoğunluk geçince birincil modelle yanıt', bekle(lambda: (yanitlar()[-1:] or [''])[0] == 'Yanıt: yoğunluk geçti', 20)
       and [i['yol'].split('/models/')[1].split(':')[0] for i in gem.kopya()] == ['gemini-3.8-flash'],
       [i['yol'] for i in gem.kopya()])
    s.durdur()


def main():
    if not os.path.exists(U.FIREBASE) or not shutil.which('java'):
        sys.exit('HATA: firebase-tools (%s) ve java gerekli.' % U.FIREBASE)
    gecici = tempfile.mkdtemp(prefix='meridyen-havuz-')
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
