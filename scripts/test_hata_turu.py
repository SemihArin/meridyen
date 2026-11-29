#!/usr/bin/env python3
"""Meridyen — hata ayıklama turunda bulunan yedi çalışma anı hatasının sınaması.

Her bölüm gerçek fonksiyonu index.html'den çıkarıp (test_oyun.islev_cikar)
sahte veritabanıyla Node'da koşturur. Tanımlanmamış adlar (DOM, başka
yardımcılar) `with (TAKLIT)` ortamında kendiliğinden zararsız bir taklide
düşer; sınamanın baktığı adlar ise açıkça tanımlanır.

1. Silinen / düzenlenen mesaj sohbet listesi önizlemesinde (kisiler/…/sonMesaj)
   eski metniyle kalıyordu — iki tarafta da.          (sonOzetiTazele)
2. Kaybolan mesaj silinse de önizlemede metni kalıyordu.   (kaybolanSupur)
3. Kendi hikayende izleyen sayısı hep "0" görünüyordu.      (hkGoster)
4. Birlikte izle: `javascript:` bağlantısı istemcide elenmiyor; kural reddedince
   bile geçmişe kayıt düşüyor, karşı tarafa "yayın açtı" bildirimi gidiyordu.
5. Arama: cevap SDP'si art arda gelen "value" olaylarıyla iki kez uygulanıp
   "wrong state: stable" hatası düşüyordu.            (aramaAkisiniDinle)
6. Çıkışta çıkartma dinleyicisi sökülmüyordu: permission_denied hatası, önceki
   hesabın çıkartmaları bellekte.                      (kanaliDurdur)
7. Bugünkü zaman "10:21 10:21" diye iki kez yazılıyordu (hikaye başlığı,
   yönetim bakım günlüğü).                             (gunVeSaat)
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_oyun import islev_cikar  # noqa: E402

html = open(os.path.join(os.path.dirname(__file__), "..", "www", "index.html"), encoding="utf-8").read()


def islevler(*adlar):
    """islev_cikar `async` önekini almıyor; kaynakta varsa geri ekle."""
    parca = []
    for ad in adlar:
        govde = islev_cikar(html, ad)
        if ("async function " + ad + "(") in html:
            govde = "async " + govde
        parca.append(govde)
    return "\n".join(parca)


ORTAK = r"""
const SONUC = []; const ok = (ad, k, ay) => SONUC.push([ad, !!k, k ? '' : JSON.stringify(ay)]);
const bekle = (ms) => new Promise(r => setTimeout(r, ms || 5));
// Her şeyi yutan taklit: çağrılabilir, her özelliği yine kendisi.
const TK = new Proxy(() => {}, { get: (t, k) => k === Symbol.toPrimitive ? (() => '') : (k === 'then' ? undefined : TK),
                                  apply: () => TK, set: () => true, construct: () => TK });
const GERCEK = new Set(['console', 'Promise', 'Object', 'JSON', 'Array', 'String', 'Number', 'Math', 'Date', 'Error',
  'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Map', 'Set', 'RegExp', 'URL', 'Symbol', 'Boolean',
  'undefined', 'NaN', 'Infinity', 'isNaN', 'parseInt', 'parseFloat', 'encodeURIComponent', 'decodeURIComponent', 'globalThis',
  'SONUC', 'ok', 'bekle', 'TK', 'TAKLIT', 'GERCEK', 'sahteDb']);
const TAKLIT = new Proxy({}, { has: (t, k) => typeof k === 'string' && !GERCEK.has(k) && !(k in globalThis),
                               get: (t, k) => k === Symbol.unscopables ? undefined : TK, set: () => true });
// Yazmaları kaydeden sahte veritabanı (yol -> değer).
function sahteDb(agac){
  const kayit = [];
  const ref = (yol) => ({
    yol,
    child: (c) => ref(yol + '/' + c),
    push: (v) => { kayit.push(['push', yol, v]); return Promise.resolve(); },
    set: (v) => { kayit.push(['set', yol, v]); agac[yol] = v; return Promise.resolve(); },
    update: (v) => { kayit.push(['update', yol, v]); agac[yol] = Object.assign({}, agac[yol], v); return Promise.resolve(); },
    remove: () => { kayit.push(['remove', yol]); delete agac[yol]; return Promise.resolve(); },
    once: () => Promise.resolve({ val: () => agac[yol] === undefined ? null : agac[yol] }),
    get: () => Promise.resolve({ val: () => agac[yol] === undefined ? null : agac[yol], exists: () => agac[yol] !== undefined })
  });
  return { db: { ref }, kayit, agac };
}
"""

BOLUMLER = []

# ---------------------------------------------------------------- 1 + 2
BOLUMLER.append(r"""
with (TAKLIT) { await (async () => {
  let { db, kayit, agac } = sahteDb({});
  let ben = { uid: 'A' };
  const firebase = { database: { ServerValue: { TIMESTAMP: 'TS' } } };
  """ + islevler("sonOzetiTazele", "ozetle", "duzenlemeyiKaydet", "kaybolanSupur") + r"""
  // 1a) önizleme bu mesajı gösteriyorsa iki tarafta da metin değişir, sonTs'e dokunulmaz
  agac['kisiler/A/B'] = { sonMesaj: 'gizli metin', sonMid: 'm1', sonGonderen: 'A', sonTs: 5 };
  sonOzetiTazele({ uid: 'B', sid: 'A_B' }, 'm1', 'Mesaj silindi'); await bekle();
  const yaz = kayit.filter(k => k[0] === 'update');
  ok('1 silinen mesaj: kendi önizlemem "Mesaj silindi" oluyor', yaz.some(k => k[1] === 'kisiler/A/B' && k[2].sonMesaj === 'Mesaj silindi'), kayit);
  ok('1 silinen mesaj: karşı tarafın önizlemesi de değişiyor', yaz.some(k => k[1] === 'kisiler/B/A' && k[2].sonMesaj === 'Mesaj silindi'), kayit);
  ok('1 önizleme tazelenirken sonTs/sonGonderen yazılmıyor (yeni bildirim doğmasın)', yaz.every(k => Object.keys(k[2]).join() === 'sonMesaj'), yaz);
  // 1b) önizleme başka (daha yeni) bir mesajı gösteriyorsa dokunma
  kayit.length = 0; agac['kisiler/A/B'] = { sonMesaj: 'yeni', sonMid: 'm2', sonGonderen: 'B' };
  sonOzetiTazele({ uid: 'B', sid: 'A_B' }, 'm1', 'Mesaj silindi'); await bekle();
  ok('1 önizleme başka mesajı gösteriyorsa yazılmıyor', !kayit.some(k => k[0] === 'update'), kayit);
  // 1c) düzenleme kaydedilince önizleme yeni metni alıyor
  kayit.length = 0; agac['kisiler/A/B'] = { sonMesaj: 'eski', sonMid: 'm1', sonGonderen: 'A' };
  agac['sohbetler/A_B/mesajlar/m1'] = { metin: 'eski', uid: 'A' };
  var duzenlenen = { id: 'm1', eski: 'eski' }, aktifSohbet = { uid: 'B', sid: 'A_B' };
  var duzenlemeyiBirak = () => {}, bildir = () => {};
  await duzenlemeyiKaydet('düzeltilmiş metin'); await bekle();
  ok('1 düzenlenen mesaj: önizleme yeni metni gösteriyor (iki taraf)',
     ['kisiler/A/B', 'kisiler/B/A'].every(y => kayit.some(k => k[0] === 'update' && k[1] === y && k[2].sonMesaj === 'düzeltilmiş metin')), kayit);
  // 1d) menüdeki "Sil" eylemi önizlemeyi tazeliyor (gövde mesajMenuAc içinde)
  const menu = """ + json.dumps(islev_cikar(html, "mesajMenuAc")) + r""";
  ok('1 mesaj menüsündeki Sil, sonOzetiTazele çağırıyor', /\.remove\(\);\s*sonOzetiTazele\(aktifSohbet, id, 'Mesaj silindi'\)/.test(menu), 'çağrı yok');

  // 2) kaybolan mesaj süpürülünce kendi mesajımın önizlemesi tazeleniyor, karşınınki (kural izin vermez) değil
  kayit.length = 0;
  agac['kisiler/A/B'] = { sonMesaj: 'kaybolacak', sonMid: 'k2', sonGonderen: 'A' };
  var kaybolanSure = 3600000, kaybolanSid = 'A_B', kaybolanBaslangic = 1, medyaSil = () => Promise.resolve();
  var sunucuSaati = () => 10 * 3600000;
  var mesajlar = [{ id: 'k1', uid: 'B', ts: 2 * 3600000, metin: 'onun' }, { id: 'k2', uid: 'A', ts: 3 * 3600000, metin: 'kaybolacak' }];
  kaybolanSupur(); await bekle();
  ok('2 süresi dolan mesajlar siliniyor', ['k1', 'k2'].every(i => kayit.some(k => k[0] === 'remove' && k[1] === 'sohbetler/A_B/mesajlar/' + i)), kayit);
  ok('2 kaybolan kendi mesajım: önizleme "Mesaj kayboldu"', ['kisiler/A/B', 'kisiler/B/A'].every(y => kayit.some(k => k[0] === 'update' && k[1] === y && k[2].sonMesaj === 'Mesaj kayboldu')), kayit);
})(); }
""")

# ---------------------------------------------------------------- 3
BOLUMLER.append(r"""
with (TAKLIT) { await (async () => {
  let { db, kayit, agac } = sahteDb({ 'hikayeIzlendi/A/h1': { B: 1, C: 2 }, 'hikayeIzlendi/A/h2': { B: 3 } });
  let ben = { uid: 'A' };
  const sayi = { textContent: '0' };
  const $ = (s) => s === '#hkIzleyenSayi' ? sayi : TK;
  var hkListe = [{ uid: 'A', id: 'h1', tip: 'gorsel', medyaId: 'x', ts: 1 }, { uid: 'A', id: 'h2', tip: 'gorsel', medyaId: 'y', ts: 2 }], hkNo = 0;
  var medyaGetir = () => Promise.resolve('data:,');
  """ + islevler("hkGoster", "hikayeIzleyenSayisiTazele") + r"""
  await hkGoster(); await bekle(10);
  ok('3 kendi hikayem açılınca izleyen sayısı okunuyor (2)', sayi.textContent === 2, sayi.textContent);
  hkNo = 1; await hkGoster(); await bekle(10);
  ok('3 sonraki hikayede kendi sayısı (1), öncekinin değil', sayi.textContent === 1, sayi.textContent);
  // geç dönen okuma başka hikayeye geçildiyse yazmamalı
  let coz; db.ref = (y) => ({ get: () => new Promise(r => { coz = () => r({ val: () => ({ B: 1, C: 2, D: 3 }) }); }) });
  hkNo = 0; sayi.textContent = 'x'; hikayeIzleyenSayisiTazele(); hkNo = 1; coz(); await bekle(10);
  ok('3 geç dönen okuma başka hikayenin sayısının üstüne yazmıyor', sayi.textContent === 'x', sayi.textContent);
  ben = { uid: 'Z' }; hkNo = 0; sayi.textContent = 'y'; db.ref = () => { throw new Error('okunmamalı'); };
  await hkGoster(); await bekle(10);
  ok('3 başkasının hikayesinde sayı okunmuyor', sayi.textContent === 'y', sayi.textContent);
})(); }
""")

# ---------------------------------------------------------------- 4
BOLUMLER.append(r"""
with (TAKLIT) { await (async () => {
  let { db, kayit } = sahteDb({});
  let ben = { uid: 'A' }, benimAdim = 'Semih';
  var aktifSohbet = { uid: 'B', sid: 'A_B' };
  const bildirimler = [], uyarilar = [];
  var bildirimYaz = (...a) => bildirimler.push(a), bildir = (m) => uyarilar.push(m);
  var sunucuSaati = () => 1, turOnizlemeCiz = () => {};
  var TUR_BILGI = { yt: { ad: 'YouTube' }, ytListe: { ad: 'YouTube listesi' }, dis: { ad: 'Bağlantı' }, dosya: { ad: 'Dosya' } };
  const $ = () => ({ value: '', scrollTo(){} });
  """ + islevler("kaynakYaz", "baglantiCozumle", "ytKimlik") + r"""
  for (const kotu of ['javascript:alert(1)', '  JavaScript:alert(1)', 'data:text/html,<b>x', 'vbscript:x', 'file:///etc/passwd']) {
    kayit.length = 0; bildirimler.length = 0; uyarilar.length = 0;
    kaynakYaz(kotu); await bekle();
    ok('4 ' + kotu.trim().slice(0, 14) + ' → hiçbir şey yazılmıyor, bildirim gitmiyor', kayit.length === 0 && bildirimler.length === 0 && uyarilar[0] === 'Bu bağlantı açılamaz.', { kayit, bildirimler, uyarilar });
  }
  kayit.length = 0; bildirimler.length = 0;
  kaynakYaz('https://www.youtube.com/watch?v=dQw4w9WgXcQ'); await bekle();
  ok('4 geçerli YouTube bağlantısı yine yazılıyor ve bildiriliyor',
     kayit.some(k => k[0] === 'update' && k[1] === 'izle/A_B' && k[2].kaynak.kimlik === 'dQw4w9WgXcQ') && bildirimler.length === 1, { kayit, bildirimler });
})(); }
""")

# ---------------------------------------------------------------- 5
BOLUMLER.append(r"""
with (TAKLIT) { await (async () => {
  let dinleyici = null;
  var aramaSid = 'A_B', aramaHedef = 'B', aramaRolu = 'arayan', aramaCid = 'c1', sureSayaci = null, cagriZamanAsimi = null;
  const db = { ref: (y) => ({ yol: y, child: (c) => ({ yol: y + '/' + c }), onDisconnect: () => TK, update: () => Promise.resolve() }) };
  var aramaDinle = (r, olay, f) => { if (r.yol === 'aramalar/A_B' && olay === 'value') dinleyici = f; };
  const RTCSessionDescription = function(x){ return x; };
  let cagri = 0; const hatalar = [];
  var pc = { currentRemoteDescription: null,
             setRemoteDescription(d){ cagri++; if (pc.currentRemoteDescription || cagri > 1) return Promise.reject(new Error('wrong state: stable'));
                                       return new Promise(r => setTimeout(() => { pc.currentRemoteDescription = d; r(); }, 20)); } };
  const console = { error: (e) => hatalar.push(String(e)), log(){}, warn(){} };
  """ + islevler("aramaAkisiniDinle") + r"""
  aramaAkisiniDinle();
  const veri = { val: () => ({ cid: 'c1', durum: 'kabul', cevap: { type: 'answer', sdp: 'x' } }) };
  // cevap yazıldıktan hemen sonra ICE adayları da düğümün altına yazılıyor: art arda üç "value"
  await Promise.all([dinleyici(veri), dinleyici(veri), dinleyici(veri)]);
  await bekle(40);
  ok('5 art arda gelen olaylarda cevap bir kez uygulanıyor', cagri === 1, cagri);
  ok('5 "wrong state" hatası düşmüyor', hatalar.length === 0, hatalar);
  await dinleyici(veri);
  ok('5 cevap uygulandıktan sonraki olaylar yeniden denemiyor', cagri === 1, cagri);
})(); }
""")

# ---------------------------------------------------------------- 6
BOLUMLER.append(r"""
with (TAKLIT) { await (async () => {
  let cikartmaCoz = null, cikartmaKutuphanesi = [], cikartmaYuklendi = false, cikartmaHatasi = null;
  let ben = { uid: 'A' };
  const dinleyen = []; let sokuldu = 0;
  const db = { ref: (y) => ({ orderByChild: () => ({ on: (o, f, h) => { dinleyen.push({ y, f, h }); return f; }, off: () => { sokuldu++; } }) }) };
  var cikartmaTepsiCiz = () => {};
  """ + islevler("cikartmaKutuphaneDinle", "kanaliDurdur") + r"""
  cikartmaKutuphaneDinle();
  dinleyen[0].f({ val: () => ({ c1: { medyaId: 'm', ts: 1 } }) });
  ok('6 (hazırlık) kütüphane dolu', cikartmaKutuphanesi.length === 1, cikartmaKutuphanesi);
  kanaliDurdur();
  ok('6 çıkışta çıkartma dinleyicisi sökülüyor', sokuldu === 1 && cikartmaCoz === null, { sokuldu });
  ok('6 çıkışta önceki hesabın çıkartmaları bellekten siliniyor', cikartmaKutuphanesi.length === 0 && !cikartmaYuklendi && cikartmaHatasi === null, cikartmaKutuphanesi);
})(); }
""")

# ---------------------------------------------------------------- 7
BOLUMLER.append(r"""
with (TAKLIT) { await (async () => {
  """ + islevler("gunVeSaat", "kisaZaman", "saat") + r"""
  const simdi = Date.now(), dun = simdi - 86400000;
  ok('7 bugünkü zaman saati bir kez yazıyor', gunVeSaat(simdi) === saat(simdi) && !/ /.test(gunVeSaat(simdi).trim().replace(/\s/g, ' ').replace(saat(simdi), '')), gunVeSaat(simdi));
  ok('7 dünkü zaman "dün HH:MM"', gunVeSaat(dun) === 'dün ' + saat(dun), gunVeSaat(dun));
  const zaman = { textContent: '' }; let ben = { uid: 'Z' };
  const $ = (s) => s === '#hkZaman' ? zaman : TK;
  var hkListe = [{ uid: 'A', id: 'h1', tip: 'gorsel', medyaId: 'x', ts: simdi }], hkNo = 0, medyaGetir = () => Promise.resolve(null);
  """ + islevler("hkGoster") + r"""
  await hkGoster();
  ok('7 hikaye başlığında saat iki kez yazılmıyor', zaman.textContent === saat(simdi), zaman.textContent);
})(); }
""")

js = ORTAK + "\n(async () => {\n" + "\n".join(
    "try {\n" + b + "\n} catch (e) { SONUC.push(['bölüm %d çöktü', false, String(e && e.stack)]); }" % (i + 1)
    for i, b in enumerate(BOLUMLER)) + "\nconsole.log(JSON.stringify(SONUC));\n})();\n"

y = subprocess.run(["node", "-"], input=js, capture_output=True, text=True)
if y.returncode or not y.stdout.strip():
    print(y.stdout[-1500:], y.stderr[-2500:])
    sys.exit(1)
sonuc = json.loads(y.stdout.strip().splitlines()[-1])
for ad, k, ay in sonuc:
    print(("  ✓ " if k else "  ✗ ") + ad + ("" if k else "  — " + ay[:400]))
gecen = sum(1 for s in sonuc if s[1])
print("\n%s (%d)" % ("TUMU GECTI" if gecen == len(sonuc) else "BASARISIZ", len(sonuc)))
sys.exit(0 if gecen == len(sonuc) and len(sonuc) >= 20 else 1)
