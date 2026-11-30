#!/usr/bin/env python3
"""Bildirim sunucusu — saf mantık sınamaları (ağ yok, Firebase yok)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import bildirim as B  # noqa: E402
import sunucu as SUNUCU  # noqa: E402

SIMDI = 1_800_000_000_000
KAYIT = {'hedef': 'AYSE', 'gonderen': 'SEMIH', 'gonderenAd': 'Semih', 'tur': 'mesaj',
         'baslik': 'Semih', 'metin': 'gizli metin', 'ts': SIMDI, 'mid': '-Nabc123', 'sid': 'S1'}
ACIK = {'belirtec': 'T' * 30, 'icerikGoster': True, 'ts': 5}
KAPALI = {'belirtec': 'K' * 30, 'icerikGoster': False, 'ts': 5}


class Mesaj(unittest.TestCase):
    def test_yalniz_data(self):
        m = B.mesaj_kur(KAYIT, ACIK, 'q1')
        self.assertNotIn('notification', m)
        self.assertEqual(m['android']['priority'], 'HIGH')
        self.assertEqual(m['android']['ttl'], '86400s')
        self.assertEqual(m['webpush']['headers']['Urgency'], 'high')
        self.assertTrue(all(isinstance(v, str) for v in m['data'].values()))

    def test_iki_platformun_anahtarlari(self):
        d = B.mesaj_kur(KAYIT, ACIK, 'q1')['data']
        self.assertEqual((d['baslik'], d['metin']), ('Semih', 'gizli metin'))
        self.assertEqual((d['title'], d['body']), ('Semih', 'gizli metin'))
        self.assertEqual(d['etiket'], 'meridyen-SEMIH')
        self.assertEqual(d['tag'], d['etiket'])

    def test_mid_tasiniyor(self):
        self.assertEqual(B.mesaj_kur(KAYIT, ACIK, 'q1')['data']['mid'], '-Nabc123')

    def test_mid_yoksa_kuyruk_anahtari(self):
        k = dict(KAYIT); del k['mid']
        self.assertEqual(B.mesaj_kur(k, ACIK, 'q9')['data']['mid'], 'k-q9')

    def test_bozuk_mid_kullanilmiyor(self):
        k = dict(KAYIT, mid='a/b' * 40)
        self.assertEqual(B.mesaj_kur(k, ACIK, 'q9')['data']['mid'], 'k-q9')

    def test_icerik_kapali_metin_hic_gitmiyor(self):
        m = B.mesaj_kur(KAYIT, KAPALI, 'q1')
        self.assertNotIn('gizli metin', str(m))
        self.assertEqual(m['data']['title'], 'Meridyen')

    def test_cagri(self):
        c = dict(KAYIT, tur='arama', metin='Görüntülü arıyor')
        m = B.mesaj_kur(c, KAPALI, 'q1')
        self.assertEqual(m['data']['tur'], 'arama')
        self.assertEqual(m['data']['aramaTuru'], 'goruntu')
        self.assertEqual(m['android']['ttl'], '45s')
        self.assertEqual(m['data']['baslik'], 'Semih', 'çağrıda arayanın adı gizlenmiyor')
        self.assertEqual(m['data']['metin'], 'Arıyor')
        # Web'de çağrı, aynı kişinin okunmamış MESAJ bildiriminin üstüne yazmasın.
        self.assertEqual(m['data']['tag'], 'meridyen-cagri-SEMIH')


class Cihazlar(unittest.TestCase):
    def test_bozuk_cihazlar_atlaniyor(self):
        isler, _ = B.mesajlari_kur(KAYIT, {'a': ACIK, 'b': {'belirtec': 'kisa'}, 'c': {}, 'd': None}, 'q')
        self.assertEqual([a for a, _ in isler], ['a'])

    def test_ayni_belirtec_iki_kayitta_tek_gonderim(self):
        isler, _ = B.mesajlari_kur(KAYIT, {'a': ACIK, 'b': dict(ACIK)}, 'q')
        self.assertEqual(len(isler), 1)

    def test_yeniden_denemede_yalniz_kalanlar(self):
        isler, _ = B.mesajlari_kur(KAYIT, {'a': ACIK, 'b': KAPALI}, 'q', yalniz={'b'})
        self.assertEqual([a for a, _ in isler], ['b'])

    def test_hesap_degisen_telefon(self):
        """Aynı belirteç YENİ hesapta daha yeni kayıtlı: eski hesaba gitmemeli."""
        tum = {'ESKI': {'x': {'belirtec': 'Z' * 30, 'ts': 100}},
               'YENI': {'y': {'belirtec': 'Z' * 30, 'ts': 200}}}
        harita = B.sahiplik_haritasi(tum)
        isler, devredilen = B.mesajlari_kur(dict(KAYIT, hedef='ESKI'), tum['ESKI'], 'q', harita)
        self.assertEqual((isler, devredilen), ([], ['x']))
        isler, devredilen = B.mesajlari_kur(dict(KAYIT, hedef='YENI'), tum['YENI'], 'q', harita)
        self.assertEqual((len(isler), devredilen), (1, []))

    def test_esit_zamanda_silinmiyor(self):
        tum = {'A': {'x': {'belirtec': 'Z' * 30, 'ts': 100}}, 'B': {'y': {'belirtec': 'Z' * 30, 'ts': 100}}}
        _, devredilen = B.mesajlari_kur(dict(KAYIT, hedef='A'), tum['A'], 'q', B.sahiplik_haritasi(tum))
        self.assertEqual(devredilen, [])


class Kayit(unittest.TestCase):
    def test_gecersiz(self):
        for k in (None, {}, {'hedef': 'x'}, {'hedef': 'x', 'gonderen': ''}, [1]):
            self.assertFalse(B.kayit_gecerli_mi(k))

    def test_kendine_bildirim_yok(self):
        self.assertFalse(B.kayit_gecerli_mi({'hedef': 'A', 'gonderen': 'A'}))

    def test_bayat(self):
        self.assertIsNone(B.bayat_mi(dict(KAYIT, ts=SIMDI - 29 * 60_000), SIMDI))
        self.assertIsNotNone(B.bayat_mi(dict(KAYIT, ts=SIMDI - 31 * 60_000), SIMDI))
        cagri = dict(KAYIT, tur='arama')
        self.assertIsNone(B.bayat_mi(dict(cagri, ts=SIMDI - 30_000), SIMDI))
        self.assertIsNotNone(B.bayat_mi(dict(cagri, ts=SIMDI - 90_000), SIMDI), 'bitmiş çağrının zili çalmasın')
        self.assertIsNone(B.bayat_mi(dict(KAYIT, ts=None), SIMDI))


class Hatalar(unittest.TestCase):
    def tur(self, http, govde, basari=False):
        return B.hata_turu(*B.fcm_hatasi_coz(http, govde), basari)

    @staticmethod
    def hata(status, kod=None, mesaj=''):
        d = [{'@type': 'type.googleapis.com/google.firebase.fcm.v1.FcmError', 'errorCode': kod}] if kod else []
        return {'error': {'status': status, 'message': mesaj, 'details': d}}

    def test_olu(self):
        self.assertEqual(self.tur(404, self.hata('NOT_FOUND', 'UNREGISTERED')), 'olu')
        self.assertEqual(self.tur(400, self.hata('INVALID_ARGUMENT', 'INVALID_ARGUMENT',
                                                 'The registration token is not a valid FCM registration token')), 'olu')

    def test_yuk_hatasi_olu_degil(self):
        self.assertEqual(self.tur(400, self.hata('INVALID_ARGUMENT', 'INVALID_ARGUMENT',
                                                 'Invalid value at message.data')), 'diger')

    def test_gecici(self):
        self.assertEqual(self.tur(503, self.hata('UNAVAILABLE', 'UNAVAILABLE')), 'gecici')
        self.assertEqual(self.tur(500, None), 'gecici')
        self.assertEqual(self.tur(429, self.hata('RESOURCE_EXHAUSTED', 'QUOTA_EXCEEDED')), 'gecici')
        self.assertEqual(B.hata_turu('AG', '', 'Connection reset', False), 'gecici')

    def test_kurulum_belirteci_silmiyor(self):
        self.assertEqual(self.tur(401, self.hata('UNAUTHENTICATED', 'THIRD_PARTY_AUTH_ERROR')), 'kurulum')
        self.assertEqual(self.tur(401, self.hata('UNAUTHENTICATED')), 'kurulum')
        self.assertEqual(self.tur(403, self.hata('PERMISSION_DENIED', 'SENDER_ID_MISMATCH')), 'kurulum')

    def test_sender_id_mismatch_basaridan_sonra_olu(self):
        self.assertEqual(self.tur(403, self.hata('PERMISSION_DENIED', 'SENDER_ID_MISMATCH'), basari=True), 'olu')

    def test_geri_cekilme(self):
        self.assertEqual([B.geri_cekilme_sn(n) for n in (1, 2, 3, 4, 5, 9)], [2, 4, 8, 16, 30, 30])


class Sinir(unittest.TestCase):
    def test_patlama_sonra_saniyede_bir(self):
        h = B.HizSiniri(kapasite=3, saniyede=1)
        self.assertEqual([h.izin_ver('a', 0) for _ in range(4)], [True, True, True, False])
        self.assertTrue(h.izin_ver('b', 0), 'başka gönderen etkilenmiyor')
        self.assertTrue(h.izin_ver('a', 1.0))
        self.assertFalse(h.izin_ver('a', 1.0))


class Sahiplenme(unittest.TestCase):
    def test(self):
        self.assertTrue(B.sahiplenilebilir_mi({'hedef': 'x'}, 'BEN', SIMDI))
        self.assertTrue(B.sahiplenilebilir_mi({'isleyen': {'kimlik': 'BEN', 'bitis': SIMDI + 9}}, 'BEN', SIMDI))
        self.assertFalse(B.sahiplenilebilir_mi({'isleyen': {'kimlik': 'O', 'bitis': SIMDI + 9}}, 'BEN', SIMDI))
        self.assertTrue(B.sahiplenilebilir_mi({'isleyen': {'kimlik': 'O', 'bitis': SIMDI - 1}}, 'BEN', SIMDI),
                        'kirası dolmuş kayıt devralınır')
        self.assertFalse(B.sahiplenilebilir_mi(None, 'BEN', SIMDI))


class EnvDosyasi(unittest.TestCase):
    def test_coz(self):
        import ortam
        d = ortam.coz('# yorum\n\nA=1\nexport B = iki kelime \nC="tırnaklı # değil yorum"\n'
                      "D='tek'\nJSON={\"type\": \"service_account\", \"k\": \"a=b\"}\nbozuk satır\nE=\n")
        self.assertEqual(d['A'], '1')
        self.assertEqual(d['B'], 'iki kelime')
        self.assertEqual(d['C'], 'tırnaklı # değil yorum')
        self.assertEqual(d['D'], 'tek')
        self.assertEqual(d['JSON'], '{"type": "service_account", "k": "a=b"}', 'JSON bozulmadan gelmeli')
        self.assertEqual(d['E'], '')
        self.assertNotIn('bozuk', ''.join(d))

    def test_ortamdakinin_ustune_yazmaz(self):
        import ortam
        import tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.env', delete=False) as f:
            f.write('PORT=1\nYENI=2\n')
        o = {'PORT': '8080'}
        self.assertEqual(ortam.yukle(f.name, o), f.name)
        os.unlink(f.name)
        self.assertEqual(o, {'PORT': '8080', 'YENI': '2'})
        self.assertIsNone(ortam.yukle('/yok/boyle/bir/dosya', {}), 'dosya yoksa hata değil')



class SunucuSaati(unittest.TestCase):
    """Makinenin saati sıçrayınca (RTC'siz Pi açılışta saati düzeltirken)
    sunucu saati sıçramamalı: eskiden duvar saatine fark ekleniyordu, bir
    sonraki nabza kadar mesajlar "bayat" sayılıp gönderilmeden siliniyordu."""

    def test_duvar_saati_sicramasi_sunucu_saatini_kaydirmiyor(self):
        import time
        import sunucu as S
        o = S.Sunucu.__new__(S.Sunucu)
        o.fark_ms = 0.0
        o.capa = (SIMDI, time.monotonic() * 1000)
        gercek = time.time
        try:
            time.time = lambda: gercek() + 7200      # saat 2 saat ileri atladı
            self.assertLess(abs(S.Sunucu.sunucu_simdi(o) - SIMDI), 1000)
            time.time = lambda: gercek() - 7200      # 2 saat geri
            self.assertLess(abs(S.Sunucu.sunucu_simdi(o) - SIMDI), 1000)
        finally:
            time.time = gercek

    def test_capa_yokken_fark_kullaniliyor(self):
        import time
        import sunucu as S
        o = S.Sunucu.__new__(S.Sunucu)
        o.fark_ms = 5000.0
        o.capa = None
        self.assertLess(abs(S.Sunucu.sunucu_simdi(o) - (time.time() * 1000 + 5000)), 1000)


class VarsayilanAnahtar(unittest.TestCase):
    """Ayar yoksa yanındaki servis-hesabi.json; emülatörde asla."""

    def setUp(self):
        import tempfile
        self.dizin = tempfile.mkdtemp()
        self.dosya = os.path.join(self.dizin, 'servis-hesabi.json')
        with open(self.dosya, 'w') as f:
            f.write('{"type": "service_account", "project_id": "p-dosya"}')
        self.eski = SUNUCU.VARSAYILAN_ANAHTAR_DOSYASI
        SUNUCU.VARSAYILAN_ANAHTAR_DOSYASI = self.dosya

    def tearDown(self):
        SUNUCU.VARSAYILAN_ANAHTAR_DOSYASI = self.eski

    def test_ayar_yoksa_yanindaki_dosya(self):
        self.assertEqual(SUNUCU.Ayar({}).servis_hesabi['project_id'], 'p-dosya')
        self.assertEqual(SUNUCU.Ayar({}).proje, 'p-dosya')

    def test_emulatorde_alinmiyor(self):
        self.assertIsNone(SUNUCU.Ayar({'FIREBASE_DATABASE_EMULATOR_HOST': '127.0.0.1:9000'}).servis_hesabi)

    def test_ayar_varsa_ayar_kazanir(self):
        self.assertEqual(SUNUCU.Ayar({'MERIDYEN_SERVIS_HESABI': '{"project_id": "p-ortam"}'}).servis_hesabi,
                         {'project_id': 'p-ortam'})

    def test_dosya_yoksa_yok(self):
        os.remove(self.dosya)
        self.assertIsNone(SUNUCU.Ayar({}).servis_hesabi)


class AyarDosyasi(unittest.TestCase):
    """.env yoksa ayarlar.env (zip'te gizli dosyayı atlayan platformlar için)."""

    def _dizin(self, dosyalar):
        import shutil, tempfile
        d = tempfile.mkdtemp()
        shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ortam.py'), d)
        for ad, icerik in dosyalar.items():
            with open(os.path.join(d, ad), 'w') as f:
                f.write(icerik)
        return d

    def _yukle(self, d, ortam_=None):
        import importlib.util
        sp = importlib.util.spec_from_file_location('ortam_kopya', os.path.join(d, 'ortam.py'))
        m = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(m)
        o = dict(ortam_ or {})
        return m.yukle(ortam=o), o

    def test_env_yoksa_ayarlar_env(self):
        yol, o = self._yukle(self._dizin({'ayarlar.env': 'A=1\n'}))
        self.assertTrue(yol.endswith('ayarlar.env'))
        self.assertEqual(o.get('A'), '1')

    def test_ikisi_de_varsa_env_kazanir(self):
        yol, o = self._yukle(self._dizin({'.env': 'A=env\n', 'ayarlar.env': 'A=ayar\n'}))
        self.assertEqual(o.get('A'), 'env')

    def test_acik_yol_verilmisse_yedege_dusulmez(self):
        d = self._dizin({'ayarlar.env': 'A=1\n'})
        yol, o = self._yukle(d, {'MERIDYEN_ENV_DOSYASI': os.path.join(d, 'olmayan.env')})
        self.assertIsNone(yol)
        self.assertNotIn('A', o)

if __name__ == '__main__':
    unittest.main(verbosity=1)
