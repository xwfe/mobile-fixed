import android.app.IActivityManager;
import android.app.UiAutomationConnection;
import android.content.AttributionSource;
import android.content.ComponentName;
import android.content.Context;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Looper;
import android.os.ServiceManager;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;

public final class QnsPatch {
    private static final String PKG = System.getProperty("carrier.ims.pkg", "io.github.vvb2060.ims.mod");
    private static final String CLS_PREFIX = "io.github.vvb2060.ims.privileged.";
    private static final String BROKER = CLS_PREFIX + "BrokerInstrumentation";
    private static final String RESETTER = CLS_PREFIX + "ImsResetter";
    private static final int SUB_ID = Integer.parseInt(System.getProperty("voxi.sub.id", "9"));

    private static void initTelephonyServiceManager() {
        try {
            Class<?> tfi = Class.forName("android.telephony.TelephonyFrameworkInitializer");
            if (tfi.getMethod("getTelephonyServiceManager").invoke(null) == null) {
                Class<?> tsm = Class.forName("android.os.TelephonyServiceManager");
                Constructor<?> ctor = tsm.getDeclaredConstructor();
                ctor.setAccessible(true);
                tfi.getMethod("setTelephonyServiceManager", tsm).invoke(null, ctor.newInstance());
            }
        } catch (Throwable ignored) {
        }
    }

    private static void fixContextPackage(Context ctx, String pkg) throws Exception {
        for (String fieldName : new String[]{"mBasePackageName", "mOpPackageName"}) {
            Field f = ctx.getClass().getDeclaredField(fieldName);
            f.setAccessible(true);
            f.set(ctx, pkg);
        }
        Field attr = ctx.getClass().getDeclaredField("mAttributionSource");
        attr.setAccessible(true);
        AttributionSource src = new AttributionSource.Builder(android.os.Process.myUid())
                .setPackageName(pkg)
                .build();
        attr.set(ctx, src);
    }

    private static void startInstrNoWait(String cls, Bundle args) throws Exception {
        IBinder b = ServiceManager.getService("activity");
        if (b == null) throw new IllegalStateException("activity service null");
        IActivityManager am = IActivityManager.Stub.asInterface(b);
        boolean started = am.startInstrumentation(
                new ComponentName(PKG, cls),
                null,
                8, // INSTR_FLAG_NO_RESTART
                args,
                null,
                new UiAutomationConnection(),
                0,
                null
        );
        if (!started) throw new IllegalStateException("startInstrumentation returned false for " + cls);
    }

    private static String dumpOverrides() throws Exception {
        java.lang.Process p = new ProcessBuilder("/system/bin/dumpsys", "carrier_config").start();
        StringBuilder sb = new StringBuilder();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            boolean inBlock = false;
            int remain = 0;
            while ((line = r.readLine()) != null) {
                if (line.contains("mOverrideConfigs") || line.contains("overrideConfig: subId=" + SUB_ID)) {
                    inBlock = true;
                    remain = 15;
                }
                if (inBlock && remain > 0) {
                    sb.append(line).append('\n');
                    remain--;
                }
            }
        }
        p.waitFor();
        return sb.toString();
    }

    private static void wakeCarrierImsProvider() {
        try {
            java.lang.Process p = new ProcessBuilder(
                    "/system/bin/content", "call", "--uri", "content://" + PKG + ".shizuku", "--method", "ping"
            ).start();
            p.getInputStream().readAllBytes();
            p.waitFor();
            Thread.sleep(600);
        } catch (Exception ignored) {
        }
    }

    private static void wakeCarrierImsUi() {
        try {
            java.lang.Process p = new ProcessBuilder(
                    "/system/bin/cmd", "activity", "start-activity", "-W", "-n",
                    PKG + "/io.github.vvb2060.ims.ui.MainActivity"
            ).start();
            p.getInputStream().readAllBytes();
            p.waitFor();
            Thread.sleep(1500);
        } catch (Exception ignored) {
        }
    }

    private static Bundle buildPatchBundle(String countryIsoOverride) {
        Bundle args = new Bundle();
        args.putInt("select_sim_id", SUB_ID);
        args.putBoolean("reset", false);
        args.putBoolean("prefer_persistent", false);
        args.putBoolean("qns.block_iwlan_in_international_roaming_without_wwan_bool", false);
        args.putBoolean("qns.support_wfc_during_airplane_mode_bool", true);
        args.putBoolean("carrier_wfc_ims_roaming_available_bool", true);
        args.putBoolean("carrier_default_wfc_ims_roaming_enabled_bool", true);
        args.putInt("carrier_default_wfc_ims_roaming_mode_int", 2);
        if (countryIsoOverride != null && !countryIsoOverride.isEmpty()) {
            args.putString("sim_country_iso_override_string", countryIsoOverride);
        }
        return args;
    }

    private static boolean verifyPatched() throws Exception {
        String dump = dumpOverrides();
        return dump.contains("qns.block_iwlan_in_international_roaming_without_wwan_bool=false")
            || dump.contains("qns.block_iwlan_in_international_roaming_without_wwan_bool = false");
    }

    private static void applyPatch(String countryIsoOverride) throws Exception {
        wakeCarrierImsProvider();
        startInstrNoWait(BROKER, buildPatchBundle(countryIsoOverride));
        for (int i = 0; i < 12; i++) {
            Thread.sleep(250);
            if (verifyPatched()) {
                System.out.println("PATCH_APPLIED_OK");
                return;
            }
        }
        wakeCarrierImsUi();
        startInstrNoWait(BROKER, buildPatchBundle(countryIsoOverride));
        for (int i = 0; i < 16; i++) {
            Thread.sleep(250);
            if (verifyPatched()) {
                System.out.println("PATCH_APPLIED_OK");
                return;
            }
        }
        throw new IllegalStateException("BrokerInstrumentation did not write override");
    }

    private static void setCarrierTestMccOrClear(String mccmncOrNull) throws Exception {
        IBinder b = ServiceManager.getService("phone");
        if (b == null) throw new IllegalStateException("phone service null");
        Class<?> stubCls = Class.forName("com.android.internal.telephony.ITelephony$Stub");
        Object telephony = stubCls.getMethod("asInterface", IBinder.class).invoke(null, b);
        Method setOverride = telephony.getClass().getMethod(
                "setCarrierTestOverride",
                int.class,
                String.class, String.class, String.class, String.class,
                String.class, String.class, String.class, String.class, String.class
        );
        // Pass ALL nulls when clearing so CarrierTestOverride.isClearOverride() == true
        // (isInTestMode="false") and genuine SIM IMSI/GID1/ICCID are 100% preserved.
        setOverride.invoke(
                telephony, SUB_ID,
                mccmncOrNull, null, null, null, null, null, null, null, null
        );
    }

    private static void reloadQnsCarrierId() throws Exception {
        System.out.println("MCC_BOUNCE_STEP1 -> 23410 (O2 UK, null IMSI override) to flip QNS mCurrCarrierId");
        setCarrierTestMccOrClear("23410");
        Thread.sleep(2800);

        System.out.println("MCC_BOUNCE_STEP2 -> ALL NULLS (isClearOverride=true) to restore genuine SIM IMSI & 23415");
        setCarrierTestMccOrClear(null);
        Thread.sleep(3200);
        System.out.println("MCC_BOUNCE_CLEAN_RESTORED_OK");
    }

    private static void clearTestOverrideOnly() throws Exception {
        setCarrierTestMccOrClear(null);
        Thread.sleep(2000);
        System.out.println("CARRIER_TEST_OVERRIDE_CLEARED_OK");
    }

    private static void resetIms() throws Exception {
        Bundle args = new Bundle();
        args.putInt("select_sim_id", SUB_ID);
        startInstrNoWait(RESETTER, args);
        Thread.sleep(1000);
        System.out.println("IMS_RESET_OK");
    }

    public static void main(String[] args) {
        try {
            Looper.prepareMainLooper();
            initTelephonyServiceManager();
            Class<?> at = Class.forName("android.app.ActivityThread");
            Object thread = at.getMethod("systemMain").invoke(null);
            Context sys = (Context) at.getMethod("getSystemContext").invoke(thread);
            Context ctx = sys.createPackageContext("com.android.shell", 0);
            fixContextPackage(ctx, "com.android.shell");

            String cmd = args.length > 0 ? args[0] : "read";
            if ("read".equals(cmd)) {
                System.out.println(dumpOverrides());
            } else if ("apply".equals(cmd)) {
                String iso = args.length > 1 ? args[1] : null;
                applyPatch(iso);
                System.out.println(dumpOverrides());
            } else if ("reload-esim".equals(cmd)) {
                reloadQnsCarrierId();
            } else if ("clear-test-override".equals(cmd)) {
                clearTestOverrideOnly();
            } else if ("reset-ims".equals(cmd)) {
                resetIms();
            } else {
                throw new IllegalArgumentException("Unknown cmd: " + cmd);
            }
            System.exit(0);
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            System.exit(1);
        }
    }
}
