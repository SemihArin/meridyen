#!/usr/bin/env bash
# Meridyen medya sunucusu — KURULUM.
#
# Kovanda (Android'de Termux, Raspberry Pi, Linux bilgisayar) bu klasörün
# içinden çalıştır:
#
#   ./kur.sh                 her şeyi sorarak kurar
#
# Yaptıkları (her adım yeniden çalıştırılabilir; ikinci kez çalıştırmak
# günceller, ayarları ve dosyaları silmez):
#   1. Python 3.9+ ve venv var mı bakar
#   2. venv/ oluşturur, bağımlılığı (requests) kurar
#   3. Depo klasörünü hazırlar, boş yeri söyler
#   4. HTTPS adresi: Cloudflare hızlı tüneli (cloudflared'ı kurar) ya da kendi adresin
#   5. Servis hesabı anahtarı (adresi veritabanına yazmak için; bildirim
#      sunucusu aynı cihazdaysa onunkini kullanır)
#   6. Sunucuyu (ve tüneli) kalıcı başlatır, çalıştığını denetler
#        Linux : systemd hizmetleri (açılışta başlar)
#        Termux: arka planda çalıştırıcı + Termux:Boot
#
# Seçenekler:
#   --anahtar YOL       servis hesabı JSON dosyası
#   --anahtar-yok       anahtar sorma (adres veritabanına yazılmaz)
#   --adres URL         kendi HTTPS adresin (tünel kurulmaz)
#   --tunel-yok         tünel kurma
#   --depo KLASOR       dosyaların duracağı yer
#   --hizmet-yok        sunucuyu başlatma (yalnız ortamı hazırla)
#   --hizmet-dosyasi    doldurulmuş hizmet tanımlarını yaz ve çık
#   --kaldir            durdur, kendiliğinden başlamayı kaldır (dosyalar kalır)
#   -h, --yardim
set -euo pipefail

HIZMET=meridyen-medya
TUNEL_HIZMET=meridyen-medya-tunel
DIZIN="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$DIZIN"

ANAHTAR_KAYNAGI=""; ANAHTAR_YOK=0; ADRES=""; TUNEL_YOK=0; DEPO=""; HIZMET_KUR=1
ETKILESIMLI=0
[ -t 0 ] && [ -t 1 ] && ETKILESIMLI=1

if [ -t 1 ]; then Y=$'\e[32m'; S=$'\e[33m'; K=$'\e[31m'; N=$'\e[0m'; else Y=""; S=""; K=""; N=""; fi
adim()  { printf '\n%s==>%s %s\n' "$Y" "$N" "$*"; }
uyari() { printf '%s!%s %s\n' "$S" "$N" "$*"; }
olum()  { printf '\n%sHATA:%s %s\n' "$K" "$N" "$*" >&2; exit 1; }
sor() {
  local yanit varsayilan="$2"
  if [ "$ETKILESIMLI" != 1 ]; then [ "$varsayilan" = e ]; return; fi
  read -r -p "$1 [$( [ "$varsayilan" = e ] && echo E/h || echo e/H )] " yanit || true
  yanit="${yanit:-$varsayilan}"
  [[ "$yanit" =~ ^[eEyY] ]]
}

KULLANICI="${SUDO_USER:-$(id -un)}"
yetkili() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
systemd_var() { command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; }
termux_mu() { [ -n "${TERMUX_VERSION:-}" ] || [[ "${PREFIX:-}" == *com.termux* ]]; }
BOOT_BETIGI="$HOME/.termux/boot/meridyen-medya"

hizmet_dosyasi() {   # $1 = şablon
  sed -e "s|@KULLANICI@|$KULLANICI|g" -e "s|@DIZIN@|$DIZIN|g" "$DIZIN/$1"
}

env_oku() {   # env_oku AD → .env'deki değer (yoksa boş)
  [ -f .env ] || return 0
  sed -n "s/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}$1[[:space:]]*=[[:space:]]*//p" .env | tail -n1 | sed "s/^[\"']//; s/[\"']$//"
}

env_yaz() {   # env_yaz AD DEĞER → satırı yaz/güncelle, diğerlerine dokunma
  python3 - .env "$1" "$2" <<'PYEOF'
import re, sys
yol, ad, deger = sys.argv[1:4]
satirlar = open(yol, encoding='utf-8').read().splitlines()
yeni, yazildi = [], False
for s in satirlar:
    if re.match(r'^\s*(export\s+)?%s\s*=' % re.escape(ad), s):
        if not yazildi:
            yeni.append('%s=%s' % (ad, deger))
            yazildi = True
        continue
    yeni.append(s)
if not yazildi:
    yeni.append('%s=%s' % (ad, deger))
open(yol, 'w', encoding='utf-8').write('\n'.join(yeni) + '\n')
PYEOF
}

durdur_termux() {
  local d pid
  for d in .tunel.pid .calistir.pid; do
    if [ -f "$DIZIN/$d" ]; then
      pid="$(cat "$DIZIN/$d")"
      kill "$pid" 2>/dev/null || true
      for _ in $(seq 1 25); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
      rm -f "$DIZIN/$d"
    fi
  done
  pkill -f "$DIZIN/venv/bin/python $DIZIN/medya_sunucusu.py" 2>/dev/null || true
  pkill -f "cloudflared tunnel --no-autoupdate --config /dev/null --url http://127.0.0.1:$(port_bul)" 2>/dev/null || true
}

port_bul() { local p; p="$(env_oku PORT)"; echo "${p:-8090}"; }

saglik_denetle() {   # $1 = günlük komutu; sunucu yanıt veriyor mu, dış adres geldi mi
  local port; port="$(port_bul)"
  printf 'Sunucu ayağa kalkıyor'
  for _ in $(seq 1 20); do
    if venv/bin/python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$port/saglik', timeout=2)" 2>/dev/null; then
      echo ' — çalışıyor.'; break
    fi
    printf '.'; sleep 1
  done
  venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$port/saglik', timeout=2)" 2>/dev/null \
    || { echo; uyari "Sunucu yanıt vermedi. Günlüğe bak: $1"; return 1; }
  if [ "$(env_oku MEDYA_TUNEL)" = cloudflare ] && [ -z "$(env_oku MEDYA_GENEL_ADRES)" ]; then
    printf 'Tünel adresi bekleniyor'
    for _ in $(seq 1 30); do
      [ -s .genel-adres ] && break
      printf '.'; sleep 2
    done
    echo
  fi
  venv/bin/python - "$port" <<'PYEOF' || true
import json, sys, urllib.request
d = json.load(urllib.request.urlopen('http://127.0.0.1:%s/saglik' % sys.argv[1], timeout=3))
a = d.get('genelAdres')
print('  dış adres : %s' % (a or 'YOK (uygulama sunucuyu bulamaz)'))
print('  depo      : %d dosya, %.1f MB; boş yer %d MB' % (d['dosya'], d['toplamMb'], d['bosAlanMb']))
if a:
    try:
        urllib.request.urlopen(a + '/saglik', timeout=15).read()
        print('  internetten ulaşılıyor ✓')
    except Exception as e:
        print('  ! dış adrese şu an ulaşılamadı (%s) — tünel yeni açıldıysa birkaç sn sonra düzelir' % e)
PYEOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --anahtar) [ $# -ge 2 ] || olum "--anahtar bir dosya yolu ister"; ANAHTAR_KAYNAGI="$2"; shift 2 ;;
    --anahtar-yok) ANAHTAR_YOK=1; shift ;;
    --adres) [ $# -ge 2 ] || olum "--adres bir https adresi ister"; ADRES="${2%/}"; shift 2 ;;
    --tunel-yok) TUNEL_YOK=1; shift ;;
    --depo) [ $# -ge 2 ] || olum "--depo bir klasör ister"; DEPO="$2"; shift 2 ;;
    --hizmet-yok) HIZMET_KUR=0; shift ;;
    --hizmet-dosyasi) hizmet_dosyasi meridyen-medya.service; echo "----"; hizmet_dosyasi meridyen-medya-tunel.service; exit 0 ;;
    --kaldir)
      if termux_mu; then
        durdur_termux; rm -f "$BOOT_BETIGI"
        echo "Sunucu ve tünel durduruldu, açılışta başlama kaldırıldı."
      else
        systemd_var || olum "Bu makinede systemd yok."
        for h in "$TUNEL_HIZMET" "$HIZMET"; do
          yetkili systemctl disable --now "$h" 2>/dev/null || true
          yetkili rm -f "/etc/systemd/system/$h.service"
        done
        yetkili systemctl daemon-reload
        echo "Hizmetler kaldırıldı."
      fi
      echo "Ayarlar (.env), venv/ ve depodaki dosyalar yerinde duruyor."
      exit 0 ;;
    -h|--yardim) sed -n '2,31p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) olum "bilinmeyen seçenek: $1 (yardım: ./kur.sh --yardim)" ;;
  esac
done
if [ -n "$ADRES" ] && [[ ! "$ADRES" =~ ^https:// ]]; then
  olum "Adres https:// ile başlamalı (uygulama http adrese bağlanamaz): $ADRES"
fi

# ---------------------------------------------------------------- 1) Python
adim "Python denetleniyor"
PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
  termux_mu && olum "python yok. Termux'ta: pkg install python"
  olum "python3 yok. Debian/Raspberry Pi OS: sudo apt install python3 python3-venv"
fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || olum "Python 3.9 ya da daha yenisi gerekli; bu makinede: $("$PY" --version 2>&1)"
echo "$("$PY" --version)"
if ! "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then
  uyari "Python'un venv modülü eksik."
  termux_mu && olum "Termux'ta: pkg install --reinstall python"
  if command -v apt-get >/dev/null 2>&1 && sor "python3-venv şimdi kurulsun mu (sudo apt)?" e; then
    yetkili apt-get update -qq && yetkili apt-get install -y -qq python3-venv
  else
    olum "Önce şunu çalıştır: sudo apt install python3-venv"
  fi
fi

# ---------------------------------------------------------------- 2) venv
adim "Sanal ortam ve bağımlılık (venv/)"
if [ ! -x venv/bin/python ] || ! venv/bin/python -c 'import sys' >/dev/null 2>&1; then
  rm -rf venv
  "$PY" -m venv venv
fi
venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade pip >/dev/null 2>&1 || true
venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt \
  || olum "Bağımlılık kurulamadı; yukarıdaki pip çıktısına bak (internet var mı?)"
echo "requests kurulu (tek bağımlılık; hiçbir şey derlenmedi)."

[ -f .env ] || { cp ornek.env .env; echo ".env oluşturuldu (ornek.env'den)."; }
chmod 600 .env

# ---------------------------------------------------------------- 3) depo
adim "Depo"
[ -n "$DEPO" ] && env_yaz MEDYA_DEPO "$(mkdir -p "$DEPO" && cd "$DEPO" && pwd -P)"
DEPO_YOLU="$(env_oku MEDYA_DEPO)"; DEPO_YOLU="${DEPO_YOLU:-$DIZIN/depo}"
mkdir -p "$DEPO_YOLU"
BOS_MB="$(venv/bin/python -c "import shutil,sys; print(shutil.disk_usage(sys.argv[1]).free // 1048576)" "$DEPO_YOLU")"
echo "Klasör: $DEPO_YOLU  (boş yer: $BOS_MB MB)"
[ "$BOS_MB" -lt 4096 ] && uyari "Boş yer az. Sunucu en az 1 GB boş yeri korur; dolunca yeni yükleme almaz."
if termux_mu && [[ "$DEPO_YOLU" == /storage/* || "$DEPO_YOLU" == /sdcard/* ]]; then
  uyari "Paylaşılan depolamaya (sdcard) yazmak için önce bir kez: termux-setup-storage"
fi

# ---------------------------------------------------------------- 4) HTTPS adresi
adim "Dış adres (HTTPS)"
[ -n "$ADRES" ] && { env_yaz MEDYA_GENEL_ADRES "$ADRES"; env_yaz MEDYA_TUNEL yok; }
if [ -n "$(env_oku MEDYA_GENEL_ADRES)" ]; then
  echo "Kendi adresin: $(env_oku MEDYA_GENEL_ADRES) (tünel kullanılmıyor)"
  env_yaz MEDYA_TUNEL yok
elif [ "$TUNEL_YOK" = 1 ]; then
  env_yaz MEDYA_TUNEL yok
  uyari "Tünel yok, adres yok: uygulama sunucuyu bulamaz. Sonra: ./kur.sh --adres https://..."
else
  env_yaz MEDYA_TUNEL cloudflare
  if ! command -v cloudflared >/dev/null 2>&1 && [ ! -x bin/cloudflared ]; then
    echo "Uygulamanın sunucuya ulaşması için Cloudflare hızlı tüneli kuruluyor"
    echo "(ücretsiz, hesap ve port açma gerekmez)."
    if termux_mu; then
      pkg install -y cloudflared || olum "cloudflared kurulamadı: pkg install cloudflared"
    else
      case "$(uname -m)" in
        x86_64|amd64) MIM=amd64 ;; aarch64|arm64) MIM=arm64 ;; armv7l|armv6l|arm*) MIM=arm ;; i?86) MIM=386 ;;
        *) olum "Bu işlemci ($(uname -m)) için cloudflared yok; --adres ile kendi adresini ver." ;;
      esac
      mkdir -p bin
      venv/bin/python - "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$MIM" bin/cloudflared <<'PYEOF' \
        || olum "cloudflared indirilemedi (internet?)"
import sys, requests
y = requests.get(sys.argv[1], timeout=(15, 300), stream=True)
y.raise_for_status()
with open(sys.argv[2] + '.yeni', 'wb') as f:
    for p in y.iter_content(1 << 16):
        f.write(p)
import os; os.replace(sys.argv[2] + '.yeni', sys.argv[2]); os.chmod(sys.argv[2], 0o755)
PYEOF
    fi
  fi
  CF="$(command -v cloudflared || echo "$DIZIN/bin/cloudflared")"
  echo "cloudflared: $("$CF" --version 2>&1 | head -n1)"
fi

# ---------------------------------------------------------------- 5) anahtar
adim "Servis hesabı anahtarı (adresi veritabanına yazmak için)"
anahtar_dogrula() {
  venv/bin/python - "$1" <<'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding='utf-8'))
except Exception as e:
    sys.exit('okunamadı: %s' % e)
if d.get('type') != 'service_account' or not d.get('private_key') or not d.get('client_email'):
    sys.exit('bu bir servis hesabı anahtarı değil')
print(d.get('project_id', '?'))
PYEOF
}
MEVCUT="$(env_oku MERIDYEN_SERVIS_HESABI_DOSYASI)"
KOMSU="$(cd "$DIZIN/.." && pwd -P)/sunucu/servis-hesabi.json"
if [ -n "$ANAHTAR_KAYNAGI" ]; then
  [ -f "$ANAHTAR_KAYNAGI" ] || olum "anahtar dosyası yok: $ANAHTAR_KAYNAGI"
  anahtar_dogrula "$ANAHTAR_KAYNAGI" >/dev/null || olum "anahtar geçersiz: $ANAHTAR_KAYNAGI"
  install -m 600 "$ANAHTAR_KAYNAGI" "$DIZIN/servis-hesabi.json"
  env_yaz MERIDYEN_SERVIS_HESABI_DOSYASI "$DIZIN/servis-hesabi.json"
elif [ -n "$MEVCUT" ] && [ -f "$MEVCUT" ]; then
  :
elif [ "$ANAHTAR_YOK" = 1 ]; then
  :
elif [ -f "$KOMSU" ] && sor "Bildirim sunucusunun anahtarı bulundu ($KOMSU). Kullanılsın mı?" e; then
  env_yaz MERIDYEN_SERVIS_HESABI_DOSYASI "$KOMSU"
elif [ "$ETKILESIMLI" = 1 ]; then
  echo "Firebase konsolu → Proje ayarları → Servis hesapları → \"Yeni özel anahtar oluştur\""
  read -r -p "JSON dosyasının yolu (boş: atla): " ANAHTAR_KAYNAGI || true
  ANAHTAR_KAYNAGI="${ANAHTAR_KAYNAGI%\'}"; ANAHTAR_KAYNAGI="${ANAHTAR_KAYNAGI#\'}"; ANAHTAR_KAYNAGI="${ANAHTAR_KAYNAGI/#\~/$HOME}"
  if [ -n "$ANAHTAR_KAYNAGI" ]; then
    anahtar_dogrula "$ANAHTAR_KAYNAGI" >/dev/null || olum "anahtar geçersiz: $ANAHTAR_KAYNAGI"
    install -m 600 "$ANAHTAR_KAYNAGI" "$DIZIN/servis-hesabi.json"
    env_yaz MERIDYEN_SERVIS_HESABI_DOSYASI "$DIZIN/servis-hesabi.json"
  fi
fi
MEVCUT="$(env_oku MERIDYEN_SERVIS_HESABI_DOSYASI)"
if [ -n "$MEVCUT" ]; then
  P="$(anahtar_dogrula "$MEVCUT")" || olum "anahtar geçersiz: $MEVCUT"
  echo "Anahtar: $MEVCUT (proje: $P)"
else
  uyari "Anahtar yok: sunucunun adresi veritabanına yazılmayacak, uygulama sunucuyu"
  uyari "bulamayacak ve medyayı eskisi gibi Firebase'e yükleyecek. Sonra: ./kur.sh --anahtar YOL"
fi
[ "$KULLANICI" != "$(id -un)" ] && chown -R "$KULLANICI" .env venv "$DEPO_YOLU" 2>/dev/null || true

# ---------------------------------------------------------------- 6) başlat
TUNEL_ACIK=0; [ "$(env_oku MEDYA_TUNEL)" = cloudflare ] && [ -z "$(env_oku MEDYA_GENEL_ADRES)" ] && TUNEL_ACIK=1
if [ "$HIZMET_KUR" = 1 ] && termux_mu; then
  adim "Termux: arka planda çalıştırma"
  durdur_termux
  # Çıktıları /dev/null'a: arka plandaki süreç kurulumun çıktısını açık tutmasın
  nohup "$DIZIN/calistir.sh" >/dev/null 2>&1 </dev/null &
  if [ "$TUNEL_ACIK" = 1 ]; then nohup "$DIZIN/tunel.sh" >/dev/null 2>&1 </dev/null & fi
  mkdir -p "$(dirname "$BOOT_BETIGI")"
  {
    echo "#!${PREFIX:-/data/data/com.termux/files/usr}/bin/sh"
    echo "# Meridyen medya sunucusu — telefon açılınca Termux:Boot çalıştırır (kur.sh yazdı)."
    echo "termux-wake-lock"
    echo "\"$DIZIN/calistir.sh\" &"
    [ "$TUNEL_ACIK" = 1 ] && echo "\"$DIZIN/tunel.sh\" &"
    echo "wait"
  } > "$BOOT_BETIGI"
  chmod 700 "$BOOT_BETIGI"
  sleep 1
  saglik_denetle "$DIZIN/medya.log" || true
  echo
  echo "Günlük:  tail -f $DIZIN/medya.log   (tünel: $DIZIN/tunel.log)"
  echo "Durdur:  ./kur.sh --kaldir"
  echo "${S}Bildirim sunucusundaki gibi:${N} Termux'un pil kısıtlaması kapalı, Termux:Boot bir kez açılmış olmalı."
  HIZMET_KUR=0
fi
if [ "$HIZMET_KUR" = 1 ] && ! systemd_var; then
  uyari "systemd yok; elle başlatmak için:"
  echo "    cd $DIZIN && nohup ./calistir.sh >/dev/null 2>&1 &"
  [ "$TUNEL_ACIK" = 1 ] && echo "    cd $DIZIN && nohup ./tunel.sh >/dev/null 2>&1 &"
  HIZMET_KUR=0
fi
if [ "$HIZMET_KUR" = 1 ] && sor "Sunucu açılışta kendiliğinden başlayan bir hizmet olarak kurulsun mu?" e; then
  adim "systemd hizmeti ($HIZMET, kullanıcı: $KULLANICI)"
  G="$(mktemp)"
  hizmet_dosyasi meridyen-medya.service > "$G"; yetkili install -m 644 "$G" "/etc/systemd/system/$HIZMET.service"
  if [ "$TUNEL_ACIK" = 1 ]; then
    hizmet_dosyasi meridyen-medya-tunel.service > "$G"; yetkili install -m 644 "$G" "/etc/systemd/system/$TUNEL_HIZMET.service"
  else
    yetkili systemctl disable --now "$TUNEL_HIZMET" 2>/dev/null || true
    yetkili rm -f "/etc/systemd/system/$TUNEL_HIZMET.service"
  fi
  rm -f "$G"
  yetkili systemctl daemon-reload
  yetkili systemctl enable "$HIZMET" >/dev/null 2>&1; yetkili systemctl restart "$HIZMET"
  if [ "$TUNEL_ACIK" = 1 ]; then yetkili systemctl enable "$TUNEL_HIZMET" >/dev/null 2>&1; yetkili systemctl restart "$TUNEL_HIZMET"; fi
  saglik_denetle "journalctl -u $HIZMET -e" || true
  echo
  echo "Günlük: journalctl -u $HIZMET -f    Kaldır: ./kur.sh --kaldir"
fi

adim "Bitti"
echo "Uygulama sunucuyu sistem/medyaSunucusu'ndan buluyor; yeni fotoğraf ve videolar buraya yüklenir."
echo "Sunucuya ulaşılamazsa uygulama kendiliğinden eski yola (Firebase) döner."
