#!/usr/bin/env python3
"""Meridyen — başkasının yazdığı değerler CSS'e/bağlantıya girmeden süzülüyor mu?

Profil fotoğrafı/rengi, mesaj küçük resmi ve birlikte izle bağlantısı karşı
tarafın veritabanına yazdığı değerler. Süzülmezse: dış adresli "fotoğraf"
avatarı gören herkesin IP'sini sızdırıyor, tırnak kapatılarak CSS enjekte
ediliyor, javascript: bağlantısıyla dokununca betik çalışıyor. Ayrıca
okunduIsaretle: sohbetin dibinde her kaydırmada yazmıyor mu.
Gerçek fonksiyonlar index.html'den çıkarılıp Node'da koşuyor.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_oyun import islev_cikar  # noqa: E402

html = open("www/index.html", encoding="utf-8").read()
sabit = re.search(r"^const GUVENLI_FOTO = .*$", html, re.M).group(0)
js = sabit + "\n" + "\n".join(islev_cikar(html, ad) for ad in
                              ("guvenliFoto", "guvenliRenk", "cssAdres", "guvenliBaglanti", "okunduIsaretle"))
js += r"""
const sonuc = []; const ok = (ad, k) => sonuc.push([ad, !!k]);
const iyi = 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';
ok('jpeg data adresi geçer', guvenliFoto(iyi) === iyi);
ok('dış https fotoğraf reddedilir (IP sızıntısı)', guvenliFoto('https://x.com/a.png') === null);
ok('tırnakla CSS kaçışı reddedilir', guvenliFoto('data:image/png;base64,AA") url("https://x') === null);
ok('svg (betik taşıyabilir) reddedilir', guvenliFoto('data:image/svg+xml;base64,PHN2Zz4=') === null);
ok('sayı/nesne reddedilir', guvenliFoto(5) === null && guvenliFoto({}) === null);
ok('renk #rrggbb geçer', guvenliRenk('#7c9cff') === '#7c9cff');
ok('renkte CSS enjeksiyonu reddedilir', guvenliRenk('red;background:url(https://x)') === null);
ok('cssAdres: https medya geçer', cssAdres('https://medya.ornek.com/m/abc') === 'https://medya.ornek.com/m/abc');
ok('cssAdres: blob geçer', cssAdres('blob:https://a/b-c') === 'blob:https://a/b-c');
ok('cssAdres: parantezle kaçış boş', cssAdres('https://x/a)") ;}body{background:red') === '');
ok('cssAdres: javascript boş', cssAdres('javascript:alert(1)') === '');
ok('bağlantı: https geçer', guvenliBaglanti('https://youtu.be/x') === 'https://youtu.be/x');
ok('bağlantı: javascript reddedilir', guvenliBaglanti('javascript:alert(1)') === null);
ok('bağlantı: büyük harf/boşluklu javascript reddedilir', guvenliBaglanti('  JavaScript:alert(1)') === null);
ok('bağlantı: data reddedilir', guvenliBaglanti('data:text/html,<script>') === null);

// okunduIsaretle: aynı son mesajda tekrar yazmamalı
let yazim = 0;
const db = { ref: () => ({ set: () => { yazim++; return Promise.resolve(); } }) };
const firebase = { database: { ServerValue: { TIMESTAMP: 1 } } };
const ben = { uid: 'BEN' };
const aktifSohbet = { uid: 'A', sid: 'A_BEN' };
let okunduSonAnahtar = '';
let mesajlar = [{ id: 'm1' }];
for (let i = 0; i < 60; i++) okunduIsaretle();
ok('60 kaydırma olayı → tek okundu (2 yazım)', yazim === 2);
mesajlar.push({ id: 'm2' });
okunduIsaretle();
ok('yeni mesaj gelince yine yazılır', yazim === 4);
okunduIsaretle({ uid: 'C', sid: 'C_BEN' });
ok('başka bir hedef (gönderim) her zaman yazılır', yazim === 6);
console.log(JSON.stringify(sonuc));
"""
y = subprocess.run(["node", "-"], input=js, capture_output=True, text=True)
if y.returncode:
    print(y.stderr)
    sys.exit(1)
sonuc = json.loads(y.stdout.strip().splitlines()[-1])
for ad, k in sonuc:
    print(("  ✓ " if k else "  ✗ ") + ad)
gecen = sum(1 for _, k in sonuc if k)
print("\n%s (%d)" % ("TUMU GECTI" if gecen == len(sonuc) else "BASARISIZ", len(sonuc)))
sys.exit(0 if gecen == len(sonuc) else 1)
