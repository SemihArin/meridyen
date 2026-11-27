#!/usr/bin/env python3
"""kur.sh sınaması: medya-sunucusu klasörünün geçici bir kopyasında, etkileşimsiz.

Ölçülenler: venv kuruluyor mu; .env yazılıyor ve ikinci çalıştırmada
korunuyor mu; http adres reddediliyor mu; anahtar 600 izinle kopyalanıyor mu,
bozuğu reddediliyor mu; komşu bildirim sunucusunun anahtarı bulunuyor mu;
Termux'ta sunucu + tünel arka planda başlıyor, Termux:Boot betiği yazılıyor,
tünelin adresi (sahte cloudflared ile) sunucuya ulaşıyor ve --kaldir hepsini
durduruyor mu. İnternet (pip) ve openssl gerekli.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

KAYNAK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = []


def ok(ad, k, ayrinti=''):
    T.append((ad, bool(k)))
    print(('  ✓ ' if k else '  ✗ ') + ad + ('' if k else '  — ' + str(ayrinti)[-600:]))


def izin(yol):
    return stat.S_IMODE(os.stat(yol).st_mode)


def surecler(desen):
    return [int(p) for p in subprocess.run(['pgrep', '-f', desen], capture_output=True, text=True).stdout.split()]


def bekle(kosul, sure=20):
    son = time.time() + sure
    while time.time() < son:
        if kosul():
            return True
        time.sleep(0.3)
    return False


def main():
    gecici = tempfile.mkdtemp(prefix='meridyen-medya-kur-')
    kok = os.path.join(gecici, 'kovan')
    dizin = os.path.join(kok, 'medya-sunucusu')
    shutil.copytree(KAYNAK, dizin, ignore=shutil.ignore_patterns('venv', '.env', 'depo', 'bin', '__pycache__',
                                                                 'servis-hesabi.json', '.genel-adres', '*.log'))
    ortam = {k: v for k, v in os.environ.items() if not k.startswith(('MERIDYEN_', 'MEDYA_'))}

    def kur(*arg, ek=None):
        o = dict(ortam, **(ek or {}))
        return subprocess.run(['bash', os.path.join(dizin, 'kur.sh')] + list(arg), cwd=dizin, env=o,
                              capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)

    def env():
        return open(os.path.join(dizin, '.env')).read()

    pem = subprocess.run(['openssl', 'genrsa', '2048'], capture_output=True, text=True, check=True).stdout
    anahtar = os.path.join(gecici, 'indirilen anahtar.json')
    json.dump({'type': 'service_account', 'project_id': 'meridyen-830fb', 'private_key': pem,
               'client_email': 's@meridyen-830fb.iam.gserviceaccount.com'}, open(anahtar, 'w'))
    try:
        print('— ilk kurulum (tünelsiz, anahtarsız)')
        y = kur('--tunel-yok', '--anahtar-yok', '--hizmet-yok')
        ok('başarıyla bitti', y.returncode == 0, y.stdout + y.stderr)
        ok('venv + requests', subprocess.run([os.path.join(dizin, 'venv/bin/python'), '-c', 'import requests']).returncode == 0)
        ok('.env yazıldı (600), tünel yok', 'MEDYA_TUNEL=yok' in env() and izin(os.path.join(dizin, '.env')) == 0o600, env())
        ok('depo klasörü açıldı', os.path.isdir(os.path.join(dizin, 'depo')))
        ok('anahtarsız olduğu AÇIKÇA söylendi', 'Anahtar yok' in y.stdout, y.stdout[-400:])

        print('— seçenekler')
        y = kur('--adres', 'http://ornek.com', '--hizmet-yok')
        ok('http adres reddedildi', y.returncode != 0 and 'https://' in y.stderr, y.stderr)
        bozuk = os.path.join(gecici, 'bozuk.json')
        open(bozuk, 'w').write('{"type":"authorized_user"}')
        y = kur('--anahtar', bozuk, '--hizmet-yok', '--tunel-yok')
        ok('servis hesabı olmayan anahtar reddedildi', y.returncode != 0 and 'geçersiz' in y.stderr, y.stderr)
        with open(os.path.join(dizin, '.env'), 'a') as f:
            f.write('MEDYA_EN_BUYUK_MB=512\n')
        y = kur('--anahtar', anahtar, '--adres', 'https://medya.ornek.com/', '--depo', os.path.join(gecici, 'disk'), '--hizmet-yok')
        e = env()
        ok('anahtar + kendi adres + depo yazıldı', y.returncode == 0 and 'MEDYA_GENEL_ADRES=https://medya.ornek.com\n' in e
           and 'MEDYA_TUNEL=yok' in e and 'MEDYA_DEPO=%s' % os.path.join(gecici, 'disk') in e
           and 'MERIDYEN_SERVIS_HESABI_DOSYASI=%s/servis-hesabi.json' % dizin in e, y.stdout[-300:] + y.stderr + e)
        ok('anahtar kopyası 600', izin(os.path.join(dizin, 'servis-hesabi.json')) == 0o600)
        ok('elle eklenen ayar korundu', 'MEDYA_EN_BUYUK_MB=512' in e)
        ok('satırlar tekrarlanmadı', e.count('MEDYA_TUNEL=') == 1 and e.count('MERIDYEN_SERVIS_HESABI_DOSYASI=') == 1, e)
        y = kur('--hizmet-dosyasi')
        ok('hizmet tanımları dolduruldu', 'ExecStart=%s/venv/bin/python %s/medya_sunucusu.py' % (dizin, dizin) in y.stdout
           and 'ExecStart=%s/tunel.sh' % dizin in y.stdout and '@' not in y.stdout.replace('@meridyen', ''), y.stdout)

        print('— komşu bildirim sunucusunun anahtarı')
        os.makedirs(os.path.join(kok, 'sunucu'))
        shutil.copy(anahtar, os.path.join(kok, 'sunucu', 'servis-hesabi.json'))
        os.remove(os.path.join(dizin, 'servis-hesabi.json'))
        y = kur('--hizmet-yok')
        ok('bildirim sunucusunun anahtarı bulundu ve kullanıldı',
           'MERIDYEN_SERVIS_HESABI_DOSYASI=%s/sunucu/servis-hesabi.json' % kok in env(), y.stdout[-500:] + env())

        print('— Termux: sunucu + tünel (sahte cloudflared)')
        ev = os.path.join(gecici, 'ev')
        yol = os.path.join(gecici, 'yol')
        os.makedirs(ev)
        os.makedirs(yol)
        cf = os.path.join(yol, 'cloudflared')
        open(cf, 'w').write('#!/bin/sh\n[ "$1" = --version ] && { echo "cloudflared version 2026.1.0 (sahte)"; exit 0; }\n'
                            'echo "INF |  https://sahte-tunel-abc.trycloudflare.com  |" >&2\nexec sleep 3600\n')
        os.chmod(cf, 0o755)
        with open(os.path.join(dizin, '.env'), 'a') as f:
            f.write('PORT=18791\nMEDYA_GENEL_ADRES=\n')
        tx = {'TERMUX_VERSION': '0.118.0', 'HOME': ev, 'PATH': yol + ':' + os.environ['PATH']}
        y = kur(ek=tx)
        boot = os.path.join(ev, '.termux/boot/meridyen-medya')
        sunucu_d = '%s/venv/bin/python %s/medya_sunucusu.py' % (dizin, dizin)
        ok('kurulum bitti (sorusuz: tünel varsayılan)', y.returncode == 0 and 'Termux: arka planda' in y.stdout, y.stdout[-800:] + y.stderr[-400:])
        ok('sunucu ve tünel çalışıyor', bekle(lambda: surecler(sunucu_d) and surecler(dizin + '/tunel.sh')))
        b = open(boot).read() if os.path.exists(boot) else ''
        ok('Termux:Boot betiği (700, ikisi de başlıyor)', os.path.exists(boot) and izin(boot) == 0o700
           and '"%s/calistir.sh" &' % dizin in b and '"%s/tunel.sh" &' % dizin in b and 'termux-wake-lock' in b, b)

        def saglik():
            try:
                return json.load(urllib.request.urlopen('http://127.0.0.1:18791/saglik', timeout=2))
            except Exception:
                return {}
        ok('tünel adresi sunucuya ulaştı', bekle(lambda: saglik().get('genelAdres') == 'https://sahte-tunel-abc.trycloudflare.com'), saglik())
        ok('kurulum dış adresi gösterdi', 'sahte-tunel-abc.trycloudflare.com' in y.stdout, y.stdout[-500:])
        y2 = kur(ek=tx)
        time.sleep(1.5)
        ok('ikinci kurulum: tek sunucu, tek tünel', y2.returncode == 0 and len(surecler(sunucu_d)) == 1
           and len(surecler(dizin + '/tunel.sh')) == 1, (surecler(sunucu_d), surecler(dizin + '/tunel.sh')))
        y = kur('--kaldir', ek=tx)
        ok('kaldır: hepsi durdu, boot betiği silindi', y.returncode == 0 and bekle(
            lambda: not surecler(sunucu_d) and not surecler(dizin + '/tunel.sh') and not surecler('sahte-tunel|sleep 3600 #x'))
           and not os.path.exists(boot), y.stdout + y.stderr)
        ok('tünel kapanınca eski adres silindi', bekle(lambda: not os.path.exists(os.path.join(dizin, '.genel-adres')), 5))
    finally:
        for d in (dizin + '/calistir.sh', dizin + '/tunel.sh', dizin + '/venv/bin/python'):
            for p in surecler(d):
                try:
                    os.kill(p, 9)
                except OSError:
                    pass
        shutil.rmtree(gecici, ignore_errors=True)

    gecen = sum(1 for _, k in T if k)
    print('\n%s (%d/%d)' % ('TUMU GECTI' if gecen == len(T) else 'BASARISIZ', gecen, len(T)))
    sys.exit(0 if gecen == len(T) else 1)


if __name__ == '__main__':
    main()
