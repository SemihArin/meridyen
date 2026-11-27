#!/usr/bin/env bash
# Graphify bilgi grafını günceller (yalnız kod, LLM yok, ~2 sn).
#
# NEDEN DÜZ `graphify update .` DEĞİL: uygulamanın asıl kodu www/index.html'in
# İÇİNDEKİ <script> bloğunda (~18 bin satır JS) ve Graphify HTML içini
# ayrıştırmıyor — düz çalıştırınca uygulamanın tek bir fonksiyonu bile grafa
# girmiyordu. Bu betik önce satır içi JS'i .graf-kaynak/index.html.js'e
# çıkarıyor; JS dışı satırlar BOŞ bırakılıyor, böylece graftaki satır
# numaraları www/index.html'dekilerle birebir aynı.
#
# .graf-kaynak/ ve graphify-out/ depoya girmiyor (her oturum başında yeniden
# üretiliyor). Graphify .gitignore'a uyduğu için ilk kurulum --no-gitignore ile
# yapılıyor; hariç tutulacaklar .graphifyignore'da. Graphify bu ayarı
# hatırlıyor, sonraki `update`'ler de aynı kapsamla çalışıyor.
set -euo pipefail
KOK="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$KOK"
G="${GRAPHIFY:-$(command -v graphify || echo "$HOME/.cache/meridyen-araclar/graphify-venv/bin/graphify")}"
[ -x "$G" ] || { echo "graphify kurulu değil (oturum başlangıcı kancası kurar)" >&2; exit 0; }

python3 - <<'PYEOF'
import os, re
satirlar = open('www/index.html', encoding='utf-8').read().split('\n')
cikti, ic = [''] * len(satirlar), False
for i, s in enumerate(satirlar):
    if re.match(r'^<script(?![^>]*\bsrc=)[^>]*>\s*$', s):
        ic = True
        continue
    if ic and s.startswith('</script>'):
        ic = False
        continue
    if ic:
        cikti[i] = s
os.makedirs('.graf-kaynak', exist_ok=True)
yol = '.graf-kaynak/index.html.js'
yeni = '// ÜRETİLDİ (scripts/graf_guncelle.sh) — www/index.html satır içi JS; satır numaraları aynı. Düzenleme!\n' \
       + '\n'.join(cikti[1:])
# İçerik aynıysa dokunma: Graphify önbelleği dosyayı yeniden çözmesin
if not os.path.exists(yol) or open(yol, encoding='utf-8').read() != yeni:
    open(yol, 'w', encoding='utf-8').write(yeni)
PYEOF

if [ -f graphify-out/graph.json ]; then
  "$G" update . 2>&1 | grep -E "Rebuilt|error|Error" || true
else
  "$G" extract . --code-only --no-gitignore 2>&1 | grep -E "wrote .*graph.json|error|Error" || true
  "$G" cluster-only . 2>&1 | grep -E "GRAPH_REPORT|error|Error" || true
fi
