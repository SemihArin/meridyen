#!/usr/bin/env python3
"""Meridyen — akış/hikaye/sohbet paylaşımında "Dosya okunamadı" hatasının sınaması.

Görsel bütünüyle base64'e çevrilip <img>'e veriliyordu: HEIC/HEIF (telefonların
"yüksek verimli fotoğraf"ı) WebView'da açılamıyor, türü boş gelen dosya görsel
sayılmıyor, gerçek sebep yutulup hep "Dosya okunamadı." yazıyordu.

Bölüm 1 (her yerde, Node): gerçek fonksiyonlar index.html'den çıkarılıp
taklit tarayıcı nesneleriyle koşturulur:
  - gorselMi: türü boş ".HEIC" görsel sayılır; türü boş ".txt" sayılmaz.
  - gorselCoz zinciri: createImageBitmap → blob <img> → yerel çözücü (APK);
    üçü de düşerse HEIC'e özgü / genel açıklayıcı metin.
  - aynı dosya iki kez sıkıştırılınca bir kez çözülür; hata önbellekte kalmaz.
  - dosyaHataMetni: FileReader erişim reddi (NotReadableError) "buluttan indir"
    metnine çevrilir.
Bölüm 2 (Playwright + Chromium varsa): gerçek tarayıcıda PNG sıkıştırılır,
bozuk .heic HEIC metniyle düşer, yerel çözücü taklidiyle aynı dosya açılır.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_oyun import islev_cikar  # noqa: E402

KOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
html = open(os.path.join(KOK, "www", "index.html"), encoding="utf-8").read()


def islevler(*adlar):
    parca = []
    for ad in adlar:
        govde = islev_cikar(html, ad)
        if ("async function " + ad + "(") in html:
            govde = "async " + govde
        parca.append(govde)
    return "\n".join(parca)


def satir(ad):
    """`const AD = ...;` tek satırlık tanımı al."""
    bas = html.index("const " + ad + " ")
    return html[bas:html.index("\n", bas)]


ADLAR = ("dosyaOku", "gorselMi", "videoMu", "heicMi", "gorselHatasi", "dosyaHataMetni",
         "paylasimHataMetni", "resmeYukle", "gorselCozumBirak", "gorselCoz", "gorselSikistir")
KOD = "\n".join([satir("GORSEL_UZANTI"), satir("gorselCozumKes"), satir("GORSEL_TUTMA_MS"), islevler(*ADLAR)])
# Node bölümünde tutma süresi kısaltılıyor (sayaç sınaması saniyeler sürmesin)
KOD_HIZLI = KOD.replace(satir("GORSEL_TUTMA_MS"), "const GORSEL_TUTMA_MS = 60;")

basarisiz = 0


def denetle(ad, kosul, ek=""):
    global basarisiz
    print(("  ✓ " if kosul else "  ✗ ") + ad + ("" if kosul else "  " + ek))
    if not kosul:
        basarisiz += 1


# ---------------- Bölüm 1: Node ----------------
NODE = r"""
const KOD = %s;
const sonuc = {};
function ortam(o) {
  /* o.bitmap: createImageBitmap başarılı mı; o.img: blob <img> açılır mı;
     o.yerli: MeridyenKopru.gorselJpeg sonucu (null = düşer, undefined = yok) */
  const say = { bitmap: 0, img: 0, yerli: 0, oku: 0 };
  const T = {
    say,
    createImageBitmap: async () => { say.bitmap++;
      if (o.gecikme) await new Promise(z => setTimeout(z, o.gecikme));
      if (o.bitmap) { const b = { width: 4000, height: 3000, kapali: false, close() { b.kapali = true; say.kapat = (say.kapat || 0) + 1; } }; return b; }
      throw new Error('InvalidStateError'); },
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} },
    Image: function () {
      const i = this; i.naturalWidth = 0;
      Object.defineProperty(i, 'src', { set(v) {
        say.img++;
        const ac = v === 'blob:x' ? o.img : String(v).startsWith('data:image/jpeg');
        setTimeout(() => { if (ac) { i.naturalWidth = i.width = 2400; i.height = 1800; i.onload(); } else i.onerror(); }, 0);
      } });
    },
    FileReader: function () {
      const r = this; r.addEventListener = (n, f) => { r._son = f; };
      r.readAsDataURL = () => { say.oku++; setTimeout(() => {
        if (o.okumaHatasi) { r.error = { name: 'NotReadableError' }; r.onerror(); }
        else { r.result = 'data:image/heic;base64,QUJD'; r.onload(); }
        r._son && r._son(); }, 0); };
      r.abort = () => {};
    },
    window: {},
    navigator: { onLine: true },
    document: { createElement: () => ({ getContext: () => ({ drawImage: (g) => { if (g && g.kapali) say.kapaliCizim = (say.kapaliCizim || 0) + 1; } }), toDataURL: () => 'data:image/jpeg;base64,' + 'A'.repeat(100) }) },
    setTimeout, clearTimeout, Promise, Error, WeakMap, Math, String,
  };
  if (o.yerli !== undefined) T.window.MeridyenKopru = { gorselJpegVar: true,
    gorselJpeg: async (b64) => { say.yerli++; T.son64 = b64; return o.yerli; } };
  const ad = Object.keys(T).filter(k => k !== 'say');
  const f = new Function(...ad, KOD + '\nreturn { gorselMi, videoMu, heicMi, gorselCoz, gorselSikistir, dosyaHataMetni, paylasimHataMetni };');
  return Object.assign(f(...ad.map(k => T[k])), { T });
}
(async () => {
  const D = (ad, tur) => ({ name: ad, type: tur, size: 1000 });
  const m = ortam({});
  sonuc.mi = [m.gorselMi(D('IMG_1.HEIC', '')), m.gorselMi(D('a.jpg', 'image/jpeg')),
              m.gorselMi(D('not.txt', '')), m.gorselMi(D('v.mp4', 'video/mp4')),
              m.gorselMi(D('x.heic', 'application/octet-stream')), m.gorselMi(D('x.zip', 'application/zip'))];

  let e1 = ortam({ bitmap: true });
  let d = D('a.jpg', 'image/jpeg');
  await e1.gorselSikistir(d, 1400, 800 * 1024); await e1.gorselSikistir(d, 480, 60 * 1024);
  sonuc.birKez = e1.T.say;

  let e2 = ortam({ bitmap: false, img: true });
  await e2.gorselCoz(D('a.png', 'image/png'));
  sonuc.imgDali = e2.T.say;

  let e3 = ortam({ bitmap: false, img: false, yerli: 'data:image/jpeg;base64,/9j/' });
  const r3 = await e3.gorselCoz(D('IMG_2.HEIC', ''));
  sonuc.yerliDali = { say: e3.T.say, b64: e3.T.son64, en: r3.naturalWidth };

  let e4 = ortam({ bitmap: false, img: false });
  const d4 = D('IMG_3.heic', 'image/heic');
  try { await e4.gorselCoz(d4); sonuc.heic = 'düşmedi'; } catch (e) { sonuc.heic = e4.dosyaHataMetni(e, d4); }
  try { await e4.gorselCoz(d4); } catch (e) {}
  sonuc.hataOnbellekte = e4.T.say.bitmap;

  let e5 = ortam({ bitmap: false, img: false, yerli: null });
  const d5 = D('bozuk.png', 'image/png');
  try { await e5.gorselCoz(d5); } catch (e) { sonuc.genel = e5.dosyaHataMetni(e, d5); }

  let e6 = ortam({ bitmap: false, img: false, yerli: 'x', okumaHatasi: true });
  const d6 = D('bulut.heic', '');
  try { await e6.gorselCoz(d6); } catch (e) { sonuc.erisim = e6.dosyaHataMetni(e, d6); }
  /* Yavaş çözme (tutma süresinden uzun): görsel kullanılmadan kapatılmamalı */
  let e7 = ortam({ bitmap: true, gecikme: 200 });
  const d7 = D('yavas.jpg', 'image/jpeg');
  await Promise.all([e7.gorselSikistir(d7, 1400, 800 * 1024), e7.gorselSikistir(d7, 480, 60 * 1024)]);
  sonuc.yavas = { bitmap: e7.T.say.bitmap, kapaliCizim: e7.T.say.kapaliCizim || 0 };
  await new Promise(z => setTimeout(z, 200));
  sonuc.birakildi = e7.T.say.kapat || 0;
  await e7.gorselSikistir(d7, 600, 90 * 1024);
  sonuc.yenidenCozuldu = e7.T.say.bitmap;
  sonuc.video = [m.videoMu(D('VID_1.mp4', '')), m.videoMu(D('a.mov', 'video/quicktime')), m.videoMu(D('a.jpg', 'image/jpeg'))];
  sonuc.izin = m.paylasimHataMetni({ code: 'PERMISSION_DENIED', message: 'x' }, 'Gönderi');
  sonuc.ag = m.paylasimHataMetni(new Error('medya sunucusu yanıt vermedi'), 'Hikaye');
  process.stdout.write(JSON.stringify(sonuc));
})().catch(e => { process.stdout.write(JSON.stringify({ hata: String(e && e.stack || e) })); });
""" % json.dumps(KOD_HIZLI)

print("Bölüm 1 — çözme zinciri ve hata metinleri (Node)")
cikti = subprocess.run(["node", "-"], input=NODE, capture_output=True, text=True, timeout=60)
try:
    s = json.loads(cikti.stdout)
except ValueError:
    print(cikti.stdout, cikti.stderr)
    sys.exit(1)
if "hata" in s:
    print(s["hata"])
    sys.exit(1)
denetle("türü boş .HEIC görsel sayılıyor", s["mi"][0] is True)
denetle("image/jpeg görsel", s["mi"][1] is True)
denetle("türü boş .txt görsel sayılmıyor", s["mi"][2] is False)
denetle("video görsel sayılmıyor", s["mi"][3] is False)
denetle("octet-stream .heic görsel sayılıyor", s["mi"][4] is True)
denetle("application/zip görsel sayılmıyor", s["mi"][5] is False)
denetle("tam + küçük sıkıştırma tek çözme", s["birKez"]["bitmap"] == 1, str(s["birKez"]))
denetle("createImageBitmap varken dosya base64'e okunmuyor", s["birKez"]["oku"] == 0, str(s["birKez"]))
denetle("createImageBitmap düşünce blob <img> açıyor", s["imgDali"]["img"] == 1 and s["imgDali"]["oku"] == 0, str(s["imgDali"]))
denetle("ikisi de düşünce yerel çözücü çağrılıyor", s["yerliDali"]["say"]["yerli"] == 1, str(s["yerliDali"]))
denetle("yerel çözücüye 'data:' öneki olmadan base64 gidiyor", s["yerliDali"]["b64"] == "QUJD", str(s["yerliDali"]["b64"]))
denetle("yerel çözücünün JPEG'i görsel olarak açılıyor", s["yerliDali"]["en"] == 2400)
denetle("HEIC düşünce HEIC'e özgü metin", "HEIC" in s.get("heic", "") and "Yüksek verimli" in s.get("heic", ""), s.get("heic"))
denetle("hata önbellekte kalmıyor (yeniden deneme yeniden çözüyor)", s["hataOnbellekte"] == 2, str(s["hataOnbellekte"]))
denetle("HEIC olmayan bozuk görsel genel metin", "açılamadı" in s.get("genel", "") and "HEIC" not in s.get("genel", ""), s.get("genel"))
denetle("erişim reddi 'cihaza indir' metni", "erişim vermedi" in s.get("erisim", ""), s.get("erisim"))
denetle("yavaş çözmede iki istek tek çözme", s["yavas"]["bitmap"] == 1, str(s["yavas"]))
denetle("yavaş çözmede görsel kullanılmadan kapatılmıyor", s["yavas"]["kapaliCizim"] == 0, str(s["yavas"]))
denetle("süre dolunca görsel bırakılıyor (close)", s["birakildi"] == 1, str(s["birakildi"]))
denetle("bırakıldıktan sonra yeniden çözülüyor", s["yenidenCozuldu"] == 2, str(s["yenidenCozuldu"]))
denetle("türsüz .mp4 video sayılıyor", s["video"] == [True, True, False], str(s["video"]))
denetle("izin reddi metni", "izin vermedi" in s["izin"] and s["izin"].startswith("Gönderi"), s["izin"])
denetle("diğer hatada gerçek sebep", "medya sunucusu yanıt vermedi" in s["ag"] and s["ag"].startswith("Hikaye"), s["ag"])

# Paylaşım yerleri: "Dosya okunamadı." sabit metni kalmadı, hepsi gorselMi'yi kullanıyor
denetle("sabit 'Dosya okunamadı.' metni kalmadı", "bildir('Dosya okunamadı.')" not in html)
denetle("sabit 'Paylaşılamadı.' metni kalmadı", "'Paylaşılamadı.'" not in html and "'Hikaye paylaşılamadı.'" not in html)
denetle("video dalları videoMu kullanıyor", html.count("videoMu(dosya)") >= 3)
denetle("görsel dallarında dosya.type.startsWith('image/') kalmadı",
        "} else if (dosya.type.startsWith('image/'))" not in html and "if (dosya.type.startsWith('image/')) {" not in html)
denetle("gorselMi akış + hikaye + sohbette kullanılıyor", html.count("gorselMi(dosya)") >= 3)

# ---------------- Bölüm 2: gerçek Chromium ----------------
TARAYICI = r"""
const { chromium } = require('playwright');
const KOD = %s;
(async () => {
  const b = await chromium.launch();
  const s = await b.newPage();
  await s.setContent('<html><body></body></html>');
  await s.addScriptTag({ content: KOD + '\nwindow.__g = { gorselSikistir, gorselCoz, dosyaHataMetni, gorselMi };' });
  const r = await s.evaluate(async () => {
    const o = {};
    const c = document.createElement('canvas'); c.width = 3000; c.height = 2000;
    const x = c.getContext('2d'); x.fillStyle = '#c33'; x.fillRect(0, 0, 3000, 2000);
    const png = await new Promise(z => c.toBlob(z, 'image/png'));
    const f = new File([png], 'foto.png', { type: 'image/png' });
    const j = await __g.gorselSikistir(f, 1400, 800 * 1024);
    const im = new Image(); await new Promise(z => { im.onload = z; im.src = j; });
    o.png = { jpeg: j.startsWith('data:image/jpeg'), en: im.width, boy: im.height };
    const bozuk = new File([new Uint8Array([0, 0, 0, 24, 102, 116, 121, 112, 104, 101, 105, 99])], 'IMG_9.HEIC', { type: '' });
    o.mi = __g.gorselMi(bozuk);
    try { await __g.gorselCoz(bozuk); o.heic = 'düşmedi'; } catch (e) { o.heic = __g.dosyaHataMetni(e, bozuk); }
    /* APK'daki yerel çözücünün taklidi: gerçek bir JPEG döndürür */
    const ufak = document.createElement('canvas'); ufak.width = 2400; ufak.height = 1600;
    ufak.getContext('2d').fillRect(0, 0, 10, 10);
    window.MeridyenKopru = { gorselJpegVar: true, gorselJpeg: async () => ufak.toDataURL('image/jpeg', 0.9) };
    const bozuk2 = new File([bozuk], 'IMG_10.HEIC', { type: '' });
    const j2 = await __g.gorselSikistir(bozuk2, 1400, 800 * 1024);
    const im2 = new Image(); await new Promise(z => { im2.onload = z; im2.src = j2; });
    o.yerli = { en: im2.width, boy: im2.height };
    return o;
  });
  await b.close();
  process.stdout.write(JSON.stringify(r));
})().catch(e => { process.stdout.write(JSON.stringify({ hata: String(e && e.stack || e) })); });
""" % json.dumps(KOD)

print("Bölüm 2 — gerçek Chromium")
pw = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, text=True)
if pw.returncode != 0:
    print("  - Playwright yok: atlandı (Bölüm 1 çalıştı)")
else:
    c = subprocess.run(["node", "-"], input=TARAYICI, capture_output=True, text=True, timeout=120)
    try:
        t = json.loads(c.stdout)
    except ValueError:
        t = {"hata": c.stdout + c.stderr}
    if "hata" in t:
        denetle("tarayıcı sınaması çalıştı", False, t["hata"][:600])
    else:
        denetle("3000×2000 PNG → 1400×933 JPEG", t["png"] == {"jpeg": True, "en": 1400, "boy": 933}, str(t["png"]))
        denetle("türü boş .HEIC görsel sayılıyor", t["mi"] is True)
        denetle("çözülemeyen HEIC → HEIC metni", "HEIC" in t["heic"], t["heic"])
        denetle("yerel çözücüyle aynı HEIC açılıp 1400×933'e iniyor", t["yerli"] == {"en": 1400, "boy": 933}, str(t["yerli"]))

print()
if basarisiz:
    print("BAŞARISIZ: %d denetim" % basarisiz)
    sys.exit(1)
print("Tümü geçti.")
