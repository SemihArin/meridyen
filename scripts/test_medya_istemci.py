#!/usr/bin/env python3
"""Meridyen — uygulamanın medya sunucusu istemcisi, GERÇEK sunucuya karşı.

index.html'deki gerçek fonksiyonlar (medyaYaz, medyaYazDosya, medyaGetir,
medyaSil, sunucuyaYukle…) çıkarılıp Node'da koşuyor; karşılarında
medya-sunucusu/medya_sunucusu.py'nin GERÇEK süreci var. Veritabanı bellekte
taklit ediliyor; kimlik belirteçleri sahte bir Google anahtarıyla imzalanıyor
(sunucu onları gerçekteki gibi doğruluyor).

Ölçülenler: sunucu açıkken her tür medya oraya gidiyor ve kayıtta yalnız
dosya kimliği duruyor; adres okurken kuruluyor (tünel adresi değişince eski
medya da yeni adresten açılıyor); oda gibi kullanıcının içinde olmadığı
sohbet kimliği yüklemeyi bozmuyor; süresi dolmuş belirteç yenilenip devam
ediliyor; bir parçanın yanıtı kaybolunca yükleme baştan değil kaldığı yerden
sürüyor; iptal sunucudaki yarım yüklemeyi de siliyor; silme sunucudaki
dosyayı da siliyor; sunucu bayat/ulaşılamaz/dolu iken eski yola (RTDB) düşülüyor.
"""
import json
import os
import re
import subprocess
import sys
import time

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(KOK, 'medya-sunucusu'))
sys.path.insert(0, os.path.join(KOK, 'medya-sunucusu', 'sinama'))
from test_oyun import islev_cikar  # noqa: E402
import test_medya as TM  # noqa: E402

ISLEVLER = ['parcaDene', 'yuklemeIptalHatasi', 'medyaSunucusuDinle', 'medyaSunucuAdresi', 'medyaSunucusuYokla',
            'medyaSunucusuDustu', 'kullanilirMedyaSunucusu', 'medyaAdresiDuzelt', 'medyaAdresi', 'sunucuyaYukle', 'sunucuyaYaz', 'medyaYaz', 'medyaYazDosya', 'medyaGetir', 'medyaSil']
ASYNC = {'parcaDene', 'medyaSunucuAdresi', 'medyaSunucusuYokla', 'kullanilirMedyaSunucusu', 'medyaAdresi', 'sunucuyaYukle', 'sunucuyaYaz', 'medyaYaz',
         'medyaYazDosya', 'medyaGetir', 'medyaSil'}

DUZEN = r"""
const SONUC = []; const ok = (ad, k, ay) => { SONUC.push([ad, !!k, k ? '' : String(ay === undefined ? '' : JSON.stringify(ay)).slice(0, 300)]); };
const G = JSON.parse(process.env.SINAMA);
const medyaYoklama = { adres: null, zaman: 0, sonuc: null, soz: null };
const MEDYA_SUNUCU_AKIS_ESIGI = 25 * 1024 * 1024, TEK_DUGUM_SINIR = 1.5 * 1024 * 1024;
let medyaSunucusu = null, medyaSunucusuIlk = null;
let videoGunluk = [];
const sunucuSaati = () => Date.now();
const bildir = () => {};
const medyaBlobKes = new Map();
const ben = { uid: 'ali' };
let belirtecSirasi = [];               // getIdToken(false) sırayla bunları döndürür
const auth = { currentUser: { getIdToken: async (zorla) => zorla ? G.ali : (belirtecSirasi.shift() || G.ali) } };

// ---- bellekte veritabanı ----
let AGAC = {};
const yolBol = (y) => y.split('/').filter(Boolean);
const al = (y) => yolBol(y).reduce((o, p) => (o == null ? undefined : o[p]), AGAC);
const koy = (y, v) => {
  const p = yolBol(y); let o = AGAC;
  for (let i = 0; i < p.length - 1; i++) { if (typeof o[p[i]] !== 'object' || o[p[i]] === null) o[p[i]] = {}; o = o[p[i]]; }
  if (v === null || v === undefined) delete o[p[p.length - 1]]; else o[p[p.length - 1]] = JSON.parse(JSON.stringify(v));
};
const dinleyiciler = [];
const anlik = (y) => ({ val: () => { const v = al(y); return v === undefined ? null : JSON.parse(JSON.stringify(v)); }, exists: () => al(y) !== undefined });
const ref = (y) => ({
  child: (c) => ref(y + '/' + c),
  get: async () => anlik(y),
  set: async (v) => { koy(y, v); dinleyiciler.filter(d => d.y === y).forEach(d => d.cb(anlik(y))); },
  update: async (v) => { for (const k of Object.keys(v)) koy(y + '/' + k, v[k]); },
  remove: async () => koy(y, null),
  on: (tur, cb) => { dinleyiciler.push({ y, cb }); cb(anlik(y)); }
});
const db = { ref };

// ---- eski yol (RTDB) taklitleri: çağrıldılar mı ----
let rtdbCagri = [];
async function rtdbMedyaYaz(medyaId, blob, mime, ilerleme, iptalRef, ek){ rtdbCagri.push(['rtdb', medyaId, blob.size, ek]); }
async function rtdbParcaliYaz(){ rtdbCagri.push(['parcali']); }
async function mp4ParcaliYap(){ return null; }
async function mp4HizliBaslangicMi(){ return true; }
async function mp4MoovBasaAl(){ return null; }
function ikiliParcalariCek(){ return null; }
function medyaBlobAdresi(){ return null; }

const sunucuyuAyarla = async (url) => { await db.ref('sistem/medyaSunucusu').set(url ? { url, ayarlayan: 'y', ts: Date.now() } : null); };
let saglikSayisi = 0;
const rasgele = (n) => { const b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = (i * 7919 + n) & 255; return b; };
const ayni = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const indir = async (u) => new Uint8Array(await (await fetch(u)).arrayBuffer());
const gercekFetch = fetch;
"""

SENARYO = r"""
(async () => {
  try {
    await sunucuyuAyarla(G.adres + '/');                    // sonda / ile yazılmış olsa da
    // 1) video dosyası, sohbette
    const v = rasgele(9 * 1024 * 1024 + 333);
    const dosya = new Blob([v], { type: 'video/mp4' });
    let yuzde = [];
    await medyaYazDosya('m1', dosya, (o) => yuzde.push(o), null, { sid: 'ali_veli', sure: 7, en: 720, boy: 1280 });
    const b1 = (await db.ref('medya/m1/bilgi').get()).val();
    ok('video sunucuya gitti, eski yola düşülmedi', b1 && b1.sunucu && b1.depo === 'storage' && !rtdbCagri.length, [b1, rtdbCagri]);
    ok('kayıtta ADRES yok, yalnız dosya kimliği', b1 && !b1.url && /^[A-Za-z0-9_-]{24}$/.test(b1.dosya), b1);
    ok('üstveri: boyut, mime, sid, süre, en/boy, uid', b1 && b1.boyut === v.length && b1.mime === 'video/mp4' && b1.sid === 'ali_veli'
       && b1.sure === 7 && b1.en === 720 && b1.boy === 1280 && b1.uid === 'ali' && b1.hizliBaslangic === true, b1);
    ok('ilerleme arttı ve 1\'de bitti', yuzde.length >= 3 && yuzde[yuzde.length - 1] === 1 && yuzde.every((x, i) => !i || x >= yuzde[i - 1]), yuzde);
    const u1 = await medyaGetir('m1');
    ok('medyaGetir sunucu adresini kurdu', u1 === G.adres + '/m/' + b1.dosya, u1);
    ok('inen dosya bayt bayt aynı', ayni(await indir(u1), v));

    // 2) tünel adresi değişti: eski medya yeni adresten
    await sunucuyuAyarla(G.adres2);
    ok('adres değişince eski medya yeni adresten açılıyor', (await medyaGetir('m1')) === G.adres2 + '/m/' + b1.dosya);
    await sunucuyuAyarla(G.adres);

    // 3) küçük görsel (data: URL) de sunucuya
    const resim = 'data:image/jpeg;base64,' + Buffer.from(rasgele(5000)).toString('base64');
    await medyaYaz('m2', resim, null, null, { sid: 'ali_veli' });
    const b2 = (await db.ref('medya/m2/bilgi').get()).val();
    ok('küçük görsel de sunucuda (veri düğümü yok)', b2 && b2.sunucu && b2.mime === 'image/jpeg' && !(await db.ref('medya/m2/veri').get()).exists(), b2);
    ok('görsel aynı', ayni(await indir(await medyaGetir('m2')), rasgele(5000)));

    // 4) oda: kullanıcı sid'in içinde değil → sid gönderilmeden yükleniyor
    await medyaYaz('m3', resim, null, null, { sid: 'oda-genel' });
    const b3 = (await db.ref('medya/m3/bilgi').get()).val();
    ok('oda kimliği yüklemeyi bozmuyor', b3 && b3.sunucu && !rtdbCagri.length, [b3, rtdbCagri]);

    // 5) süresi dolmuş belirteç: 401 → yenile → devam
    belirtecSirasi = [G.eski, G.eski, G.eski];
    await medyaYazDosya('m4', new Blob([rasgele(6 * 1024 * 1024)], { type: 'audio/webm' }), null, null, null);
    const b4 = (await db.ref('medya/m4/bilgi').get()).val();
    ok('süresi dolmuş belirteç yenilenip yükleme tamamlandı', b4 && b4.sunucu && !rtdbCagri.length, [b4, rtdbCagri, videoGunluk]);
    belirtecSirasi = [];

    // 6) bir parçanın YANITI kayboluyor (parça sunucuya ulaştı): kaldığı yerden
    let koptu = 0, putlar = [];
    globalThis.fetch = async (u, s) => {
      const y = await gercekFetch(u, s);
      if (s && s.method === 'PUT') { putlar.push(u.split('ofs=')[1]); if (!koptu++ ) throw new TypeError('Failed to fetch'); }
      return y;
    };
    const v5 = rasgele(9 * 1024 * 1024);
    await medyaYazDosya('m5', new Blob([v5], { type: 'video/mp4' }), null, null, null);
    globalThis.fetch = gercekFetch;
    const b5 = (await db.ref('medya/m5/bilgi').get()).val();
    ok('yanıtı kaybolan parça yeniden GÖNDERİLMEDİ (sunucuya soruldu)', b5 && b5.sunucu && putlar.filter(o => o === '0').length === 1, putlar);
    ok('dosya yine eksiksiz', ayni(await indir(await medyaGetir('m5')), v5));

    // 7) iptal: sunucudaki yarım yükleme de silinmeli
    const iptal = { iptal: false };
    let yarimId = null;
    globalThis.fetch = async (u, s) => {
      const y = await gercekFetch(u, s);
      if (s && s.method === 'PUT') { yarimId = u.split('/yukle/')[1].split('?')[0]; iptal.iptal = true; }
      return y;
    };
    let iptalHatasi = null;
    try { await medyaYazDosya('m6', new Blob([rasgele(9 * 1024 * 1024)], { type: 'video/mp4' }), null, iptal, null); }
    catch (e) { iptalHatasi = e; }
    globalThis.fetch = gercekFetch;
    ok('iptal hatası fırlatıldı, kayıt yazılmadı', iptalHatasi && iptalHatasi.iptalEdildi && !(await db.ref('medya/m6').get()).exists());
    await new Promise(r => setTimeout(r, 400));
    const d6 = await gercekFetch(G.adres + '/yukle/' + yarimId, { headers: { Authorization: 'Bearer ' + G.ali } });
    ok('sunucudaki yarım yükleme silindi', d6.status === 404, d6.status);

    // 8) silme: karşı taraf (veli) kaybolan mesajın medyasını siler
    ben.uid = 'veli';
    const veliBelirtec = G.veli;
    auth.currentUser.getIdToken = async () => veliBelirtec;
    await medyaSil('m1');
    ok('silme: sunucudaki dosya gitti', (await gercekFetch(G.adres + '/m/' + b1.dosya)).status === 404);
    ok('silme: kayıt gitti', !(await db.ref('medya/m1').get()).exists());
    ben.uid = 'ali';
    auth.currentUser.getIdToken = async (zorla) => zorla ? G.ali : (belirtecSirasi.shift() || G.ali);

    // 9) yoklama: her yüklemede /saglik'e gidilmiyor
    globalThis.fetch = async (u, s) => { if (/\/saglik$/.test(u)) saglikSayisi++; return gercekFetch(u, s); };
    medyaYoklama.zaman = 0;
    for (let i = 0; i < 3; i++) await medyaYaz('y' + i, resim, null, null, null);
    globalThis.fetch = gercekFetch;
    ok('üç yükleme tek yoklama (sonuç 1 dk akılda)', saglikSayisi === 1, saglikSayisi);

    // 10) eski yola düşme
    rtdbCagri = [];
    await sunucuyuAyarla(G.kapali);
    const t0 = Date.now();
    await medyaYazDosya('m8', new Blob([rasgele(1000)], { type: 'image/png' }), null, null, null);
    ok('sunucuya ulaşılamıyorsa eski yol', rtdbCagri.length === 1 && rtdbCagri[0][1] === 'm8', rtdbCagri);
    ok('...ve bunu hemen anlıyor (< 7 sn)', Date.now() - t0 < 7000, Date.now() - t0);
    const t1 = Date.now();
    await medyaYaz('m7', 'data:image/jpeg;base64,' + 'A'.repeat(2 * 1024 * 1024), null, null, null);
    ok('ulaşılamayan sunucu 20 sn yeniden denenmiyor (ikinci yükleme beklemeden eski yola)',
       rtdbCagri.length === 2 && rtdbCagri[1][1] === 'm7' && Date.now() - t1 < 1500, [rtdbCagri.length, Date.now() - t1]);
    rtdbCagri = [];
    // yönetim panelinin link düzeltmesi
    ok('link düzeltme: https eklenir, sondaki / atılır', medyaAdresiDuzelt('  medya.ornek.com/ ') === 'https://medya.ornek.com'
       && medyaAdresiDuzelt('https://a.com/medya//') === 'https://a.com/medya' && medyaAdresiDuzelt('') === ''
       && medyaAdresiDuzelt('http://a.com') === 'http://a.com');
    ok('desen: geçerli linkler', ['https://medya.ornek.com', 'https://a.b.com:8443', 'https://a.com/x/y-z_1.2'].every(a => MEDYA_ADRES_DESENI.test(a)));
    ok('desen: http, boşluk, tırnak, sorgu yok', ['http://a.com', 'https://a.com/x y', 'https://a.com/"x', 'https://a.com/?q=1', 'https://'].every(a => !MEDYA_ADRES_DESENI.test(a)));
    await sunucuyuAyarla('http://saldirgan.example.com');
    await medyaYaz('m9', resim, null, null, null);
    ok('https olmayan adres kullanılmıyor', rtdbCagri.length === 0 && (await db.ref('medya/m9/veri').get()).exists());
    await sunucuyuAyarla(null);
    ok('adres yokken sunucu medyası null döner (çökmez)', (await medyaGetir('m2')) === null);
    await sunucuyuAyarla(G.adres);
    rtdbCagri = [];
    await medyaYazDosya('m10', new Blob([new Uint8Array(51 * 1024 * 1024)], { type: 'application/zip' }), null, null, null);
    ok('sunucu dosyayı reddedince (413, sınır 50 MB) eski yol', rtdbCagri.length === 1 && rtdbCagri[0][1] === 'm10'
       && videoGunluk.some(g => /HTTP 413/.test(g)), [rtdbCagri, videoGunluk.slice(-2)]);
  } catch (e) {
    ok('senaryo çöktü', false, (e && e.stack) || e);
  }
  console.log(JSON.stringify({ sonuc: SONUC, gunluk: videoGunluk }));
})();
"""


def main():
    html = open(os.path.join(KOK, 'www/index.html'), encoding='utf-8').read()
    # Desen elle kopyalanmıyor: index.html'deki gerçek sabit. Kuraldaki ile aynı mı da burada.
    m = re.search(r"^const MEDYA_ADRES_DESENI = (/.*?/);", html, re.M)
    if not m:
        sys.exit('HATA: MEDYA_ADRES_DESENI bulunamadı')
    kural = json.load(open(os.path.join(KOK, 'database.rules.json')))['rules']['sistem']['medyaSunucusu']['url']['.validate']
    kural_desen = re.search(r"matches\((/.*/)\)", kural).group(1)
    ayni_desen = m.group(1) == kural_desen
    print(('  ✓ ' if ayni_desen else '  ✗ ') + 'uygulamadaki link deseni veritabanı kuralındakiyle aynı'
          + ('' if ayni_desen else '  — %s / %s' % (m.group(1), kural_desen)))
    js = 'const MEDYA_ADRES_DESENI = ' + m.group(1) + ';\n' + DUZEN + '\n'.join(('async ' if ad in ASYNC else '') + islev_cikar(html, ad) for ad in ISLEVLER) + SENARYO
    # Sınama yalnız https adresleri kabul eden kodu denetliyor: yerel sunucuyu
    # https'li gibi göstermek yerine adres denetimini gevşetmiyoruz — onun
    # yerine yerel adresi "https" diye yazıp fetch'te http'ye çeviriyoruz.
    js = js.replace("const gercekFetch = fetch;",
                    "const _f = fetch; const gercekFetch = (u, s) => _f(String(u).replace(/^https:\\/\\/127\\.0\\.0\\.1/, 'http://127.0.0.1'), s);"
                    " globalThis.fetch = gercekFetch;")
    yol = os.path.join(TM.GECICI, 'istemci.js')
    open(yol, 'w', encoding='utf-8').write(js)
    s = TM.Surec(MEDYA_EN_BUYUK_MB='50', MEDYA_PARCA_MB='4')
    try:
        port = s.port
        ortam = dict(os.environ, SINAMA=json.dumps({
            'adres': 'https://127.0.0.1:%d' % port, 'adres2': 'https://127.0.0.1:%d' % port,
            'kapali': 'https://127.0.0.1:%d' % TM.bos_port(),
            'ali': TM.belirtec('ali'), 'veli': TM.belirtec('veli'),
            'eski': TM.belirtec('ali', exp=int(time.time()) - 10)}))
        y = subprocess.run(['node', yol], capture_output=True, text=True, timeout=180, env=ortam)
        try:
            veri = json.loads(y.stdout.strip().splitlines()[-1])
        except Exception:
            print(y.stdout[-2000:], y.stderr[-2000:])
            sys.exit('HATA: Node çıktısı okunamadı')
    finally:
        s.kapat()
    gecen = 0
    for ad, k, ay in veri['sonuc']:
        print(('  ✓ ' if k else '  ✗ ') + ad + ('' if k else '  — ' + ay))
        gecen += bool(k)
    if gecen != len(veri['sonuc']):
        print('  günlük:', veri['gunluk'][-6:])
    toplam = len(veri['sonuc']) + 1
    gecen += ayni_desen
    print('\n%s (%d/%d)' % ('TUMU GECTI' if gecen == toplam else 'BASARISIZ', gecen, toplam))
    sys.exit(0 if gecen == toplam else 1)


if __name__ == '__main__':
    main()
