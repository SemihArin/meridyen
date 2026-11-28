#!/usr/bin/env python3
"""Meridyen — panel tasarım sisteminin bekçisi.

Panel (koyu arayüz) zamanla dağılmıştı: 5 yazı ailesi, 63 farklı yazı
boyutu, 32 farklı köşe yuvarlaklığı birikmiş, ekranlar birbirine
benzemiyordu. Hepsi :root'taki tokenlara çekildi (--yazi, --yz-*, --k-*).
Bu sınama panel CSS'ine yeniden ham değer girmesini engelliyor; yeni bir kural
yazarken tokenı kullan. Vitrin (kamuflaj mağaza) kendi tasarımında, denetlenmiyor.

İzin verilenler bilerek dar: 1.6rem'den büyük özel boyutlar ve ekrana göre
ölçeklenen min()/clamp() boyutları (oyun tahtası, avatar harfi) ve tam yuvarlak/küçük çizgi köşeleri (50%, 100px, 0-5px) ile
sohbet balonunun dört ayrı köşesi.

Tasarım dili turunda (bkz. CSS'teki "PANEL TASARIM DİLİ (sözleşme)") eklenenler:
  - sözleşme yorumu ve onun dayandığı tokenlar (yüzey, boşluk, ölçü, gölge,
    hareket) :root'ta tanımlı olmalı;
  - koyu gölge (rgba(0,0,0,…)) yalnız --golge-1/2/3 ile verilir: yükselti
    üç kademeli, ekran ekran uydurulmuş gölge yok;
  - hareket eğrisi yalnız --egri: ham cubic-bezier() yok;
  - geri dönüşsüz kullanılan her var(--x) bir yerde tanımlı olmalı (yazım
    hatası sessizce "değer yok"a düşüp kuralı öldürmesin).
"""
import io
import re
import sys

HTML = io.open("www/index.html", encoding="utf-8").read()
bas = HTML.index("/* ============ HESAP KİLİDİ (PIN)")
son = HTML.index("</style>", bas)
css = re.sub(r"/\*.*?\*/", "", HTML[bas:son], flags=re.S)

VITRIN = re.compile(r"\.(vitrin|ust-ic|urun|guven|kumas|marka|duyuru|hero|kategori|editoryal|magaza|bulten|bolum|beden|sepet|giris|kesfet|bakim|logo)\b|html\.tam-ekran \.(ust|perde|alt-cizgi)\b")

hatalar = []
kural_sayisi = 0
for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
    sec, govde = m.group(1).strip(), m.group(2)
    if not sec or sec.startswith("@") or (VITRIN.search(sec) and "#kisiPerde" not in sec):
        continue
    kural_sayisi += 1
    for aile in re.findall(r"font-family:\s*([^;}]+)", govde):
        if aile.strip() not in ("var(--yazi)", "inherit"):
            hatalar.append("%s → yazı ailesi %s (var(--yazi) kullan)" % (sec[:60], aile.strip()))
    for boy in re.findall(r"font-size:\s*([^;}]+)", govde):
        b = boy.strip()
        if b.startswith("var(--yz-") or b in ("inherit", "0"):
            continue
        if b.startswith(("min(", "clamp(")):   # oyun tahtası: ekrana göre ölçeklenen boyut
            continue
        r = re.fullmatch(r"([\d.]+)rem", b)
        if r and float(r.group(1)) >= 1.6:
            continue                      # büyük, özel boyut
        hatalar.append("%s → yazı boyutu %s (var(--yz-*) kullan)" % (sec[:60], b))
    for kose in re.findall(r"border-radius:\s*([^;}]+)", govde):
        k = kose.strip()
        if k.startswith("var(--") or k in ("50%", "100px", "99px", "999px", "0", "inherit"):
            continue
        if re.fullmatch(r"[0-5]px", k) or " " in k:   # ince çizgi / tek köşe ayarı
            continue
        hatalar.append("%s → köşe %s (var(--k-xs|sm|md|lg) kullan)" % (sec[:60], k))

    for gol in re.findall(r"box-shadow:\s*([^;}]+)", govde):
        if "rgba(0,0,0" in gol.replace(" ", ""):
            hatalar.append("%s → ham gölge %s (var(--golge-1|2|3) kullan)" % (sec[:60], gol.strip()[:50]))
    if "cubic-bezier(" in govde:
        hatalar.append("%s → ham cubic-bezier (var(--egri) kullan)" % sec[:60])

# ---- sözleşme ve tokenlar ----
if "PANEL TASARIM DİLİ (sözleşme)" not in HTML[:bas]:
    hatalar.append("panel CSS'inin başında tasarım dili sözleşmesi yorumu yok")
kok = HTML[HTML.index(":root{"):HTML.index("}", HTML.index(":root{"))]
GEREKLI = ["--zemin", "--yuzey", "--yuzey-2", "--yuzey-3", "--ayrac", "--gri-2",
           "--b-1", "--b-2", "--b-3", "--b-4", "--b-6", "--b-8", "--kenar",
           "--kontrol-s", "--kontrol-m", "--ust-yuk",
           "--golge-1", "--golge-2", "--golge-3", "--odak-halka",
           "--sure-1", "--sure-2", "--sure-3", "--egri"]
for t in GEREKLI:
    if not re.search(re.escape(t) + r"\s*:", kok):
        hatalar.append(":root'ta %s tokenı tanımlı değil" % t)

# ---- tanımsız değişken ----
tanimli = set(re.findall(r"(--[\w-]+)\s*:", HTML))            # CSS ve satır içi stil
tanimli |= set(re.findall(r"['\"](--[\w-]+)['\"]", HTML))     # JS: setProperty('--x', …)
for ad in sorted(set(re.findall(r"var\((--[\w-]+)\)", css))):  # geri dönüşsüz kullanım
    if ad not in tanimli:
        hatalar.append("var(%s) hiçbir yerde tanımlı değil" % ad)

if hatalar:
    print("Panel CSS'inde tasarım sistemi dışında %d değer:" % len(hatalar))
    for h in hatalar[:40]:
        print("  ✗ " + h)
    sys.exit(1)
print("panel tasarım sistemi korunuyor (%d kural: tek yazı ailesi, ölçekli yazı, köşe, gölge ve eğri; sözleşme ve tokenlar yerinde)." % kural_sayisi)
