#!/usr/bin/env bash
# Meridyen medya sunucusu — KURULUM.
#
# Kovanda (Android'de Termux, Raspberry Pi, Linux bilgisayar) bu klasörün
# içinden çalıştır:
#
#   ./kur.sh
#
# Yaptıkları (her adım yeniden çalıştırılabilir; ikinci kez çalıştırmak
# günceller, ayarları ve dosyaları silmez):
#   1. Python 3.9+ ve venv var mı bakar
#   2. venv/ oluşturur, bağımlılığı (requests) kurar
#   3. Depo klasörünü hazırlar, boş yeri söyler
#   4. Sunucuyu kalıcı başlatır, çalıştığını denetler
#        Linux : systemd hizmeti (açılışta başlar)
#        Termux: arka planda çalıştırıcı + Termux:Boot
#
# ANAHTAR YOK, TÜNEL YOK: sunucu veritabanına hiçbir şey yazmıyor. Kalıcı
# linkini bu cihazın portuna (varsayılan 8090) yönlendir, sonra linki
# uygulamada Ayarlar → Yönetim → Kovan → Medya sunucusu'na yaz.
#
# Seçenekler:
#   --depo KLASOR       dosyaların duracağı yer
#   --port N            dinlenen port (varsayılan 8090)
#   --hizmet-yok        sunucuyu başlatma (yalnız ortamı hazırla)
#   --hizmet-dosyasi    doldurulmuş hizmet tanımını yaz ve çık
#   --kaldir            durdur, kendiliğinden başlamayı kaldır (dosyalar kalır)
#   -h, --yardim
set -euo pipefail

HIZMET=meridyen-medya
DIZIN="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$DIZIN"

DEPO=""; PORT_YENI=""; HIZMET_KUR=1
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

hizmet_dosyasi() {
  sed -e "s|@KULLANICI@|$KULLANICI|g" -e "s|@DIZIN@|$DIZIN|g" "$DIZIN/meridyen-medya.service"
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

port_bul() { local p; p="$(env_oku PORT)"; echo "${p:-8090}"; }

durdur_termux() {
  local pid
  if [ -f "$DIZIN/.calistir.pid" ]; then
    pid="$(cat "$DIZIN/.calistir.pid")"
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 25); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    rm -f "$DIZIN/.calistir.pid"
  fi
  pkill -f "$DIZIN/venv/bin/python $DIZIN/medya_sunucusu.py" 2>/dev/null || true
  # Eski sürümden kalan tünel (artık kullanılmıyor)
  if [ -f "$DIZIN/.tunel.pid" ]; then kill "$(cat "$DIZIN/.tunel.pid")" 2>/dev/null || true; rm -f "$DIZIN/.tunel.pid"; fi
}

saglik_denetle() {   # $1 = günlük komutu
  local port; port="$(port_bul)"
  printf 'Sunucu ayağa kalkıyor'
  for _ in $(seq 1 20); do
    if venv/bin/python - "$port" <<'PYEOF' 2>/dev/null
import json, sys, urllib.request
d = json.load(urllib.request.urlopen('http://127.0.0.1:%s/saglik' % sys.argv[1], timeout=2))
print(' — çalışıyor.')
print('  yerel adres: http://127.0.0.1:%s' % sys.argv[1])
print('  depo       : %d dosya, %.1f MB; boş yer %d MB' % (d['dosya'], d['toplamMb'], d['bosAlanMb']))
PYEOF
    then return 0; fi
    printf '.'; sleep 1
  done
  echo
  uyari "Sunucu yanıt vermedi. Günlüğe bak: $1"
  return 1
}

while [ $# -gt 0 ]; do
  case "$1" in
    --depo) [ $# -ge 2 ] || olum "--depo bir klasör ister"; DEPO="$2"; shift 2 ;;
    --port) [ $# -ge 2 ] || olum "--port bir sayı ister"; PORT_YENI="$2"; shift 2 ;;
    --hizmet-yok) HIZMET_KUR=0; shift ;;
    --hizmet-dosyasi) hizmet_dosyasi; exit 0 ;;
    --kaldir)
      if termux_mu; then
        durdur_termux; rm -f "$BOOT_BETIGI"
        echo "Sunucu durduruldu, açılışta başlama kaldırıldı."
      else
        systemd_var || olum "Bu makinede systemd yok."
        for h in meridyen-medya-tunel "$HIZMET"; do
          yetkili systemctl disable --now "$h" 2>/dev/null || true
          yetkili rm -f "/etc/systemd/system/$h.service"
        done
        yetkili systemctl daemon-reload
        echo "Hizmet kaldırıldı."
      fi
      echo "Ayarlar (.env), venv/ ve depodaki dosyalar yerinde duruyor."
      exit 0 ;;
    -h|--yardim) sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) olum "bilinmeyen seçenek: $1 (yardım: ./kur.sh --yardim)" ;;
  esac
done
if [ -n "$PORT_YENI" ] && ! [[ "$PORT_YENI" =~ ^[0-9]+$ && "$PORT_YENI" -ge 1 && "$PORT_YENI" -le 65535 ]]; then
  olum "port 1-65535 arası bir sayı olmalı: $PORT_YENI"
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
[ -n "$PORT_YENI" ] && env_yaz PORT "$PORT_YENI"

# ---------------------------------------------------------------- 3) depo
adim "Depo"
[ -n "$DEPO" ] && env_yaz MEDYA_DEPO "$(mkdir -p "$DEPO" && cd "$DEPO" && pwd -P)"
DEPO_YOLU="$(env_oku MEDYA_DEPO)"; DEPO_YOLU="${DEPO_YOLU:-$DIZIN/depo}"
mkdir -p "$DEPO_YOLU"
BOS_MB="$(venv/bin/python -c "import shutil,sys; print(shutil.disk_usage(sys.argv[1]).free // 1048576)" "$DEPO_YOLU")"
echo "Klasör: $DEPO_YOLU  (boş yer: $BOS_MB MB)"
if [ "$BOS_MB" -lt 4096 ]; then uyari "Boş yer az. Sunucu en az 1 GB boş yeri korur; dolunca yeni yükleme almaz."; fi
if termux_mu && [[ "$DEPO_YOLU" == /storage/* || "$DEPO_YOLU" == /sdcard/* ]]; then
  uyari "Paylaşılan depolamaya (sdcard) yazmak için önce bir kez: termux-setup-storage"
fi
if [ "$KULLANICI" != "$(id -un)" ]; then chown -R "$KULLANICI" .env venv "$DEPO_YOLU" 2>/dev/null || true; fi

# ---------------------------------------------------------------- 4) başlat
if [ "$HIZMET_KUR" = 1 ] && termux_mu; then
  adim "Termux: arka planda çalıştırma"
  durdur_termux
  # Çıktılar /dev/null'a: arka plandaki süreç kurulumun çıktısını açık tutmasın
  nohup "$DIZIN/calistir.sh" >/dev/null 2>&1 </dev/null &
  mkdir -p "$(dirname "$BOOT_BETIGI")"
  {
    echo "#!${PREFIX:-/data/data/com.termux/files/usr}/bin/sh"
    echo "# Meridyen medya sunucusu — telefon açılınca Termux:Boot çalıştırır (kur.sh yazdı)."
    echo "termux-wake-lock"
    echo "exec \"$DIZIN/calistir.sh\""
  } > "$BOOT_BETIGI"
  chmod 700 "$BOOT_BETIGI"
  sleep 1
  saglik_denetle "$DIZIN/medya.log" || true
  echo
  echo "Günlük:  tail -f $DIZIN/medya.log"
  echo "Durdur:  ./kur.sh --kaldir"
  echo "${S}Bildirim sunucusundaki gibi:${N} Termux'un pil kısıtlaması kapalı, Termux:Boot bir kez açılmış olmalı."
  HIZMET_KUR=0
fi
if [ "$HIZMET_KUR" = 1 ] && ! systemd_var; then
  uyari "systemd yok; elle başlatmak için:"
  echo "    cd $DIZIN && nohup ./calistir.sh >/dev/null 2>&1 &"
  HIZMET_KUR=0
fi
if [ "$HIZMET_KUR" = 1 ] && sor "Sunucu açılışta kendiliğinden başlayan bir hizmet olarak kurulsun mu?" e; then
  adim "systemd hizmeti ($HIZMET, kullanıcı: $KULLANICI)"
  G="$(mktemp)"
  hizmet_dosyasi > "$G"; yetkili install -m 644 "$G" "/etc/systemd/system/$HIZMET.service"; rm -f "$G"
  # Eski sürümden kalan tünel hizmeti
  yetkili systemctl disable --now meridyen-medya-tunel 2>/dev/null || true
  yetkili rm -f /etc/systemd/system/meridyen-medya-tunel.service
  yetkili systemctl daemon-reload
  yetkili systemctl enable "$HIZMET" >/dev/null 2>&1; yetkili systemctl restart "$HIZMET"
  saglik_denetle "journalctl -u $HIZMET -e" || true
  echo
  echo "Günlük: journalctl -u $HIZMET -f    Kaldır: ./kur.sh --kaldir"
fi

adim "Bitti — son adım uygulamada"
echo "1. Kalıcı linkini (HTTPS) bu cihazın $(port_bul) portuna yönlendir."
echo "2. Uygulamada: Ayarlar → Yönetim → Kovan → Medya sunucusu → linki yaz → Kaydet."
echo "   Panel sunucuya ulaşıp ulaşamadığını orada gösteriyor."
echo "Sunucuya ulaşılamazsa uygulama yeni medyayı eskisi gibi Firebase'e yazar."
