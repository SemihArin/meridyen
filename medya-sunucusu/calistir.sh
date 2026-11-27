#!/usr/bin/env sh
# Medya sunucusunu arka planda çalıştırır; çıkarsa ya da çökerse 5 sn sonra
# yeniden başlatır. systemd'nin olmadığı yerler için (Android'de Termux): kur.sh
# bunu başlatıyor, telefon açılınca da Termux:Boot ile kendiliğinden başlıyor.
#
#   ./calistir.sh                   (zaten çalışıyorsa ikinci kopyayı açmaz)
#   kill "$(cat .calistir.pid)"     durdurur (ya da ./kur.sh --kaldir)
#
# Günlük: medya.log (5 MB'ı geçince medya.log.1'e taşınır).
DIZIN=$(cd "$(dirname "$0")" && pwd -P)
cd "$DIZIN" || exit 1
PIDDOSYASI="$DIZIN/.calistir.pid"

if [ -f "$PIDDOSYASI" ] && kill -0 "$(cat "$PIDDOSYASI")" 2>/dev/null; then
  echo "zaten çalışıyor (pid $(cat "$PIDDOSYASI"))"
  exit 0
fi
echo $$ > "$PIDDOSYASI"

# Android ekran kapanınca işlemciyi uyutuyor ve ağı kesiyor.
if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock; fi

COCUK=""
bitir() {
  [ -n "$COCUK" ] && kill "$COCUK" 2>/dev/null
  rm -f "$PIDDOSYASI"
  exit 0
}
trap bitir TERM INT
trap '' HUP

while :; do
  if [ -f medya.log ] && [ "$(wc -c < medya.log)" -gt 5242880 ]; then
    mv -f medya.log medya.log.1
  fi
  "$DIZIN/venv/bin/python" "$DIZIN/medya_sunucusu.py" >> medya.log 2>&1 &
  COCUK=$!
  wait "$COCUK"
  KOD=$?
  COCUK=""
  echo "$(date '+%Y-%m-%d %H:%M:%S') sunucu çıktı (kod $KOD); 5 sn sonra yeniden başlıyor" >> medya.log
  sleep 5
done
