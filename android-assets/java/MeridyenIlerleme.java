package __PAKET__;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.view.Window;
import android.webkit.WebView;

import androidx.activity.OnBackPressedCallback;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * Meridyen — gönderim ilerlemesi için bildirim.
 *
 * NEDEN AYRI BİR EKLENTİ:
 * Bu iş önce @capacitor/local-notifications ile yapılmıştı ama o eklenti bu
 * amaca uygun değil, üstelik iki eksiği kendi kaynağında yazılı:
 *
 *   1) LocalNotificationManager.schedule() her çağrıda önce
 *      dismissVisibleNotification(id) çağırıyor — yani bildirimi SİLİP
 *      yeniden yayınlıyor. Sonuç: ilerleme yerinde güncellenmiyor, her
 *      yüzdede yeni bir bildirim gelmiş gibi görünüyor.
 *   2) Kaynağında "// TODO Progressbar support" yazıyor: ilerleme çubuğu
 *      desteği yok. Elde kalan tek seçenek yüzdeyi metne yazmaktı.
 *
 * Burada ikisi de doğru yapılıyor: notify() AYNI id ile, silmeden çağrılıyor
 * (Android bunu yerinde günceller) ve setProgress ile GERÇEK bir ilerleme
 * çubuğu çiziliyor.
 */
@CapacitorPlugin(name = "MeridyenIlerleme")
public class MeridyenIlerleme extends Plugin {

    private static final String KANAL = "meridyen_yukleme";
    /** Tek bir gönderim bildirimi var; sabit id yerinde güncellemenin şartı.
     *  Değer bilerek 1.9 milyarın ÜSTÜNDE: mesaj bildirimlerinin id'leri
     *  meridyen-native.js içinde `% 1900000000` ile o sınırın altına
     *  sıkıştırılıyor, böylece iki bildirim birbirinin üstüne yazamıyor. */
    private static final int BILDIRIM_ID = 2000000001;

    /** MainActivity'nin Activity geri çağrıları (onUserLeaveHint,
     *  onPictureInPictureModeChanged) Capacitor'un Plugin sınıfında YOK;
     *  oradan buraya ulaşabilmek için tek örneği tutuyoruz. */
    private static MeridyenIlerleme ornek = null;

    /** Bildirime dokunularak açıldıysa, hangi sohbetin açılacağı.
     *  JS dinleyicisi köprü yüklenmeden ÖNCE gelebildiği için (soğuk açılış)
     *  değeri saklıyoruz; web tarafı hazır olunca `bekleyenAcilis` ile alıyor. */
    private String bekleyenGonderen = null;
    /** Soğuk açılışta kaçırılan çağrı eylemi (köprü henüz yüklenmemiş olabilir). */
    private JSObject bekleyenCagri = null;

    @Override
    public void load() {
        ornek = this;
        /* Kanallar uygulama daha ilk kez açılırken kurulmalı: bildirim
           geldiğinde kanal yoksa Android bildirimi hiç göstermez. */
        try { MeridyenBildirimler.mesajKanaliniKur(getContext()); } catch (Exception e) {}
        try { MeridyenCagri.kanaliKur(getContext()); } catch (Exception e) {}
        try { kanaliKur(); } catch (Exception e) {}
        islemciOnceligiSabitle();
        /* İşleyici süreci ölürse sayfayı dirilten dinleyici. Kaydedilmezse
           Capacitor'un öntanımlı karşılığı `false` dönüyor ve Android
           uygulama sürecini öldürüyor (bkz. MeridyenDirilis). */
        try {
            if (getBridge() != null) {
                getBridge().addWebViewListener(new MeridyenDirilis(getActivity()));
            }
        } catch (Exception e) {}
        if (getActivity() != null) niyetiIsle(getActivity().getIntent());
        geriTusunuKur();
    }

    /* ================= GERİ TUŞU =================
     * Capacitor 7 geri tuşunu hiç ele almıyor (o iş ayrı bir eklentiye
     * taşındı); Android'in öntanımlısı etkinliği kapatmak. Sonuç: uygulamanın
     * neresinde olursan ol, geri tuşu doğrudan çıkıyordu.
     *
     * Artık her basışta sayfaya soruyoruz (window.MeridyenGeri): sayfa en
     * üstteki katmanı kapatabildiyse true döner ve orada kalırız. false
     * dönerse (sohbet listesindeyiz) uygulama ARKA PLANA gider — kapatmıyoruz:
     * ön plan servisi zaten süreci tutuyor, geri dönüş anında olur.
     *
     * Sayfa yanıt vermezse (işleyici süreci ölmüş ya da donmuş) 800 ms sonra
     * yine arka plana gidiyoruz: kullanıcı geri tuşunda asla takılı kalmamalı. */
    private int geriSirasi = 0;

    private void geriTusunuKur() {
        final android.app.Activity a = getActivity();
        if (!(a instanceof AppCompatActivity)) return;
        a.runOnUiThread(() -> ((AppCompatActivity) a).getOnBackPressedDispatcher().addCallback(
            (AppCompatActivity) a, new OnBackPressedCallback(true) {
                @Override
                public void handleOnBackPressed() { geriBasildi(a); }
            }));
    }

    private void geriBasildi(final android.app.Activity a) {
        final int sira = ++geriSirasi;
        final boolean[] yanitlandi = { false };
        final Handler h = new Handler(Looper.getMainLooper());
        h.postDelayed(() -> {
            if (!yanitlandi[0] && sira == geriSirasi) arkaPlanaGit(a);
        }, 800);
        try {
            WebView wv = getBridge() == null ? null : getBridge().getWebView();
            if (wv == null) { yanitlandi[0] = true; arkaPlanaGit(a); return; }
            wv.evaluateJavascript(
                "(function(){try{return !!(window.MeridyenGeri&&window.MeridyenGeri());}catch(e){return false;}})()",
                sonuc -> {
                    yanitlandi[0] = true;
                    if (!"true".equals(sonuc)) arkaPlanaGit(a);
                });
        } catch (Exception e) {
            yanitlandi[0] = true;
            arkaPlanaGit(a);
        }
    }

    private static void arkaPlanaGit(android.app.Activity a) {
        try { if (!a.moveTaskToBack(true)) a.finish(); } catch (Exception e) {}
    }

    /* ================= ARKA PLANDA ÇALIŞMAYA DEVAM =================
     * ASIL SORUN BURADAYDI. WebView'ın sayfayı çalıştıran İŞLEYİCİ SÜRECİ
     * (renderer) uygulamanın kendi süreci DEĞİL, ayrı bir sandbox süreci.
     * Ön plan servisi ve uyanık tutma kilidi yalnız UYGULAMA sürecini
     * koruyor; işleyici süreç korumasız kalıyordu.
     *
     * WebView'ın varsayılan ilkesi: "görünür değilken önceliği BIRAK"
     * (setRendererPriorityPolicy(..., waivedWhenNotVisible = true)).
     * Uygulama arka plana düşünce işleyici süreç arka plan önceliğine
     * iniyor ve Android (özellikle 14'ün donducurusu) onu donduruyor:
     * sayfadaki BÜTÜN JavaScript duruyor. Tanı günlüğünde bunun kanıtı
     * vardı — 9 dakikalık arka planda 30 saniyede bir çalışması gereken
     * kalp atışından TEK SATIR bile yoktu, dönüşte her şey kaldığı yerden
     * devam ediyordu.
     *
     * Çözüm tek satır: önceliği "önemli" olarak SABİTLE, görünür olmasa da
     * bırakma. Böylece sayfa arka planda da çalışmaya devam ediyor;
     * zamanlayıcılar, dinleyiciler, yükleme ve bildirim çizimi durmuyor.
     */
    private static boolean oncelikSabit = false;

    private void islemciOnceligiSabitle() { islemciOnceligiUygula(true); }

    /** koru=true: görünür olmasa da önceliği bırakma (arka planda çalışmaya
     *  devam). koru=false: WebView'ın varsayılanına dön — kullanıcı "arka
     *  planda bağlı kal" ayarını kapattıysa uygulama gerçekten sussun. */
    private void islemciOnceligiUygula(final boolean koru) {
        try {
            final WebView wv = (getBridge() != null) ? getBridge().getWebView() : null;
            if (wv == null) return;
            wv.post(new Runnable() {
                @Override
                public void run() {
                    try {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                            wv.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, !koru);
                            oncelikSabit = koru;
                        }
                        /* Zamanlayıcılar global olarak durdurulmuş olabilir
                           (başka bir bileşen pauseTimers çağırmışsa). Emniyet. */
                        if (koru) wv.resumeTimers();
                    } catch (Exception e) {
                        oncelikSabit = false;
                    }
                }
            });
        } catch (Exception e) {}
    }

    @PluginMethod
    public void arkaPlanKipi(PluginCall call) {
        boolean acik = Boolean.TRUE.equals(call.getBoolean("acik", Boolean.TRUE));
        islemciOnceligiUygula(acik);
        /* Asıl iş bu: WebView arka planda Chromium'a "hâlâ görünürüm" diyecek
           mi? Demezse motor sayfayı donduruyor (bkz. MeridyenWebView). */
        MeridyenWebView.arkaPlandaCalis = acik;
        JSObject s = new JSObject();
        s.put("sabit", oncelikSabit);
        s.put("gorunurlukSabit", MeridyenWebView.arkaPlandaCalis);
        call.resolve(s);
    }

    /* ---- GERÇEK ÖN/ARKA PLAN BİLGİSİ ----
     * WebView görünürlüğü sabitlendiği için sayfa artık document.hidden'a
     * güvenemez. Gerçeği Activity yaşam döngüsünden alıp sayfaya bildiriyoruz;
     * köprü document.hidden'ı buna göre yeniden tanımlıyor. */
    private static boolean ondeMi = true;

    @Override
    protected void handleOnResume() {
        onPlanBildir(true);
        /* Arka planda işleyici süreci ölmüş ve döngüye girmemek için diriltme
           ertelenmişse, kullanıcı beyaz ekran görmeden şimdi yapılıyor. */
        try { MeridyenDirilis.onGelindi(getActivity()); } catch (Exception e) {}
    }

    @Override
    protected void handleOnPause() { onPlanBildir(false); }

    private void onPlanBildir(boolean onde) {
        ondeMi = onde;
        try {
            if (getBridge() != null) {
                getBridge().triggerWindowJSEvent("meridyenOnPlan",
                    "{\"onde\":" + (onde ? "true" : "false") + "}");
            }
        } catch (Exception e) {}
    }

    /** Sayfa (yeniden) yüklendiğinde çağrılıyor: köprü her yüklenişte
     *  "öndeyim" varsayımıyla başlıyor, gerçeği yerli taraf biliyor. Arka
     *  planda diriltme olduğunda bu düzeltme olmadan sayfa kendini önde
     *  sanıyor ve gelen mesajın bildirimini yutabiliyor. */
    public static void onPlanTazele() {
        if (ornek == null) return;
        try { ornek.onPlanBildir(ondeMi); } catch (Exception e) {}
    }

    /** Uygulama zaten açıkken bildirime dokunulursa buraya düşer. */
    @Override
    protected void handleOnNewIntent(Intent niyet) {
        super.handleOnNewIntent(niyet);
        niyetiIsle(niyet);
    }

    private void niyetiIsle(Intent niyet) {
        if (niyet == null) return;

        /* Gelen çağrı bildiriminden mi açıldık? Öyleyse hem ekranı kilidin
           üstüne çıkarıyoruz hem de kullanıcının bastığı düğmeyi (cevapla /
           reddet) web tarafına iletiyoruz. */
        try {
            String cagri = niyet.getStringExtra(MeridyenCagri.EK_CAGRI);
            if (cagri != null && cagri.length() > 0) {
                String eylem = niyet.getStringExtra(MeridyenCagri.EK_EYLEM);
                niyet.removeExtra(MeridyenCagri.EK_CAGRI);
                niyet.removeExtra(MeridyenCagri.EK_EYLEM);
                MeridyenCagri.kilitUstunde(getActivity(), true);
                JSObject v = new JSObject();
                v.put("arayan", cagri);
                v.put("eylem", eylem == null ? "" : eylem);
                notifyListeners("cagriEylemi", v, true);
                bekleyenCagri = v;
                return;
            }
        } catch (Exception e) {}

        String g;
        try {
            g = niyet.getStringExtra(MeridyenBildirimler.EK_GONDEREN);
        } catch (Exception e) {
            return;
        }
        if (g == null || g.length() == 0) return;
        /* Aynı niyet Activity yeniden yaratıldığında tekrar okunabiliyor;
           bir kez işlendikten sonra temizliyoruz ki her dönüşte sohbet
           kendiliğinden açılmasın. */
        try { niyet.removeExtra(MeridyenBildirimler.EK_GONDEREN); } catch (Exception e) {}
        bekleyenGonderen = g;
        JSObject veri = new JSObject();
        veri.put("gonderen", g);
        notifyListeners("bildirimAcildi", veri, true);
    }

    /** Soğuk açılışta kaçırılan "bildirime dokunuldu" olayını web tarafına verir. */
    @PluginMethod
    public void bekleyenAcilis(PluginCall call) {
        JSObject sonuc = new JSObject();
        sonuc.put("gonderen", bekleyenGonderen == null ? "" : bekleyenGonderen);
        bekleyenGonderen = null;
        if (bekleyenCagri != null) {
            sonuc.put("cagri", bekleyenCagri);
            bekleyenCagri = null;
        }
        call.resolve(sonuc);
    }

    private void kanaliKur() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm =
            (NotificationManager) getContext().getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null || nm.getNotificationChannel(KANAL) != null) return;
        /* DÜŞÜK önem: ilerleme bildirimi ekranın üstünde belirip kullanıcıyı
           rahatsız etmemeli, ses ve titreşim de olmamalı. */
        NotificationChannel k = new NotificationChannel(
            KANAL, "Gönderim", NotificationManager.IMPORTANCE_LOW);
        k.setDescription("Dosya gönderilirken ilerlemeyi gösterir");
        k.setShowBadge(false);
        k.enableVibration(false);
        k.setSound(null, null);
        nm.createNotificationChannel(k);
    }

    /** Durum çubuğu ikonu: uygulamanın tek renk "M" ikonu, yoksa sistem ikonu. */
    private int ikon() {
        int id = getContext().getResources().getIdentifier(
            "ic_stat_meridyen", "drawable", getContext().getPackageName());
        return id != 0 ? id : android.R.drawable.stat_sys_upload;
    }

    private PendingIntent uygulamayiAcmaNiyeti() {
        Intent i = getContext().getPackageManager()
            .getLaunchIntentForPackage(getContext().getPackageName());
        if (i == null) return null;
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        int bayrak = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        return PendingIntent.getActivity(getContext(), 0, i, bayrak);
    }

    @PluginMethod
    public void goster(PluginCall call) {
        try {
            kanaliKur();
            String baslik = call.getString("baslik", "Gönderiliyor");
            String alt = call.getString("alt", "");
            Integer y = call.getInt("yuzde", 0);
            int yuzde = Math.max(0, Math.min(100, y == null ? 0 : y));
            Boolean b = call.getBoolean("belirsiz", Boolean.FALSE);
            boolean belirsiz = Boolean.TRUE.equals(b);

            NotificationCompat.Builder kur = new NotificationCompat.Builder(getContext(), KANAL)
                .setSmallIcon(ikon())
                .setContentTitle(baslik)
                .setContentText(alt)
                .setOngoing(true)                 // kaydırarak silinemesin: iş sürüyor
                .setOnlyAlertOnce(true)           // güncellemede ses/titreşim yok
                .setSilent(true)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .setProgress(100, yuzde, belirsiz);

            PendingIntent niyet = uygulamayiAcmaNiyeti();
            if (niyet != null) kur.setContentIntent(niyet);

            /* notify() AYNI id ile: Android bildirimi yerinde günceller.
               Önce iptal ETMİYORUZ — asıl arıza oydu. */
            NotificationManagerCompat.from(getContext()).notify(BILDIRIM_ID, kur.build());
            call.resolve();
        } catch (SecurityException e) {
            // Bildirim izni yoksa gönderim yine sürsün; yalnız bildirim çıkmaz.
            call.resolve();
        } catch (Exception e) {
            call.resolve();
        }
    }

    /**
     * Durum çubuğu ve gezinme çubuğu SİMGELERİNİN rengini ayarlar.
     *
     * Uygulamanın iki ayrı yüzü var: vitrin açık zeminli, sohbet paneli koyu.
     * Sistem çubuklarının simgeleri sabit kalırsa birinde görünmez oluyor —
     * açık zeminde beyaz simge, koyu zeminde siyah simge. Gerçek uygulamalar
     * bunu ekrana göre değiştirir; web tarafı hangi yüzde olduğunu bildiği
     * için kararı oradan alıp burada uyguluyoruz.
     *
     * Çubukların ZEMİN rengine dokunmuyoruz: Android 15'te (targetSdk 35)
     * statusBarColor artık yok sayılıyor, ekran zaten kenardan kenara
     * çiziliyor ve arkasını uygulamanın kendi içeriği dolduruyor.
     */
    @PluginMethod
    public void durumCubugu(PluginCall call) {
        final Boolean k = call.getBoolean("koyuSimge", Boolean.TRUE);
        final boolean koyuSimge = !Boolean.FALSE.equals(k);
        if (getActivity() == null) { call.resolve(); return; }
        getActivity().runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    Window p = getActivity().getWindow();
                    WindowInsetsControllerCompat d =
                        WindowCompat.getInsetsController(p, p.getDecorView());
                    d.setAppearanceLightStatusBars(koyuSimge);
                    d.setAppearanceLightNavigationBars(koyuSimge);
                } catch (Exception e) {}
            }
        });
        call.resolve();
    }

    /**
     * GERÇEK TAM EKRAN — oyun açıkken sistem çubuklarını gizler.
     *
     * Web tarafı katmanı kendi arayüzünün üstüne alabiliyor ama durum ve
     * gezinme çubuklarına dokunamıyor: onlar uygulamanın değil sistemin.
     * Oyunda ikisi de hem yer yiyor hem de tahtanın dibindeki gezinme
     * çubuğuna yanlışlıkla basmak oyunu bölüyor.
     *
     * Davranış olarak "kaydırınca geçici görün" seçiliyor: kullanıcı kenardan
     * kaydırdığında çubuklar kısa süre görünüp kendiliğinden kayboluyor.
     * Tümden kilitlemek (STICKY_IMMERSIVE'in eski katı hâli) geri dönüşü
     * zorlaştırıyor ve Android 15'te zaten önerilmiyor.
     */
    @PluginMethod
    public void tamEkran(PluginCall call) {
        final boolean acik = !Boolean.FALSE.equals(call.getBoolean("acik", Boolean.TRUE));
        if (getActivity() == null) { call.resolve(); return; }
        getActivity().runOnUiThread(new Runnable() {
            @Override
            public void run() {
                try {
                    Window p = getActivity().getWindow();
                    WindowInsetsControllerCompat d =
                        WindowCompat.getInsetsController(p, p.getDecorView());
                    if (acik) {
                        d.setSystemBarsBehavior(
                            WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                        d.hide(WindowInsetsCompat.Type.systemBars());
                    } else {
                        d.show(WindowInsetsCompat.Type.systemBars());
                    }
                } catch (Exception e) {}
            }
        });
        call.resolve();
    }

    @PluginMethod
    public void gizle(PluginCall call) {
        try {
            NotificationManagerCompat.from(getContext()).cancel(BILDIRIM_ID);
        } catch (Exception e) {}
        call.resolve();
    }

    /**
     * Bildirimlerin neden çıkmadığını SÖYLER.
     *
     * Bildirimin sessizce kaybolmasının birkaç ayrı sebebi var ve dışarıdan
     * hepsi birbirine benziyor ("bildirim gelmiyor"). Burada her birini ayrı
     * ayrı okuyup web tarafına veriyoruz; Ayarlar ekranı bunu insan diline
     * çeviriyor. Kullanıcının ekran görüntüsü göndermesine gerek kalmadan
     * hangi ayarın kapalı olduğu görülebiliyor.
     */
    @PluginMethod
    public void tani(PluginCall call) {
        JSObject s = new JSObject();
        try {
            s.put("surum", Build.VERSION.SDK_INT);
            s.put("bildirimAcik", NotificationManagerCompat.from(getContext()).areNotificationsEnabled());

            int onem = -1;      // -1: kanal henüz yok
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                NotificationManager nm = (NotificationManager)
                    getContext().getSystemService(Context.NOTIFICATION_SERVICE);
                if (nm != null) {
                    NotificationChannel k =
                        nm.getNotificationChannel(MeridyenBildirimler.KANAL_MESAJ);
                    if (k != null) onem = k.getImportance();
                }
            } else {
                onem = 3;       // Android 8 öncesi: kanal kavramı yok
            }
            /* 0 = IMPORTANCE_NONE: kullanıcı KANALI kapatmış. Uygulama izni
               açık göründüğü hâlde tek bir bildirim bile çıkmaz — en çok
               yanıltan durum bu. */
            s.put("kanalOnem", onem);

            boolean pilSerbest = true;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                PowerManager pm = (PowerManager) getContext().getSystemService(Context.POWER_SERVICE);
                if (pm != null) {
                    pilSerbest = pm.isIgnoringBatteryOptimizations(getContext().getPackageName());
                }
            }
            /* Pil iyileştirmesi açıkken üretici katmanları (Xiaomi, Huawei,
               Samsung...) uygulamayı uyutup push teslimini geciktirebiliyor. */
            s.put("pilSerbest", pilSerbest);
            s.put("nobet", MeridyenNobet.calisiyor);
            /* İşleyici (renderer) süreç önceliği sabitlendi mi? Arka planda
               sayfanın hiç durmamasının şartı bu. */
            s.put("islemciOnceligi", oncelikSabit);
            s.put("gorunurlukSabit", MeridyenWebView.arkaPlandaCalis);
            /* HANGİ WebView sınıfı CANLI? Bayrağın açık olması yetmiyor: sınıf
               gerçekten örneklenmediyse bayrak hiçbir şey yapmıyor. Tam bu
               oldu — layout ezmesi yanlış dosyayı eziyordu, sınıf derleniyordu
               ama Capacitor kendi WebView'ını açıyordu ve arka planda donma
               sürüyordu. Tanıda görünmediği için aylarca fark edilmedi. */
            WebView wv = (getBridge() != null) ? getBridge().getWebView() : null;
            s.put("webviewSinif", wv == null ? "yok" : wv.getClass().getSimpleName());
            s.put("gorunurlukCalisiyor", wv instanceof MeridyenWebView);
            s.put("onde", ondeMi);
            /* WebView'ın işleyici süreci kaç kez öldü? Sıfırdan büyükse
               "arka planda durdu" şikayetinin sebebi donma DEĞİL, sayfanın
               tümden yok olmasıydı — ikisi kayıtlarda aynı görünüyor. */
            s.put("isleyiciOlumu", MeridyenDirilis.sayi(getContext()));
            s.put("isleyiciOncekiMs", MeridyenDirilis.oncekiMs(getContext()));
            s.put("isleyiciCokme", MeridyenDirilis.cokmeMiydi(getContext()));
            s.put("kayanEkran", MeridyenKayanEkran.desteklenir(getContext()));
            s.put("kayanEkranIzni", MeridyenKayanEkran.izinVarMi(getContext()));
            s.put("tamEkranCagri", MeridyenCagri.tamEkranIzniVarMi(getContext()));
        } catch (Exception e) {
            s.put("hata", String.valueOf(e.getMessage()));
        }
        call.resolve(s);
    }

    /* ================= MESAJ BİLDİRİMİ =================
     *
     * Uygulama açıkken bildirimi eskiden Capacitor'un yerel bildirim eklentisi
     * çiziyordu; o eklenti her çağrıda aynı id'yi silip yeniden yayınladığı
     * için aynı sohbetin ikinci mesajı birincinin ÜSTÜNE yazıyordu — okunmadan
     * kaybolan mesajın sebebi buydu. Artık açıkken de kapalıyken de bildirim
     * TEK yoldan geçiyor (MeridyenBildirimler): mesajlar birikiyor ve
     * bildirimler tek başlık altında gruplanıyor.
     */
    @PluginMethod
    public void mesajBildirimi(PluginCall call) {
        MeridyenBildirimler.mesaj(
            getContext(),
            call.getString("baslik", "Meridyen"),
            call.getString("govde", ""),
            call.getString("etiket", "meridyen"),
            call.getString("gonderen", null),
            call.getString("tur", null),
            /* Mesajın veritabanı anahtarı: aynı mesajın push'u da gelirse
               ikinci kez gösterilmesin (MeridyenBildirimler tekilleştirme). */
            call.getString("anahtar", null));
        call.resolve();
    }

    /* ================= GELEN ÇAĞRI ================= */

    /**
     * Gelen çağrıyı tam ekran bildirimle duyurur; uygulama arka plandaysa
     * ya da ekran kilitliyse Android uygulamayı öne çıkarır.
     *
     * Dönen `tamEkran` değeri, uygulamanın gerçekten öne gelip gelemeyeceğini
     * söylüyor (Android 14'te ayrı bir izin). Web tarafı buna bakarak kendi
     * zil sesini çalıp çalmayacağına karar veriyor: sistem zaten çalacaksa
     * ikinci bir zil gürültü olurdu.
     */
    @PluginMethod
    public void cagriBildirimi(PluginCall call) {
        boolean tamEkran = MeridyenCagri.goster(
            getContext(),
            call.getString("ad", "Bilinmeyen"),
            call.getString("arayan", null),
            call.getString("tur", "ses"));
        JSObject s = new JSObject();
        s.put("gosterildi", true);
        s.put("tamEkran", tamEkran);
        call.resolve(s);
    }

    /** Çağrı bitti/kabul edildi/reddedildi: bildirim ve kilit üstü kipi kalksın. */
    @PluginMethod
    public void cagriKapat(PluginCall call) {
        MeridyenCagri.kapat(getContext());
        if (getActivity() != null) {
            getActivity().runOnUiThread(() -> MeridyenCagri.kilitUstunde(getActivity(), false));
        }
        call.resolve();
    }

    /** Tam ekran çağrı izni kapalıysa kullanıcı tek dokunuşla açabilsin. */
    @PluginMethod
    public void tamEkranAyarlariniAc(PluginCall call) {
        try {
            Intent i;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                i = new Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT);
                i.setData(Uri.parse("package:" + getContext().getPackageName()));
            } else {
                i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                i.setData(Uri.parse("package:" + getContext().getPackageName()));
            }
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(i);
        } catch (Exception e) {}
        call.resolve();
    }

    /** Sohbet uygulamada açıldığında çağrılıyor: okunan mesaj bildirimde
     *  durmamalı, biriken satırlar da unutulmalı. */
    @PluginMethod
    public void bildirimTemizle(PluginCall call) {
        String etiket = call.getString("etiket", null);
        if (etiket == null || etiket.length() == 0) MeridyenBildirimler.hepsiniTemizle(getContext());
        else MeridyenBildirimler.temizle(getContext(), etiket);
        call.resolve();
    }

    /**
     * Sınama bildirimi — GERÇEK mesaj bildirimiyle aynı yoldan.
     *
     * Bilerek MeridyenBildirimler.mesaj() çağrılıyor: sınama görünüyorsa
     * kanal, izin, ikon ve dokunma niyeti çalışıyor demektir. Ayrı bir
     * "sınama bildirimi" kodu yazsaydık gerçek yolu değil kendisini sınardı.
     */
    @PluginMethod
    public void sina(PluginCall call) {
        MeridyenBildirimler.mesaj(
            getContext(),
            "Meridyen",
            "Sınama bildirimi — bunu gördüysen bildirimler çalışıyor.",
            "meridyen-sinama",
            null,
            "sinama");
        call.resolve();
    }

    /* ================= ARKA PLANDA BAĞLI KALMA ================= */

    /** Web tarafı "oturum açık ve ayar açık" dediğinde nöbeti başlatıyor.
     *  Bilerek uygulama GÖRÜNÜRKEN çağrılıyor: Android 12'den beri arka
     *  plandan ön plan servisi başlatmak reddediliyor. */
    @PluginMethod
    public void nobet(PluginCall call) {
        boolean acik = Boolean.TRUE.equals(call.getBoolean("acik", Boolean.FALSE));
        try {
            if (acik) MeridyenNobet.baslat(getContext());
            else MeridyenNobet.durdur(getContext());
        } catch (Exception e) {}
        JSObject s = new JSObject();
        s.put("calisiyor", MeridyenNobet.calisiyor);
        call.resolve(s);
    }

    /** Pil iyileştirmesinden muafiyet penceresi. Muafiyet olmadan üretici
     *  katmanları (Xiaomi, Huawei, Samsung...) uygulamayı arka planda
     *  uyutup bildirimleri geciktirebiliyor. */
    /** Şu anda muaf mıyız? Yan etkisi yok: ayar satırını çizerken ve
     *  "bir daha sorma" kararında kullanılıyor. */
    private boolean pilMuafMi() {
        try {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return true;
            PowerManager pm = (PowerManager) getContext().getSystemService(Context.POWER_SERVICE);
            if (pm == null) return false;
            return pm.isIgnoringBatteryOptimizations(getContext().getPackageName());
        } catch (Exception e) {
            return false;
        }
    }

    @PluginMethod
    public void pilDurumu(PluginCall call) {
        JSObject s = new JSObject();
        s.put("muaf", pilMuafMi());
        call.resolve(s);
    }

    /* ================= GÖRSEL ÇÖZME (HEIC/HEIF) =================
       WebView (Chromium) HEIC/HEIF çözemiyor; Samsung/Xiaomi kameraları
       "yüksek verimli fotoğraf" açıkken bu biçimde çekiyor ve paylaşımda
       "Dosya okunamadı" çıkıyordu. Android 9+ ImageDecoder bu biçimleri (ve
       EXIF yönünü) kendisi çözüyor: dosyanın baytlarını alıp uzun kenarı
       sınırlanmış bir JPEG döndürüyoruz. Eklenti yöntemleri ana iş parçacığında
       değil, Capacitor'ın kendi iş parçacığında çalışıyor. */
    @PluginMethod
    public void gorselJpeg(PluginCall call) {
        String veri = call.getString("veri");
        int enBuyuk = call.getInt("enBuyuk", 2400);
        if (veri == null || veri.isEmpty()) { call.reject("veri yok"); return; }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) { call.reject("Android 9 öncesinde bu biçim çözülemiyor"); return; }
        try {
            byte[] baytlar = android.util.Base64.decode(veri, android.util.Base64.DEFAULT);
            android.graphics.ImageDecoder.Source kaynak =
                    android.graphics.ImageDecoder.createSource(java.nio.ByteBuffer.wrap(baytlar));
            final int sinir = Math.max(64, enBuyuk);
            android.graphics.Bitmap bmp = android.graphics.ImageDecoder.decodeBitmap(kaynak, (cozucu, bilgi, k) -> {
                int g = bilgi.getSize().getWidth(), y = bilgi.getSize().getHeight();
                float oran = Math.min(1f, (float) sinir / Math.max(g, y));
                if (oran < 1f) cozucu.setTargetSize(Math.max(1, Math.round(g * oran)), Math.max(1, Math.round(y * oran)));
                cozucu.setAllocator(android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE);
            });
            java.io.ByteArrayOutputStream cikti = new java.io.ByteArrayOutputStream();
            bmp.compress(android.graphics.Bitmap.CompressFormat.JPEG, 90, cikti);
            bmp.recycle();
            JSObject s = new JSObject();
            s.put("veri", "data:image/jpeg;base64," +
                    android.util.Base64.encodeToString(cikti.toByteArray(), android.util.Base64.NO_WRAP));
            call.resolve(s);
        } catch (Throwable e) {
            call.reject("görsel çözülemedi: " + e.getMessage());
        }
    }

    @PluginMethod
    public void pilIzniIste(PluginCall call) {
        boolean muaf = pilMuafMi();
        try {
            if (!muaf && Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                /* Doğrudan "izin ver" penceresi REQUEST_IGNORE_BATTERY_OPTIMIZATIONS
                   izni ister; manifestte yok (Play'de kısıtlı), pencere hiçbir
                   şey göstermeden kapanıyordu. İzin yoksa pil ayarları listesini
                   aç: kullanıcı Meridyen'i orada "kısıtlama yok" yapabiliyor. */
                boolean izinVar = getContext().checkSelfPermission(
                        "android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS")
                        == android.content.pm.PackageManager.PERMISSION_GRANTED;
                Intent i;
                if (izinVar) {
                    i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
                    i.setData(Uri.parse("package:" + getContext().getPackageName()));
                } else {
                    i = new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS);
                }
                i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                getContext().startActivity(i);
            }
        } catch (Exception e) {
            /* Bazı cihazlarda bu niyet hiç yok; kullanıcı ayarlardan elle
               yapabilir, uygulama çalışmaya devam etmeli. */
        }
        JSObject s = new JSObject();
        s.put("muaf", muaf);          // İSTEMEDEN ÖNCEKİ durum
        call.resolve(s);
    }

    /* ================= KAYAN EKRAN (Picture-in-Picture) ================= */

    /** Görüntülü görüşme başladı/bitti. Yalnız sürerken kendiliğinden kayan
     *  ekrana geçiliyor; yoksa ana ekrana dönerken vitrin küçük bir pencerede
     *  asılı kalırdı. */
    @PluginMethod
    public void kayanEkranDurumu(PluginCall call) {
        final boolean suruyor = Boolean.TRUE.equals(call.getBoolean("gorusme", Boolean.FALSE));
        final Integer e = call.getInt("en", 16);
        final Integer b = call.getInt("boy", 9);
        if (getActivity() != null) {
            getActivity().runOnUiThread(() -> MeridyenKayanEkran.gorusmeDurumu(
                getActivity(), suruyor, e == null ? 16 : e, b == null ? 9 : b));
        }
        JSObject s = new JSObject();
        s.put("destek", MeridyenKayanEkran.desteklenir(getContext()));
        s.put("izin", MeridyenKayanEkran.izinVarMi(getContext()));
        call.resolve(s);
    }

    /** Düğmeyle elle geçiş. */
    @PluginMethod
    public void kayanEkranaGec(PluginCall call) {
        final JSObject s = new JSObject();
        if (getActivity() == null) { s.put("oldu", false); call.resolve(s); return; }
        getActivity().runOnUiThread(() -> {
            boolean oldu = MeridyenKayanEkran.gir(getActivity());
            s.put("oldu", oldu);
            call.resolve(s);
        });
    }

    /** Kayan ekran izni kapalıysa kullanıcı tek dokunuşla açabilsin.
     *  Bu ekran bazı cihazlarda uygulamanın kendi ayar sayfasında, bazılarında
     *  ayrı bir "Resim içinde resim" listesinde; ikisini de deniyoruz. */
    @PluginMethod
    public void kayanEkranAyarlariniAc(PluginCall call) {
        try {
            Intent i = new Intent("android.settings.PICTURE_IN_PICTURE_SETTINGS");
            i.setData(Uri.parse("package:" + getContext().getPackageName()));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(i);
        } catch (Exception e) {
            try {
                Intent i2 = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                i2.setData(Uri.parse("package:" + getContext().getPackageName()));
                i2.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                getContext().startActivity(i2);
            } catch (Exception e2) {}
        }
        call.resolve();
    }

    /** MainActivity'den: ana ekrana dönülüyor. */
    public static void ayrilirken(android.app.Activity a) {
        try { MeridyenKayanEkran.ayrilirken(a); } catch (Exception e) {}
    }

    /** MainActivity'den: kayan ekran kipine girildi/çıkıldı. Web tarafı bu
     *  kipte yalnız karşı tarafın görüntüsünü çiziyor — küçük pencerede
     *  tüm arayüzü göstermenin anlamı yok. */
    public static void kayanEkranDegisti(boolean icinde) {
        if (ornek == null) return;
        try {
            JSObject v = new JSObject();
            v.put("icinde", icinde);
            ornek.notifyListeners("kayanEkranDegisti", v, true);
        } catch (Exception e) {}
    }

    /** Sistemin bildirim ayarlarını açar: tanı bir şeyin kapalı olduğunu
     *  söylediğinde kullanıcı tek dokunuşla düzeltebilsin. */
    @PluginMethod
    public void bildirimAyarlariniAc(PluginCall call) {
        try {
            Intent i;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                i.putExtra(Settings.EXTRA_APP_PACKAGE, getContext().getPackageName());
            } else {
                i = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                i.setData(Uri.parse("package:" + getContext().getPackageName()));
            }
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(i);
        } catch (Exception e) {}
        call.resolve();
    }
}
