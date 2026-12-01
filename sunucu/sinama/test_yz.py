#!/usr/bin/env python3
"""Meridyen YZ — saf mantık sınaması (ağ yok, emülatör yok).

  python3 sinama/test_yz.py
"""
import os
import random
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yz as Y  # noqa: E402
from sahte_gemini import SahteGemini  # noqa: E402

T = []


def ok(ad, kosul, ayrinti=''):
    T.append((ad, bool(kosul)))
    print(('  ✓ ' if kosul else '  ✗ ') + ad + ('' if kosul or not ayrinti else '  — ' + repr(ayrinti)))


print('push anahtarı')
r = random.Random(1)
a = Y.push_kimligi(1_700_000_000_000, r)
b = Y.push_kimligi(1_700_000_000_001, r)
ok('20 harf', len(a) == 20)
ok('zaman sırası = sözlük sırası', a < b)
ok('zaman geri okunuyor', Y.push_zamani(a) == 1_700_000_000_000)
ok('biçim dışı anahtar → None', Y.push_zamani('-MID1!!!') is None and Y.push_zamani('x') is None)
c = Y.sonraki_kimlik(b, 1_600_000_000_000, r)      # sunucu saati geride
ok('saat geride olsa da öncekinden sonra', c > b, (b, c))
ok('saat ileride: o anın zamanı', Y.push_zamani(Y.sonraki_kimlik(a, 1_800_000_000_000, r)) == 1_800_000_000_000)
ok('biçimsiz önceki: o anın zamanı', Y.push_zamani(Y.sonraki_kimlik('-MID1', 5000, r)) == 5000)

print('yanıtlanacak mı')
BOT = 'BOT'
U = lambda u, **e: dict({'uid': u, 'tip': 'metin', 'metin': 'x'}, **e)  # noqa: E731
ok('son mesaj → evet', Y.yanitlanacak_mi([('a', U('S'))], 'a', BOT) == (True, ''))
ok('yok → hayır', not Y.yanitlanacak_mi([('a', U('S'))], 'z', BOT)[0])
ok('kendi mesajı → hayır', not Y.yanitlanacak_mi([('a', U(BOT))], 'a', BOT)[0])
ok('daha yeni kullanıcı mesajı → hayır', Y.yanitlanacak_mi([('a', U('S')), ('b', U('S'))], 'a', BOT)[1]
   == 'daha yeni bir mesaj var')
ok('ardında ona verilmiş yanıt → hayır',
   Y.yanitlanacak_mi([('a', U('S')), ('b', U(BOT, yzYanit='a'))], 'a', BOT)[1] == 'zaten yanıtlanmış')
ok('ardında yzYanit\'siz YZ mesajı → yanıtlanmış say (eski kayıt)',
   not Y.yanitlanacak_mi([('a', U('S')), ('b', U(BOT))], 'a', BOT)[0])
# yarış: "bir" yanıtlanırken "iki" geldi; bir'in yanıtı iki'nin ardında
m = [('a', U('S', metin='bir')), ('b', U('S', metin='iki')), ('c', U(BOT, metin='y-bir', yzYanit='a'))]
ok('yarış: "iki" yine yanıtlanır', Y.yanitlanacak_mi(m, 'b', BOT) == (True, ''))
ok('yarış: "bir" artık yanıtlanmaz', not Y.yanitlanacak_mi(m, 'a', BOT)[0])
ok('bağlam sırası: bir → yanıtı → iki',
   [x[1]['metin'] for x in Y.baglam_sirasi(m)] == ['bir', 'y-bir', 'iki'])

print('geçmiş içeriği')
g = Y.gecmis_icerigi([('a', U(BOT, metin='selam')), ('b', U('S', metin='bir')), ('c', U('S', metin='iki')),
                      ('d', U(BOT, metin='y')), ('e', U('S', tip='gorsel', metin=''))], BOT)
ok('ilk tur user (baştaki YZ mesajı atıldı)', g[0]['role'] == 'user')
ok('art arda kullanıcı mesajları birleşti', g[0]['parts'][0]['text'] == 'bir\niki')
ok('roller sırayla', [x['role'] for x in g] == ['user', 'model', 'user'])
ok('görsel işaretle', g[-1]['parts'][0]['text'] == '[bir görsel gönderdi]')
ok('dosya adı', Y.mesaj_ozeti({'tip': 'dosya', 'dosyaAd': 'a.pdf'}) == '[bir dosya gönderdi: a.pdf]')
ok('sınır: son N mesaj', len(Y.gecmis_icerigi([(str(i), U('S' if i % 2 else BOT)) for i in range(100)], BOT, 10)) <= 10)
ok('sohbet kimliği sıralı', Y.sohbet_kimligi('b', 'a') == 'a_b')

print('komutlar')
ok('kural: …', Y.kural_komutu('kural:  Asla   küfür etme ') == 'Asla küfür etme')
ok('/kural …', Y.kural_komutu('/kural kısa yaz') == 'kısa yaz')
ok('Kural büyük harf', Y.kural_komutu('KURAL: x') == 'x')
ok('cümle içinde "kural" komut değil', Y.kural_komutu('bu bir kural: değil mi') is None)
ok('boş kural yok', Y.kural_komutu('kural:   ') is None)
ok('kural en çok 300 harf', len(Y.kural_komutu('kural: ' + 'a' * 999)) == 300)
ok('/unut', Y.unut_komutu_mu(' /UNUT ') and not Y.unut_komutu_mu('unutma bunu'))

print('yanıt ayrıştırma')
ok('düz JSON', Y.yanit_coz('{"yanit": "a", "notlar": ["n"], "kisi": null}') ==
   {'yanit': 'a', 'notlar': ['n'], 'kisi': None})
ok('```json çiti', Y.yanit_coz('```json\n{"yanit": "a"}\n```')['yanit'] == 'a')
ok('önünde/arkasında laf', Y.yanit_coz('Tabii! {"yanit": "a"} umarım')['yanit'] == 'a')
ok('JSON değil → metnin kendisi', Y.yanit_coz('merhaba')['yanit'] == 'merhaba')
ok('bozuk tipler temizlenir', Y.yanit_coz('{"yanit": 5, "notlar": "x", "kisi": "y"}') ==
   {'yanit': '', 'notlar': [], 'kisi': None})
ok('kişi alanları kırpılır, boşlar atılır', Y.yanit_coz('{"yanit":"a","kisi":{"ozet":" iyi  biri ","uslup":""}}')['kisi']
   == {'ozet': 'iyi biri'})
ok('uzunluk sınırı', len(Y.yanit_coz('{"yanit": "%s"}' % ('a' * 5000))['yanit']) == Y.YANIT_UZUNLUK)
ok('yorum sınırı', len(Y.yanit_coz('x' * 5000, Y.YORUM_UZUNLUK)['yanit']) == Y.YORUM_UZUNLUK)

print('notlar')
mevcut = {'k1': {'not': 'Kedisinin adı Pamuk'}}
ok('bilinen not (büyük/küçük, noktalama farkıyla) atılır',
   Y.yeni_notlar(['kedisinin adı pamuk.', 'İstanbul\'da yaşıyor'], mevcut) == ['İstanbul\'da yaşıyor'])
ok('tur başına en çok 3', len(Y.yeni_notlar(['a%d bilgi' % i for i in range(9)])) == 3)
ok('çok kısa not atılır', Y.yeni_notlar(['ok', '  ']) == [])
ok('kendi içinde tekrar atılır', Y.yeni_notlar(['Kahve sever', 'kahve sever!']) == ['Kahve sever'])
ok('sınır aşılınca en eskiler budanır', Y.budanacak_notlar({str(i): {} for i in range(60)}, 2) == ['0', '1'])
ok('sınır altında budama yok', Y.budanacak_notlar({'a': {}}, 2) == [])

print('etiket, kira, sistem metni')
yor = {'1': {'uid': 'C', 'metin': 'eski', 'etiket': {BOT: 'm'}}, '2': {'uid': 'C', 'metin': 'yeni', 'etiket': {BOT: 'm'}},
       '3': {'uid': 'C', 'metin': 'etiketsiz'}, '4': {'uid': 'D', 'metin': 'başkası', 'etiket': {BOT: 'm'}}}
ok('etiketleyenin en son etiketli yorumu', (Y.etiketli_yorum(yor, 'C', BOT) or {}).get('metin') == 'yeni')
ok('kira: tamam → alınamaz', Y.kira_gecerli_mi({'durum': 'tamam'}, 'ben', 0))
ok('kira: başkası, süresi dolmamış → alınamaz', Y.kira_gecerli_mi({'kimlik': 'o', 'bitis': 10}, 'ben', 5))
ok('kira: başkası, süresi dolmuş → alınır', not Y.kira_gecerli_mi({'kimlik': 'o', 'bitis': 10}, 'ben', 11))
ok('kira: kendi → alınır', not Y.kira_gecerli_mi({'kimlik': 'ben', 'bitis': 99}, 'ben', 5))
ok('kira: kayıt yok → alınır', not Y.kira_gecerli_mi(None, 'ben', 5))
sm = Y.sistem_metni(ad='Meridyen', benlik={'metin': 'Ben M.', 'kurallar': {'a': {'kural': 'Küfür yok'}}},
                    kisi_adi='Semih', kisi_modeli={'ozet': 'Yazılımcı', 'uslup': 'esprili'},
                    notlar={'1': {'not': 'Kedisi var'}})
ok('sistem metni: kimlik, kural, kişi, not', all(x in sm for x in ('Ben M.', 'Küfür yok', 'Semih', 'Yazılımcı',
                                                                  'esprili', 'Kedisi var', '"yanit"')))
ok('benlik yoksa varsayılan', Y.VARSAYILAN_BENLIK in Y.sistem_metni(ad='M'))
ok('akış: gönderi metni ve yorum sınırı', 'tatil' in Y.sistem_metni(ad='M', yer='akis', gonderi={'metin': 'tatil'})
   and str(Y.YORUM_UZUNLUK) in Y.sistem_metni(ad='M', yer='akis', gonderi={}))

print('ayarlar')
ok('anahtar yok → kapalı', not Y.Ayar({}).acik)
ok('GEMINI_API_KEY de olur', Y.Ayar({'GEMINI_API_KEY': 'k'}).acik)
ok('YZ_KAPALI=1 → kapalı', not Y.Ayar({'YZ_ANAHTAR': 'k', 'YZ_KAPALI': '1'}).acik)
ok('kullanıcı adı küçük harf', Y.Ayar({'YZ_KULLANICI': ' Meridyen '}).kullanici == 'meridyen')

print('Gemini istemcisi (sahte sunucuya karşı)')
gem = SahteGemini()
try:
    m = Y.Gemini('anahtar', 'deneme-model', 'http://127.0.0.1:%d' % gem.port)
    t = m.uret('sistem', [{'role': 'user', 'parts': [{'text': 'selam'}]}])
    ok('yanıt metni', '"yanit": "Yanıt: selam"' in t, t)
    i = gem.kopya()[-1]
    ok('yol: /v1beta/models/<model>:generateContent', i['yol'] == '/v1beta/models/deneme-model:generateContent', i['yol'])
    ok('anahtar başlıkta (adreste değil)', i['anahtar'] == 'anahtar' and 'key=' not in i['yol'])
    m.cagir('AQ.Ab8-yeni.bicim', 'deneme-model', 's', [{'role': 'user', 'parts': [{'text': 'x'}]}])
    ok('AQ. anahtar x-goog-api-key ile', gem.kopya()[-1]['anahtar'] == 'AQ.Ab8-yeni.bicim' and gem.kopya()[-1]['kip'] == 'anahtar')
    m.cagir('AQ.Ab8BEARERKEY.x', 'deneme-model', 's', [{'role': 'user', 'parts': [{'text': 'x'}]}], kip='bearer')
    ok('kip=bearer: Authorization: Bearer, adreste yok', gem.kopya()[-1]['kip'] == 'bearer'
       and gem.kopya()[-1]['anahtar'] == 'AQ.Ab8BEARERKEY.x' and 'key=' not in gem.kopya()[-1]['yol'])
    try:
        m.cagir('AQ.Ab8BEARERKEY.x', 'deneme-model', 's', [{'role': 'user', 'parts': [{'text': 'x'}]}])
        ok('Bearer isteyen anahtar başlıkla 401 vermeli', False)
    except Y.YzHatasi as e:
        ok('Bearer isteyen anahtar başlıkla → geçersiz (havuz Bearer dener)', e.tur == 'gecersiz', str(e))
    ok('JSON çıktı isteniyor', i['ayar'].get('responseMimeType') == 'application/json')
    for metin, gecici in (('KALICI403', False), ('GECICI503', True)):
        try:
            m.uret('s', [{'role': 'user', 'parts': [{'text': metin}]}])
            ok(metin + ' hata vermeli', False)
        except Y.YzHatasi as e:
            ok('%s → %s hata' % (metin, 'geçici' if gecici else 'kalıcı'), e.gecici is gecici, str(e))
    print('belgeye uygun istek gövdesi (Aralık 2026)')
    g = Y.Gemini(taban='http://127.0.0.1:%d' % gem.port)
    yeni = g.govde_kur('gemini-3.8-flash', 's', [], json_cikti=True, en_cok=100, sicaklik=0.8)['generationConfig']
    ok('Gemini 3.8: thinkingLevel LOW, temperature YOK (3.6+ yok sayıyor, ileride 400)',
       yeni.get('thinkingConfig') == {'thinkingLevel': 'LOW'} and 'temperature' not in yeni, yeni)
    eski = g.govde_kur('gemini-2.5-flash-lite', 's', [], en_cok=100, sicaklik=0.8)['generationConfig']
    ok('Gemini 2.5: temperature var, thinkingLevel YOK (eski modelde hata)', eski.get('temperature') == 0.8
       and 'thinkingConfig' not in eski, eski)
    ok('-latest takma adı yeni nesil sayılır', 'thinkingConfig' in g.govde_kur('gemini-flash-latest', 's', [])['generationConfig'])
    gem.sifirla()
    t = g.cagir('k', 'gemini-3-dusunmesiz', 's', [{'role': 'user', 'parts': [{'text': 'selam'}]}])
    ok('düşünme ayarını reddeden model: öğrenip onsuz yeniden denedi', 'Yanıt: selam' in t and len(gem.kopya()) == 2
       and 'thinkingConfig' not in (gem.kopya()[-1]['ayar'] or {}), [i['ayar'] for i in gem.kopya()])
    g.cagir('k', 'gemini-3-dusunmesiz', 's', [{'role': 'user', 'parts': [{'text': 'selam'}]}])
    ok('öğrenilen ayar kalıcı: ikinci çağrı tek istek', len(gem.kopya()) == 3)
    gem.sifirla()
    t = g.cagir('k', 'gemini-3.8-flash', 's', [{'role': 'user', 'parts': [{'text': 'kısa'}]}], json_cikti=False, en_cok=16)
    ok('düşünce sınırı doldurdu (MAX_TOKENS, boş): sınır büyütülüp yanıt alındı', 'Yanıt: kısa' in t
       and [i['ayar']['maxOutputTokens'] for i in gem.kopya()] == [16, 256], [i['ayar'] for i in gem.kopya()])
    ok('model adı yolda, düşünce parçası yanıta katılmadı', '…' not in t)
    print('model adları ve taşıma')
    ok('varsayılan model gemini-3.8-flash', Y.VARSAYILAN_MODEL == 'gemini-3.8-flash' and Y.Ayar({}).model == 'gemini-3.8-flash')
    ok('varsayılan yedekler belgedeki kararlı modeller', Y.Ayar({}).yedekler == ['gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'])
    ok('.env\'de kapanmış model → karşılığı', Y.Ayar({'YZ_MODEL': 'gemini-2.5-flash'}).model == 'gemini-3.8-flash')
    ok('yedek listesinde eski adlar taşınır, tekrar atılır',
       Y.yedek_listesi('gemini-2.0-flash, gemini-3.6-flash, gemini-flash-lite-latest') == ['gemini-3.6-flash', 'gemini-3.5-flash-lite'])
    ok('yaşayan model dokunulmaz', Y.guncel_model('gemini-2.5-flash-lite') == 'gemini-2.5-flash-lite')
    print('belgedeki hata tablosu')
    ok('402 → geçersiz (yeniden deneme yok), açıklama', Y.gemini_hatasi_coz(402, {'error': {'status': 'RESOURCE_EXHAUSTED',
       'message': 'Your Prepay credit balance is depleted.'}})[0] == 'gecersiz'
       and 'kredi' in Y.gemini_hatasi_coz(402, {'error': {'status': 'RESOURCE_EXHAUSTED'}})[2])
    ok('400 FAILED_PRECONDITION → geçersiz (proje)', Y.gemini_hatasi_coz(400, {'error': {'status': 'FAILED_PRECONDITION'}})[0] == 'gecersiz')
    ok('500 INTERNAL → yoğun (belge: modeli değiştir)', Y.gemini_hatasi_coz(500, {'error': {'status': 'INTERNAL'}})[0] == 'yogun')
    ok('504 → geçici', Y.gemini_hatasi_coz(504, {'error': {'status': 'DEADLINE_EXCEEDED'}})[0] == 'gecici')
    ok('429 hâlâ kota (402 ile karışmaz)', Y.gemini_hatasi_coz(429, {'error': {'status': 'RESOURCE_EXHAUSTED'}})[0] == 'sinir')
    try:
        Y.Gemini('a', 'm', 'http://127.0.0.1:1').uret('s', [])
        ok('ağ hatası vermeli', False)
    except Y.YzHatasi as e:
        ok('ağ hatası → geçici', e.gecici)
finally:
    gem.kapat()

kotu = [a for a, k in T if not k]
print('\n  %d BAŞARISIZ / %d' % (len(kotu), len(T)) if kotu else '\n  TUMU GECTI (%d)' % len(T))
sys.exit(1 if kotu else 0)
