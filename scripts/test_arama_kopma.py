#!/usr/bin/env python3
"""Meridyen — arama: kısa soket kopması görüşmeyi bitirmemeli.

Hata: arayan aramalar/<sid> için "bağlantım koparsa sil" talimatı kuruyor,
hiç iptal etmiyordu. Kayan ekrandan dönüşteki yarım saniyelik kopma bile
kaydı siliyor, iki taraf da sağlam WebRTC bağlantısına rağmen görüşmeyi
kapatıyordu; iki kişi arasındaki düğüm hep aynı olduğu için eski aramanın
talimatı ve gecikmeli silmeleri sonraki aramaları da öldürüyordu.

Gerçek aramaAkisiniDinle / aramayiBitir / cagriKabul index.html'den
çıkarılıp sahte veritabanıyla Node'da koşuyor.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_oyun import islev_cikar  # noqa: E402

html = open("www/index.html", encoding="utf-8").read()
js = r"""
const SONUC = []; const ok = (ad, k, ay) => SONUC.push([ad, !!k, k ? '' : JSON.stringify(ay)]);
let kayit = [];                     // veritabanına yapılan her şey
let AGAC = {};
const ref = (yol) => ({
  yol,
  update: (v) => { kayit.push(['update', yol, v]); AGAC[yol] = Object.assign({}, AGAC[yol], v); return Promise.resolve(); },
  remove: () => { kayit.push(['remove', yol]); delete AGAC[yol]; return Promise.resolve(); },
  set: (v) => { kayit.push(['set', yol, v]); AGAC[yol] = v; return Promise.resolve(); },
  get: () => Promise.resolve({ val: () => AGAC[yol] === undefined ? null : AGAC[yol], ref: ref(yol) }),
  child: (c) => ref(yol + '/' + c),
  onDisconnect: () => ({
    update: (v) => { kayit.push(['od-update', yol, v]); return Promise.resolve(); },
    remove: () => { kayit.push(['od-remove', yol]); return Promise.resolve(); },
    cancel: () => { kayit.push(['od-cancel', yol]); return Promise.resolve(); }
  })
});
const db = { ref };
let dinleyici = null;
const aramaDinle = (r, olay, geri) => { if (r.yol === 'aramalar/' + aramaSid && olay === 'value') dinleyici = geri; };
let bitirmeler = [];
let aramaSid, aramaHedef, aramaTur, aramaRolu, aramaCid = null, cagriKabulSuruyor = false;
let pc, sureSayaci, gelenCagri = null, cagriZamanAsimi = null, kaliteSayaci = null, kontrolGizleTimer = null;
let uyanikKilit = null, yerelAkis = null, uzakAkis = null, aramaDinleyicileri = [], aramaBaslangic = 0, kameraYonu = 'user';
let sonIstatistik, sonKaliteSeviyesi, zayifSayac, videoAskida;
const elStub = new Proxy(function(){}, { get: (t, k) => k === 'classList' ? { add(){}, remove(){}, toggle(){} } : (k === 'style' ? {} : elStub), apply: () => elStub, set: () => true });
const $ = () => elStub;
const document = { pictureInPictureElement: null, body: { classList: { remove(){} } } };
const window = {};
const cagriDuyurusunuKapat = () => {}, cagriSesi = () => {}, konusmayiDurdur = () => {}, aramaEkraniKapat = () => {},
      bildir = () => {}, aramaKaydiYaz = () => {}, kayanEkranBildir = () => {};
const beklemeler = [];
const setTimeout = (f) => { beklemeler.push(f); return 0; };
const clearTimeout = () => {}, clearInterval = () => {};
const RTCSessionDescription = function(x){ return x; };
const ben = { uid: 'A' };
"""
js += "\n".join(islev_cikar(html, ad) for ad in ("aramaAkisiniDinle", "aramayiBitir"))
js = js.replace("function aramayiBitir(", "async function aramayiBitir_gercek(").replace(
    "async async function", "async function")
js += r"""
async function aramayiBitir(m, u){ bitirmeler.push([m, u]); return aramayiBitir_gercek(m, u); }
(async () => {
  const kur = (rol) => { kayit = []; bitirmeler = []; aramaSid = 'A_B'; aramaHedef = 'B'; aramaRolu = rol; aramaCid = 'c1';
                          pc = { close(){} }; sureSayaci = 1; aramaAkisiniDinle(); };
  // 1) görüşme sürerken kopma işareti
  kur('arayan');
  await dinleyici({ val: () => ({ durum: 'koptu', cid: 'c1' }) });
  ok('görüşme sürerken "koptu" aramayı BİTİRMİYOR', bitirmeler.length === 0, bitirmeler);
  ok('...işaret geri alınıyor (durum: kabul)', kayit.some(k => k[0] === 'update' && k[1] === 'aramalar/A_B' && k[2].durum === 'kabul'), kayit);
  ok('...arayan kopma talimatını yeniden kuruyor', kayit.some(k => k[0] === 'od-update' && k[2].durum === 'koptu'), kayit);
  // 2) çalarken kopma: çağrı biter
  kur('arayan'); sureSayaci = null;
  await dinleyici({ val: () => ({ durum: 'koptu', cid: 'c1' }) });
  ok('çalarken arayan koparsa çağrı bitiyor', bitirmeler.length === 1, bitirmeler);
  // 3) başka aramanın kaydı yok sayılıyor
  kur('aranan');
  await dinleyici({ val: () => ({ durum: 'bitti', cid: 'YENI' }) });
  ok('başka bir aramanın (yeni cid) "bitti"si bu aramayı kapatmıyor', bitirmeler.length === 0, bitirmeler);
  // 4) kabul: çalan çağrı talimatı iptal
  kur('arayan'); sureSayaci = null;
  await dinleyici({ val: () => ({ durum: 'kabul', cid: 'c1' }) });
  ok('kabulde "çalan çağrıyı sil" talimatı iptal ediliyor', kayit.some(k => k[0] === 'od-cancel' && k[1] === 'cagri/B'), kayit);
  // 5) bitirince talimatlar iptal + gecikmeli silme yalnız kendi aramasını siliyor
  kur('arayan'); beklemeler.length = 0;
  AGAC['aramalar/A_B'] = { durum: 'cagriyor', cid: 'YENI' };       // o arada yeni arama başladı
  await aramayiBitir_gercek(null, false);
  ok('bitişte iki kopma talimatı da iptal', kayit.filter(k => k[0] === 'od-cancel').map(k => k[1]).sort().join() === 'aramalar/A_B,cagri/B', kayit);
  for (const f of beklemeler) await f();
  await new Promise(r => global.setTimeout(r, 10));
  ok('gecikmeli silme YENİ aramanın kaydını silmiyor', !kayit.some(k => k[0] === 'remove' && k[1] === 'aramalar/A_B'), kayit);
  kur('arayan'); beklemeler.length = 0;
  AGAC['aramalar/A_B'] = { durum: 'bitti', cid: 'c1' };
  await aramayiBitir_gercek(null, false);
  for (const f of beklemeler) await f();
  await new Promise(r => global.setTimeout(r, 10));
  ok('kendi kaydı gecikmeyle siliniyor', kayit.some(k => k[0] === 'remove' && k[1] === 'aramalar/A_B'), kayit);
  ok('bitişte kimlik ve kabul bayrağı sıfırlanıyor', aramaCid === null && cagriKabulSuruyor === false);
  console.log(JSON.stringify(SONUC));
})().catch(e => { console.log(JSON.stringify([['çöktü', false, String(e && e.stack)]])); });
"""
# Kaynakta ikinci kez kontrol: bitiş fonksiyonu async değilse 'async async' oluşmaz
y = subprocess.run(["node", "-"], input=js, capture_output=True, text=True)
if y.returncode or not y.stdout.strip():
    print(y.stdout[-1500:], y.stderr[-2500:])
    sys.exit(1)
sonuc = json.loads(y.stdout.strip().splitlines()[-1])
for ad, k, ay in sonuc:
    print(("  ✓ " if k else "  ✗ ") + ad + ("" if k else "  — " + ay[:400]))
gecen = sum(1 for s in sonuc if s[1])
print("\n%s (%d)" % ("TUMU GECTI" if gecen == len(sonuc) else "BASARISIZ", len(sonuc)))
sys.exit(0 if gecen == len(sonuc) else 1)
