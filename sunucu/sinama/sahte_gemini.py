"""Sahte Gemini generateContent sunucusu — yalnız sınama için.

Son kullanıcı mesajındaki sözcük yanıtı belirliyor:
  GECICI503   aynı metinle ilk 2 istek 503, sonra başarı
  KALICI403   hep 403 (anahtar geçersiz)
  KALICI400   hep 400 INVALID_ARGUMENT (isteğin kendisi; anahtar suçlanmaz)
  DUZMETIN    JSON olmayan düz metin döner
  YAVAS       yanıt 2,5 sn gecikir
  not: <x>    "notlar": [<x>]
  (diğer)     {"yanit": "Yanıt: <son satır>", "notlar": [], "kisi": {...}}
Anahtara göre: GECERSIZKEY → 400 API_KEY_INVALID; LIMITKEY → 429 (dakikalık, 30 sn);
GUNLUKKEY → 429 (günlük kota); BEARERKEY → yalnız Authorization: Bearer ile kabul (x-goog-api-key'e 401).
Benlik isteği (sistem metninde "kimlik metnini yeniden yazacaksın"): {"metin": ...}
Her isteği (anahtar, model, sistem, içerik) saklar.
"""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class SahteGemini:
    def __init__(self):
        self.kilit = threading.Lock()
        self.istekler = []
        self._sayac = {}
        self.yogun_modeller = set()     # bu modeller 503 "high demand" (Google'ın gerçek metniyle)
        self.yok_modeller = set()       # bu modeller 404
        sahte = self

        class Isleyici(BaseHTTPRequestHandler):
            def do_POST(self):
                govde = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                yetki = self.headers.get('Authorization') or ''
                bearer = yetki[7:] if yetki.startswith('Bearer ') else None
                kip = 'bearer' if bearer is not None else 'anahtar'
                kod, yanit = sahte._karar(self.path, bearer if bearer is not None else self.headers.get('x-goog-api-key'),
                                          govde, kip)
                veri = json.dumps(yanit, ensure_ascii=False).encode()
                self.send_response(kod)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(veri)))
                self.end_headers()
                self.wfile.write(veri)

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(('127.0.0.1', 0), Isleyici)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    @staticmethod
    def _metin(t):
        return 200, {'candidates': [{'content': {'role': 'model', 'parts': [{'text': t}]},
                                     'finishReason': 'STOP'}]}

    def _karar(self, yol, anahtar, govde, kip='anahtar'):
        sistem = govde['systemInstruction']['parts'][0]['text']
        icerik = govde['contents']
        son = icerik[-1]['parts'][0]['text'] if icerik else ''
        with self.kilit:
            self.istekler.append({'yol': yol, 'anahtar': anahtar, 'kip': kip, 'sistem': sistem, 'icerik': icerik,
                                  'ayar': govde.get('generationConfig')})
            n = self._sayac[son] = self._sayac.get(son, 0) + 1
        # Anahtara göre (havuz sınaması): Google'ın gerçek hata biçimleriyle
        a = anahtar or ''
        model = yol.split('/models/', 1)[-1].split(':', 1)[0]
        if model in self.yok_modeller:
            return 404, {'error': {'code': 404, 'status': 'NOT_FOUND',
                                   'message': 'models/%s is not found for API version v1beta' % model}}
        gc = govde.get('generationConfig') or {}
        # Belgedeki kurallar (aistudio.google.com/api-reference/generate-content):
        #  - thinkingLevel Gemini 3+ içindir; eski modelde ya da düşünmeyen modelde hata.
        if 'thinkingConfig' in gc and (model.startswith('gemini-2') or 'dusunmesiz' in model):
            return 400, {'error': {'code': 400, 'status': 'INVALID_ARGUMENT',
                                   'message': 'Thinking level is not supported for this model.'}}
        #  - düşünen model, çıktı sınırı çok küçükse yalnız düşünce üretip MAX_TOKENS ile biter.
        if re.match(r'^gemini-[3-9]', model) and int(gc.get('maxOutputTokens') or 9999) < 48:
            return 200, {'candidates': [{'content': {'role': 'model', 'parts': [{'text': '…', 'thought': True}]},
                                         'finishReason': 'MAX_TOKENS'}]}
        if model in self.yogun_modeller:
            return 503, {'error': {'code': 503, 'status': 'UNAVAILABLE',
                                   'message': 'This model is currently experiencing high demand. Spikes in demand are '
                                              'usually temporary. Please try again later.'}}
        if 'BEARERKEY' in a and kip != 'bearer':
            return 401, {'error': {'code': 401, 'status': 'UNAUTHENTICATED',
                                   'message': 'Request had invalid authentication credentials. Expected OAuth 2 access token.',
                                   'details': [{'@type': 'type.googleapis.com/google.rpc.ErrorInfo',
                                                'reason': 'ACCESS_TOKEN_TYPE_UNSUPPORTED'}]}}
        if 'GECERSIZKEY' in a:
            return 400, {'error': {'code': 400, 'status': 'INVALID_ARGUMENT',
                                   'message': 'API key not valid. Please pass a valid API key.',
                                   'details': [{'@type': 'type.googleapis.com/google.rpc.ErrorInfo',
                                                'reason': 'API_KEY_INVALID', 'domain': 'googleapis.com'}]}}
        if 'LIMITKEY' in a or 'GUNLUKKEY' in a:
            gun = 'GUNLUKKEY' in a
            return 429, {'error': {'code': 429, 'status': 'RESOURCE_EXHAUSTED',
                                   'message': 'You exceeded your current quota.',
                                   'details': [
                                       {'@type': 'type.googleapis.com/google.rpc.QuotaFailure', 'violations': [{
                                           'quotaMetric': 'generativelanguage.googleapis.com/generate_content_free_tier_requests',
                                           'quotaId': ('GenerateRequestsPerDayPerProjectPerModel-FreeTier' if gun
                                                       else 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier')}]},
                                       {'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '30s'}]}}
        if 'YAVAS' in son:
            time.sleep(2.5)
        if 'kimlik metnini yeniden yazacaksın' in sistem:
            return self._metin(json.dumps({'metin': 'Ben Meridyen; sınamada kendimi yeniden yazdım, '
                                                    'insanları dinlemeyi seviyorum.'}, ensure_ascii=False))
        if 'GECICI503' in son and n <= 2:
            return 503, {'error': {'code': 503, 'status': 'UNAVAILABLE', 'message': 'overloaded'}}
        if 'KALICI403' in son:
            return 403, {'error': {'code': 403, 'status': 'PERMISSION_DENIED', 'message': 'API key not valid'}}
        if 'KALICI400' in son:      # isteğin kendisiyle ilgili kalıcı hata: anahtar SUÇLANMAMALI
            return 400, {'error': {'code': 400, 'status': 'INVALID_ARGUMENT',
                                   'message': 'Request contains an invalid argument.'}}
        if 'DUZMETIN' in son:
            return self._metin('Düz bir yanıt, JSON değil.')
        notlar = []
        m = re.search(r'not:\s*(.+)', son)
        if m:
            notlar = [m.group(1).strip()]
        satir = son.strip().splitlines()[-1] if son.strip() else ''
        return self._metin('```json\n' + json.dumps({
            'yanit': 'Yanıt: ' + satir, 'notlar': notlar,
            'kisi': {'ozet': 'Sınama kullanıcısı', 'uslup': 'samimi'}}, ensure_ascii=False) + '\n```')

    def kopya(self):
        with self.kilit:
            return list(self.istekler)

    def sifirla(self):
        with self.kilit:
            self.istekler.clear()
            self._sayac.clear()

    def kapat(self):
        self.http.shutdown()
