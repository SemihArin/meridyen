#!/usr/bin/env sh
# Cloudflare hızlı tüneli: medya sunucusuna internetten HTTPS ile ulaşılan bir
# adres verir (https://<rastgele>.trycloudflare.com). Hesap, alan adı, modem
# ayarı (port açma) GEREKMİYOR.
#
# Neden HTTPS şart: uygulama (web sitesi de APK da) https sayfası; tarayıcı
# https sayfadan http adrese istek atmayı engelliyor.
#
# Adres her tünel açılışında DEĞİŞİYOR. Sorun değil: bu betik yeni adresi
# .genel-adres dosyasına yazıyor, sunucu en geç 15 sn içinde veritabanına
# (sistem/medyaSunucusu) bildiriyor, uygulama da medyayı her seferinde oradaki
# adresten okuyor (mesajlarda adres değil yalnız dosya kimliği duruyor).
#
#   ./tunel.sh                      (zaten çalışıyorsa ikinci kopyayı açmaz)
#   kill "$(cat .tunel.pid)"        durdurur (ya da ./kur.sh --kaldir)
# Günlük: tunel.log
DIZIN=$(cd "$(dirname "$0")" && pwd -P)
cd "$DIZIN" || exit 1
PIDDOSYASI="$DIZIN/.tunel.pid"

if [ -f "$PIDDOSYASI" ] && kill -0 "$(cat "$PIDDOSYASI")" 2>/dev/null; then
  echo "tünel zaten çalışıyor (pid $(cat "$PIDDOSYASI"))"
  exit 0
fi
echo $$ > "$PIDDOSYASI"

CF="$(command -v cloudflared || true)"
[ -z "$CF" ] && [ -x "$DIZIN/bin/cloudflared" ] && CF="$DIZIN/bin/cloudflared"
if [ -z "$CF" ]; then
  echo "cloudflared bulunamadı (./kur.sh kurar)" >&2
  rm -f "$PIDDOSYASI"
  exit 1
fi
PORT=$("$DIZIN/venv/bin/python" -c 'import ortam,os; ortam.yukle(); print(os.environ.get("PORT","8090"))' 2>/dev/null || echo 8090)

COCUK=""
bitir() {
  [ -n "$COCUK" ] && kill "$COCUK" 2>/dev/null
  rm -f "$PIDDOSYASI" "$DIZIN/.genel-adres"
  exit 0
}
trap bitir TERM INT
trap '' HUP

while :; do
  rm -f "$DIZIN/.genel-adres"          # eski adres artık çalışmıyor: yayımlanmasın
  # --config /dev/null: ~/.cloudflared/config.yml varsa hızlı tünel açılmıyor
  "$CF" tunnel --no-autoupdate --config /dev/null --url "http://127.0.0.1:$PORT" > tunel.log 2>&1 &
  COCUK=$!
  while kill -0 "$COCUK" 2>/dev/null; do
    if [ ! -s "$DIZIN/.genel-adres" ]; then
      ADRES=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' tunel.log 2>/dev/null | head -n 1)
      if [ -n "$ADRES" ]; then
        echo "$ADRES" > "$DIZIN/.genel-adres.yeni" && mv -f "$DIZIN/.genel-adres.yeni" "$DIZIN/.genel-adres"
      fi
    fi
    sleep 2
  done
  wait "$COCUK"
  KOD=$?
  COCUK=""
  echo "$(date '+%Y-%m-%d %H:%M:%S') tünel kapandı (kod $KOD); 10 sn sonra yeniden açılıyor" >> tunel.log.gecmis
  sleep 10
done
