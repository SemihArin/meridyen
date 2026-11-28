#!/usr/bin/env python3
"""kur.sh sınaması: medya-sunucusu klasörünün geçici bir kopyasında, etkileşimsiz.

Ölçülenler: venv kuruluyor mu; .env yazılıyor ve ikinci çalıştırmada
korunuyor mu; anahtar ya da tünel İSTENMİYOR mu; geçersiz port reddediliyor
mu; Termux'ta sunucu arka planda başlıyor, Termux:Boot betiği yazılıyor,
kill -9'dan sonra yeniden kalkıyor, ikinci kurulumda çift sunucu olmuyor ve
--kaldir hepsini durduruyor mu. İnternet (pip) gerekli.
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
    dizin = os.path.join(gecici, 'kovan', 'medya-sunucusu')
    shutil.copytree(KAYNAK, dizin, ignore=shutil.ignore_patterns('venv', '.env', 'depo', '__pycache__', '*.log'))
    ortam = {k: v for k, v in os.environ.items() if not k.startswith(('MERIDYEN_', 'MEDYA_'))}

    def kur(*arg, ek=None):
        return subprocess.run(['bash', os.path.join(dizin, 'kur.sh')] + list(arg), cwd=dizin, env=dict(ortam, **(ek or {})),
                              capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)

    def env():
        return open(os.path.join(dizin, '.env')).read()

    sunucu_d = '%s/venv/bin/python %s/medya_sunucusu.py' % (dizin, dizin)
    try:
        print('— ilk kurulum')
        y = kur('--hizmet-yok')
        ok('başarıyla bitti', y.returncode == 0, y.stdout + y.stderr)
        ok('venv + requests', subprocess.run([os.path.join(dizin, 'venv/bin/python'), '-c', 'import requests']).returncode == 0)
        ok('.env yazıldı (600)', os.path.exists(os.path.join(dizin, '.env')) and izin(os.path.join(dizin, '.env')) == 0o600)
        ok('depo klasörü açıldı', os.path.isdir(os.path.join(dizin, 'depo')))
        cikti = y.stdout + y.stderr
        ok('anahtar ya da tünel SORULMADI / kurulmadı', 'anahtar' not in cikti.lower() and 'cloudflared' not in cikti
           and not os.path.exists(os.path.join(dizin, 'bin')), cikti[-500:])
        ok('son adım: linki yönetim paneline yaz', 'Yönetim' in y.stdout and 'Kovan' in y.stdout, y.stdout[-400:])

        print('— seçenekler')
        y = kur('--port', '99999', '--hizmet-yok')
        ok('geçersiz port reddedildi', y.returncode != 0 and 'port' in y.stderr, y.stderr)
        with open(os.path.join(dizin, '.env'), 'a') as f:
            f.write('MEDYA_EN_BUYUK_MB=512\n')
        y = kur('--port', '18792', '--depo', os.path.join(gecici, 'disk'), '--hizmet-yok')
        e = env()
        ok('port ve depo yazıldı', y.returncode == 0 and 'PORT=18792\n' in e and 'MEDYA_DEPO=%s' % os.path.join(gecici, 'disk') in e, e)
        ok('elle eklenen ayar korundu', 'MEDYA_EN_BUYUK_MB=512' in e)
        y = kur('--port', '18792', '--hizmet-yok')
        satir = lambda ad: sum(1 for x in env().splitlines() if x.startswith(ad + '='))
        ok('satırlar tekrarlanmadı', satir('PORT') == 1 and satir('MEDYA_DEPO') == 1, env())
        y = kur('--hizmet-dosyasi')
        ok('hizmet tanımı dolduruldu', 'ExecStart=%s/venv/bin/python %s/medya_sunucusu.py' % (dizin, dizin) in y.stdout
           and '@' not in y.stdout, y.stdout)

        print('— Termux')
        ev = os.path.join(gecici, 'ev')
        os.makedirs(ev)
        tx = {'TERMUX_VERSION': '0.118.0', 'HOME': ev}
        y = kur(ek=tx)
        boot = os.path.join(ev, '.termux/boot/meridyen-medya')
        ok('kurulum bitti, sunucu çalışıyor', y.returncode == 0 and 'Termux: arka planda' in y.stdout
           and bekle(lambda: surecler(sunucu_d)), y.stdout[-800:] + y.stderr[-400:])
        ok('kurulum sağlıklı yanıt gördü', '— çalışıyor.' in y.stdout and 'yerel adres: http://127.0.0.1:18792' in y.stdout, y.stdout[-500:])
        b = open(boot).read() if os.path.exists(boot) else ''
        ok('Termux:Boot betiği (700, uyanık tutma)', os.path.exists(boot) and izin(boot) == 0o700
           and 'exec "%s/calistir.sh"' % dizin in b and 'termux-wake-lock' in b, b)
        s = json.load(urllib.request.urlopen('http://127.0.0.1:18792/saglik', timeout=3))
        ok('sağlık ucu yanıt veriyor', s.get('durum') == 'çalışıyor' and s.get('enBuyukMb') == 512, s)
        eski = surecler(sunucu_d)[0]
        os.kill(eski, 9)
        ok('kill -9 sonrası çalıştırıcı yeniden başlattı', bekle(lambda: surecler(sunucu_d) and surecler(sunucu_d)[0] != eski, 15))
        y2 = kur(ek=tx)
        time.sleep(1.5)
        ok('ikinci kurulum: tek çalıştırıcı, tek sunucu', y2.returncode == 0 and len(surecler(sunucu_d)) == 1
           and len(surecler(dizin + '/calistir.sh')) == 1, (surecler(sunucu_d), surecler(dizin + '/calistir.sh')))
        y = kur('--kaldir', ek=tx)
        ok('kaldır: durdu, boot betiği silindi', y.returncode == 0 and bekle(
            lambda: not surecler(sunucu_d) and not surecler(dizin + '/calistir.sh')) and not os.path.exists(boot), y.stdout + y.stderr)
    finally:
        for d in (dizin + '/calistir.sh', sunucu_d):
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
