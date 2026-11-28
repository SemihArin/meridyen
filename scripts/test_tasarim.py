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

if hatalar:
    print("Panel CSS'inde tasarım sistemi dışında %d değer:" % len(hatalar))
    for h in hatalar[:40]:
        print("  ✗ " + h)
    sys.exit(1)
print("panel tasarım sistemi korunuyor (%d kural: tek yazı ailesi, ölçekli yazı ve köşe)." % kural_sayisi)
