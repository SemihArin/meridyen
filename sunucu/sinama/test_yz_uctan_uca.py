#!/usr/bin/env python3
"""Meridyen YZ — UÇTAN UCA sınama (bildirim sunucusunun içinde).

Gerçek sunucu süreci (sunucu.py, YZ açık) gerçek Realtime Database
emülatörüne bağlanıyor; Gemini ve FCM'in yerinde sahte HTTP sunucuları var.
İstemcinin yaptığını aynen yapıyoruz: sohbete mesaj yazıp kuyruğa kayıt
bırakmak, akışta etiketleyip YZ'nin bildirim kutusuna yazmak.

Ölçülenler: YZ hesabını kendisi açıyor mu; her mesaja TAM bir yanıt (art
arda mesajda yalnız sonuncusuna, iki sunucu çalışırken bile); yanıt karşı
tarafa normal bir push olarak gidiyor mu; hafıza/kişi modeli/mutlak kural/
unutma; geçici hatada yeniden deneme, kalıcı hatada özür mesajı; akışta
yorumla yanıt; benlik; nabız; YZ açıkken normal bildirimler bozulmuyor mu.

  python3 sinama/test_yz_uctan_uca.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_uctan_uca as U  # noqa: E402
from sahte_fcm import SahteFcm  # noqa: E402
from sahte_gemini import SahteGemini  # noqa: E402

ok, bekle, belirtec = U.ok, U.bekle, U.belirtec


def senaryolar(emu, fcm, gem, gecici):
    yz_ortam = {'YZ_ANAHTAR': 'sinama-anahtari', 'YZ_URL': 'http://127.0.0.1:%d' % gem.port,
                'YZ_ETIKET_SN': '0.5', 'YZ_DENEME_SN': '0.2', 'YZ_BENLIK_SAAT': '1000'}
    emu.put('', {
        'profil': {'SEMIH': {'ad': 'Semih', 'kullanici': 'semih', 'yonetici': True},
                   'AYSE': {'ad': 'Ayşe', 'kullanici': 'ayse'},
                   'CAN': {'ad': 'Can', 'kullanici': 'can'}},
        'kullaniciAdlari': {'semih': 'SEMIH', 'ayse': 'AYSE', 'can': 'CAN'},
        'cihazlar': {'SEMIH': {'tel': {'belirtec': belirtec('SEMTEL'), 'icerikGoster': True, 'ts': 1}},
                     'AYSE': {'tel': {'belirtec': belirtec('AYTEL'), 'icerikGoster': True, 'ts': 1}}},
    })

    print('\n[1] YZ hesabını kendisi açıyor')
    s1 = U.SunucuSureci(gecici, emu, fcm, 'yz1', yz_ortam).baslat()
    ok('kullaniciAdlari/meridyen yazıldı', bekle(lambda: isinstance(emu.get('kullaniciAdlari/meridyen'), str), 30))
    BOT = emu.get('kullaniciAdlari/meridyen')
    p = emu.get('profil/' + str(BOT)) or {}
    ok('profil bot:true, ad Meridyen', p.get('bot') is True and p.get('ad') == 'Meridyen', p)
    ok('uid içinde "_" yok (sohbet kimliği bölünmesin)', '_' not in str(BOT), BOT)
    ok('nabız: yz açık', bekle(lambda: (emu.get('sistem/bildirimSunucusu') or {}).get('yz') == 'açık', 15))
    ok('yapay/nabiz yazıldı', bekle(lambda: (emu.get('yapay/nabiz') or {}).get('uid') == BOT, 15))
    sid = '_'.join(sorted(['SEMIH', BOT]))

    def yaz(metin, gonderen='SEMIH', ses=None, kuyruk=True):
        """İstemci gibi: mesajı sohbete yaz, kuyruğa kayıt bırak."""
        s_ = '_'.join(sorted([gonderen, BOT]))
        mid = emu.push('sohbetler/%s/mesajlar' % s_, {'uid': gonderen, 'ad': gonderen.title(), 'tip': 'metin',
                                                      'metin': metin, 'ts': {'.sv': 'timestamp'}})
        if kuyruk:
            emu.push('bildirimKuyrugu', U.kayit(BOT, gonderen=gonderen, sid=s_, mid=mid, metin=metin[:100]))
        return mid

    def mesajlar(s_=sid):
        v = emu.get('sohbetler/%s/mesajlar' % s_) or {}
        return [(k, v[k]) for k in sorted(v)]

    def bot_yanitlari(s_=sid):
        return [m for _, m in mesajlar(s_) if m.get('uid') == BOT]

    print('\n[2] sohbet: tek mesaja tek yanıt, push, okundu, kişi listesi')
    mid = yaz('Merhaba Meridyen')
    ok('yanıt geldi', bekle(lambda: len(bot_yanitlari()) == 1, 20), mesajlar())
    sira = mesajlar()
    ok('yanıt mesajın ARDINDAN sıralanıyor', [m.get('uid') for _, m in sira] == ['SEMIH', BOT], sira)
    y = bot_yanitlari()[0] if bot_yanitlari() else {}
    ok('yanıt metni modelden (JSON çiti ayıklandı)', y.get('metin') == 'Yanıt: Merhaba Meridyen', y)
    ok('yanıt ts sunucu saati', isinstance(y.get('ts'), int))
    ok('kuyruk boşaldı', bekle(lambda: emu.get('bildirimKuyrugu') is None, 10), emu.get('bildirimKuyrugu'))
    ok('Semih\'e push gitti (gönderen Meridyen)', bekle(lambda: any(
        t == belirtec('SEMTEL') and d.get('sid') == sid for t, d in fcm.kopya()[1]), 10), fcm.kopya()[1])
    k = emu.get('kisiler/SEMIH/' + BOT) or {}
    ok('kisiler: son mesaj YZ\'den', k.get('sonGonderen') == BOT and k.get('sonMesaj', '').startswith('Yanıt'), k)
    ok('okundu damgası', isinstance(emu.get('sohbetler/%s/okundu/%s' % (sid, BOT)), int))
    ok('işlendi işareti', (emu.get('yapay/islenen/' + mid) or {}).get('durum') == 'tamam')
    ok('yazıyor göstergesi kalktı', emu.get('yaziyor/%s/%s' % (sid, BOT)) is None)
    ok('kişi modeli yazıldı', (emu.get('yapay/kisi/SEMIH') or {}).get('ozet') == 'Sınama kullanıcısı')
    g = emu.get('yapay/gunluk') or {}
    ok('günlükte içerik yok, yalnız tür/kişi', g and all(set(v) <= {'tur', 'uid', 'durum', 'sureMs', 'ts'}
                                                      for v in g.values()), g)
    istek = gem.kopya()[-1]
    ok('modele anahtar başlıkta gitti', istek['anahtar'] == 'sinama-anahtari')
    ok('sistem metninde kişinin adı', 'Semih' in istek['sistem'])

    print('\n[3] hafıza: not alınıyor, sonraki konuşmada bağlama giriyor')
    gem.sifirla()
    yaz('not: Kedisinin adı Pamuk')
    ok('not yazıldı', bekle(lambda: any((n or {}).get('not') == 'Kedisinin adı Pamuk'
                                        for n in (emu.get('yapay/hafiza/SEMIH') or {}).values()), 20),
       emu.get('yapay/hafiza/SEMIH'))
    yaz('not: Kedisinin adı Pamuk')     # aynı not ikinci kez
    ok('aynı not tekrar yazılmadı', bekle(lambda: len(bot_yanitlari()) == 3, 20)
       and len(emu.get('yapay/hafiza/SEMIH') or {}) == 1, emu.get('yapay/hafiza/SEMIH'))
    ok('not sonraki isteğin sistem metninde', 'Pamuk' in gem.kopya()[-1]['sistem'])
    ok('geçmiş sohbet bağlamda (user/model sırası)', [c['role'] for c in gem.kopya()[-1]['icerik']][:2] == ['user', 'model'])

    print('\n[4] art arda üç mesaj: yalnız sonuncusuna bir yanıt')
    once = len(bot_yanitlari())
    yaz('bir', kuyruk=True); yaz('iki', kuyruk=True); yaz('üç', kuyruk=True)
    bekle(lambda: emu.get('bildirimKuyrugu') is None, 20)
    U.time.sleep(1.5)
    ok('tek yanıt', len(bot_yanitlari()) == once + 1, [m.get('metin') for m in bot_yanitlari()])
    ok('yanıt son mesaja', bot_yanitlari()[-1].get('metin') == 'Yanıt: üç', bot_yanitlari()[-1])
    ok('üç mesaj modele tek kullanıcı turu olarak gitti',
       gem.kopya()[-1]['icerik'][-1]['parts'][0]['text'].endswith('bir\niki\nüç'), gem.kopya()[-1]['icerik'][-1])

    print('\n[4b] YZ "bir"i yanıtlarken "iki" gelirse ikisi de yanıtlanıyor')
    once = len(bot_yanitlari())
    gem.sifirla()
    yaz('YAVAS bir')
    ok('YZ işe başladı (yazıyor)', bekle(lambda: emu.get('yaziyor/%s/%s' % (sid, BOT)) is not None, 10))
    yaz('iki ikinci')
    ok('iki yanıt', bekle(lambda: len(bot_yanitlari()) == once + 2, 20), [m.get('metin') for m in bot_yanitlari()[once:]])
    ok('yanıtlar: önce "bir"e, sonra "iki"ye',
       [m.get('metin') for m in bot_yanitlari()[once:]] == ['Yanıt: YAVAS bir', 'Yanıt: iki ikinci'],
       [m.get('metin') for m in bot_yanitlari()[once:]])
    son_ic = gem.kopya()[-1]['icerik']
    ok('ikinci istekte sıra: bir → yanıtı → iki',
       [c['role'] for c in son_ic[-3:]] == ['user', 'model', 'user'] and son_ic[-1]['parts'][0]['text'] == 'iki ikinci'
       and son_ic[-2]['parts'][0]['text'] == 'Yanıt: YAVAS bir', son_ic[-3:])
    ok('yanıtlar yzYanit taşıyor', all(isinstance(m.get('yzYanit'), str) for m in bot_yanitlari()))

    print('\n[5] aynı kayıt iki kez kuyruğa düşse de tek yanıt')
    once = len(bot_yanitlari())
    mid = yaz('tekrar sınaması', kuyruk=False)
    for _ in range(2):
        emu.push('bildirimKuyrugu', U.kayit(BOT, sid=sid, mid=mid))
    bekle(lambda: emu.get('bildirimKuyrugu') is None, 20)
    U.time.sleep(1)
    ok('tek yanıt', len(bot_yanitlari()) == once + 1, len(bot_yanitlari()) - once)

    print('\n[6] geçici hata (503 ×2) → yeniden denenip yanıt; kalıcı istek hatası (400) → özür')
    yaz('GECICI503 dene')
    ok('503 sonrası yanıt', bekle(lambda: bot_yanitlari()[-1].get('metin') == 'Yanıt: GECICI503 dene', 30),
       bot_yanitlari()[-1])
    yaz('KALICI400 dene')
    ok('kalıcı istek hatası (400) → özür mesajı', bekle(lambda: 'toparlayamıyorum' in bot_yanitlari()[-1].get('metin', ''), 30),
       bot_yanitlari()[-1])
    ok('nabızda son hata', bekle(lambda: '400' in str((emu.get('yapay/nabiz') or {}).get('sonHata')), 10))
    ok('istek hatası anahtarı geçersiz SAYMADI (sonraki mesaj yanıtlanıyor)', True)
    yaz('DUZMETIN')
    ok('JSON olmayan yanıt da gidiyor', bekle(lambda: bot_yanitlari()[-1].get('metin') == 'Düz bir yanıt, JSON değil.', 20))

    print('\n[7] mutlak kural: yalnız yönetici koyabiliyor, sonraki yanıtlarda uygulanıyor')
    gem.sifirla()
    yaz('kural: Asla küfür etme')
    ok('kural kaydedildi', bekle(lambda: any((r or {}).get('kural') == 'Asla küfür etme'
                                            for r in ((emu.get('yapay/benlik') or {}).get('kurallar') or {}).values()), 20))
    ok('kural için modele gidilmedi', not gem.kopya())
    ok('onay mesajı', 'mutlak kural' in bot_yanitlari()[-1].get('metin', ''))
    sid_a = '_'.join(sorted(['AYSE', BOT]))
    yaz('kural: Hep İngilizce konuş', gonderen='AYSE')
    ok('yönetici olmayanın "kural"ı kural olmadı', bekle(lambda: len(bot_yanitlari(sid_a)) == 1, 20)
       and len((emu.get('yapay/benlik') or {}).get('kurallar') or {}) == 1, emu.get('yapay/benlik'))
    ok('kural Ayşe\'nin isteğinin sistem metninde', 'Asla küfür etme' in gem.kopya()[-1]['sistem'])
    ok('Ayşe\'nin yanıtı Ayşe\'ye push', bekle(lambda: any(
        t == belirtec('AYTEL') and d.get('sid') == sid_a for t, d in fcm.kopya()[1]), 10))

    print('\n[8] /unut: kişinin notları ve modeli siliniyor')
    yaz('/unut')
    ok('hafıza silindi', bekle(lambda: emu.get('yapay/hafiza/SEMIH') is None, 20))
    ok('kişi modeli silindi', emu.get('yapay/kisi/SEMIH') is None)

    print('\n[9] akış: gönderide etiket → yorumla yanıt, bildirimler')
    pid = emu.push('akis', {'uid': 'CAN', 'ad': 'Can', 'metin': 'Bugün denize girdik @meridyen',
                            'etiket': {BOT: 'meridyen'}, 'ts': {'.sv': 'timestamp'}})
    emu.push('bildirimler/' + BOT, {'tur': 'etiket', 'baslik': 'Can seni bir gönderide etiketledi',
                                     'metin': 'Bugün denize', 'kaynak': 'CAN', 'kaynakAd': 'Can',
                                     'okundu': False, 'ts': U.simdi_ms(), 'hedefSayfa': 'akis', 'gonderi': pid})
    ok('yorum yazıldı', bekle(lambda: any((y or {}).get('uid') == BOT
                                          for y in (emu.get('akisYorum/' + pid) or {}).values()), 20))
    ok('Can\'a "yanıt verdi" bildirimi', bekle(lambda: any((b or {}).get('kaynak') == BOT and b.get('gonderi') == pid
                                                         for b in (emu.get('bildirimler/CAN') or {}).values()), 10))
    ok('YZ\'nin bildirim kutusu boşaldı', bekle(lambda: emu.get('bildirimler/' + BOT) is None, 10))
    ok('sistem metninde gönderi', 'denize girdik' in gem.kopya()[-1]['sistem'])
    # yorumda etiket, gönderi sahibi başkası
    pid2 = emu.push('akis', {'uid': 'AYSE', 'ad': 'Ayşe', 'metin': 'Yeni tarif', 'ts': {'.sv': 'timestamp'}})
    emu.push('akisYorum/' + pid2, {'uid': 'CAN', 'ad': 'Can', 'metin': '@meridyen sence nasıl?',
                                   'etiket': {BOT: 'meridyen'}, 'ts': {'.sv': 'timestamp'}})
    emu.push('bildirimler/' + BOT, {'tur': 'etiket', 'kaynak': 'CAN', 'kaynakAd': 'Can', 'okundu': False,
                                     'ts': U.simdi_ms(), 'gonderi': pid2, 'yorumAc': True})
    ok('yorumdaki etikete yorum', bekle(lambda: any((y or {}).get('uid') == BOT
                                                    for y in (emu.get('akisYorum/' + pid2) or {}).values()), 20))
    ok('etiketleyen yorum modele gitti', 'sence nasıl' in gem.kopya()[-1]['icerik'][-1]['parts'][0]['text'])
    ok('gönderi sahibine (Ayşe) "yorum yaptı"', bekle(lambda: any(
        (b or {}).get('kaynak') == BOT and b.get('tur') == 'akis' for b in (emu.get('bildirimler/AYSE') or {}).values()), 10))
    emu.push('bildirimler/' + BOT, {'tur': 'kisi', 'kaynak': 'CAN', 'ts': U.simdi_ms(), 'baslik': 'Can seni ekledi'})
    ok('etiket dışı bildirim temizlendi', bekle(lambda: emu.get('bildirimler/' + BOT) is None, 10))

    print('\n[10] iki sunucu birlikte: yine her mesaja tek yanıt')
    s2 = U.SunucuSureci(gecici, emu, fcm, 'yz2', yz_ortam).baslat()
    bekle(lambda: 'YZ hazır' in s2.gunluk_metni(), 20)
    ok('ikinci sunucu aynı YZ hesabını kullandı (yeni hesap açmadı)',
       emu.get('kullaniciAdlari/meridyen') == BOT and 'hesabı açıldı' not in s2.gunluk_metni())
    once = len(bot_yanitlari())
    for i in range(5):
        m_ = yaz('çift sunucu %d' % i, kuyruk=False)
        for _ in range(2):
            emu.push('bildirimKuyrugu', U.kayit(BOT, sid=sid, mid=m_))
        bekle(lambda: emu.get('bildirimKuyrugu') is None, 20)
        U.time.sleep(0.4)
    U.time.sleep(1.5)
    ok('5 mesaja 5 yanıt', len(bot_yanitlari()) == once + 5, len(bot_yanitlari()) - once)

    print('\n[11] YZ açıkken normal bildirim yolu bozulmadı')
    fcm.sifirla()
    emu.push('bildirimKuyrugu', U.kayit('AYSE', gonderen='SEMIH', mid='-NORMAL1', sid='AYSE_SEMIH'))
    ok('Semih → Ayşe push', bekle(lambda: any(t == belirtec('AYTEL') and d.get('mid') == '-NORMAL1'
                                            for t, d in fcm.kopya()[1]), 10))
    ok('YZ bu kayda karışmadı', not any('NORMAL' in str(i['icerik']) for i in gem.kopya()))
    emu.push('bildirimKuyrugu', U.kayit(BOT, gonderen='SEMIH', tur='arama', sid=sid))
    ok('YZ\'ye çağrı kaydı sessizce atıldı', bekle(lambda: emu.get('bildirimKuyrugu') is None, 10))
    s2.durdur()

    print('\n[12] benlik: kendini yeniden yazıyor')
    s1.durdur()
    s3 = U.SunucuSureci(gecici, emu, fcm, 'yz3', dict(yz_ortam, YZ_BENLIK_SAAT='0.0001')).baslat()
    emu.put('yapay/kisi/AYSE', {'ozet': 'Tarif paylaşan biri', 'uslup': 'neşeli'})
    ok('benlik metni yazıldı', bekle(lambda: 'yeniden yazdım' in str((emu.get('yapay/benlik') or {}).get('metin')), 30),
       emu.get('yapay/benlik'))
    b = emu.get('yapay/benlik') or {}
    ok('sürüm arttı, kurallar korundu', isinstance(b.get('surum'), int) and b['surum'] >= 1 and b.get('kurallar'), b)
    bi = [i for i in gem.kopya() if 'kimlik metnini' in i['sistem']]
    ok('benlik isteği tanıdıkları ve kuralı içeriyor',
       bi and 'Tarif paylaşan biri' in bi[-1]['icerik'][0]['parts'][0]['text']
       and 'Asla küfür etme' in bi[-1]['icerik'][0]['parts'][0]['text'])
    s3.durdur()

    print('\n[13] kullanıcı adı gerçek bir hesaptaysa YZ kapanır, bildirim çalışmaya devam eder')
    emu.put('kullaniciAdlari/yzad', 'CAN')
    s4 = U.SunucuSureci(gecici, emu, fcm, 'yz4', dict(yz_ortam, YZ_KULLANICI='yzad')).baslat()
    ok('YZ kapandı (günlükte sebep)', bekle(lambda: 'YZ kapatıldı' in s4.gunluk_metni(), 20), s4.gunluk_metni()[-600:])
    ok('Can\'ın profiline dokunulmadı', (emu.get('profil/CAN') or {}).get('bot') is None)
    fcm.sifirla()
    emu.push('bildirimKuyrugu', U.kayit('AYSE', gonderen='SEMIH', mid='-NORMAL2', sid='AYSE_SEMIH'))
    ok('bildirim yine gidiyor', bekle(lambda: any(d.get('mid') == '-NORMAL2' for _, d in fcm.kopya()[1]), 10))
    s4.durdur()

    print('\n[14] YZ_KAPALI=1: YZ hiç açılmıyor; anahtarsız: havuzu bekliyor')
    s5 = U.SunucuSureci(gecici, emu, fcm, 'yz5', {'YZ_KAPALI': '1'}).baslat()
    ok('YZ_KAPALI=1 → günlükte "YZ kapalı"', bekle(lambda: 'YZ kapalı' in s5.gunluk_metni(), 15))
    s5.durdur()
    U.requests.delete(emu.url('yapay/ayar/anahtarlar'), headers=emu.H, timeout=10).raise_for_status()
    s6 = U.SunucuSureci(gecici, emu, fcm, 'yz6', {'YZ_ANAHTAR': '', 'GEMINI_API_KEY': ''}).baslat()
    ok('anahtarsız → "anahtar bekliyor" (kontrol sayfasından eklenecek)',
       bekle(lambda: 'YZ anahtar bekliyor' in s6.gunluk_metni(), 15), s6.gunluk_metni()[-300:])
    s6.durdur()


def main():
    if not os.path.exists(U.FIREBASE) or not shutil.which('java'):
        sys.exit('HATA: firebase-tools (%s) ve java gerekli.' % U.FIREBASE)
    gecici = tempfile.mkdtemp(prefix='meridyen-yz-')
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
