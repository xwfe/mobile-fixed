import android.content.AttributionSource;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.IpConfiguration;
import android.net.LinkAddress;
import android.net.Network;
import android.net.StaticIpConfiguration;
import android.net.wifi.WifiConfiguration;
import android.net.wifi.WifiManager;
import android.os.Looper;
import android.os.Parcel;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.lang.reflect.Field;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class WifiTrial {
    private static final Path BACKUP = Paths.get("before");
    private static final Path ORIG_ROUTER = Paths.get("orig-router");
    private static final Path STATIC = Paths.get("trial-ip");
    private static final Path PROBE = Paths.get("probe-owned");
    private static final Path NET_ID_FILE = Paths.get("active-net-id");
    private static final String HTTPS = "https://connectivitycheck.gstatic.com/generate_204";
    private static final String KEY = "captive_portal_https_url";

    private static Context context;
    private static WifiManager wifi;
    private static int activeNetId = -1;
    private static String activeQuotedSsid = null;
    private static InetAddress addr, router;
    private static List<InetAddress> dns;

    private static void check(boolean ok, String message) {
        if (!ok) throw new IllegalStateException(message);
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
        check(pkg.equals(ctx.getOpPackageName()), "opPackageName fix failed");
    }

    private static void detectActiveWifi() throws Exception {
        if (activeNetId >= 0 && activeQuotedSsid != null) return;
        if (Files.exists(NET_ID_FILE)) {
            String[] parts = Files.readString(NET_ID_FILE, StandardCharsets.UTF_8).trim().split("\n", 2);
            activeNetId = Integer.parseInt(parts[0].trim());
            activeQuotedSsid = parts.length > 1 ? parts[1].trim() : null;
            return;
        }
        java.lang.Process status = new ProcessBuilder("/system/bin/cmd", "wifi", "status").start();
        String live = new String(status.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        check(status.waitFor() == 0, "cmd wifi status failed");
        activeQuotedSsid = extract(live, "SSID: (\"[^\"]+\"),");
        activeNetId = Integer.parseInt(extract(live, "Net ID: (\\d+),"));
    }

    private static void setWifiEnabled(boolean enabled) throws Exception {
        java.lang.Process p = new ProcessBuilder(
                "/system/bin/cmd", "wifi", "set-wifi-enabled", enabled ? "enabled" : "disabled"
        ).start();
        p.getInputStream().readAllBytes();
        check(p.waitFor() == 0, "cmd wifi set-wifi-enabled failed");
    }

    private static WifiConfiguration profile() throws Exception {
        detectActiveWifi();
        List<WifiConfiguration> list = wifi.getConfiguredNetworks();
        if (list == null || list.isEmpty()) {
            list = wifi.getPrivilegedConfiguredNetworks();
        }
        if (list != null) {
            for (WifiConfiguration c : list) {
                if (c.networkId == activeNetId && (activeQuotedSsid == null || activeQuotedSsid.equals(c.SSID))) {
                    return c;
                }
            }
        }
        throw new IllegalStateException("expected saved WiFi profile not found for netId=" + activeNetId);
    }

    private static String extract(String text, String regex) {
        Matcher m = Pattern.compile(regex).matcher(text);
        check(m.find(), "WiFi data not found: " + regex);
        return m.group(1);
    }

    private static IpConfiguration ipConfig(WifiConfiguration c) throws Exception {
        return (IpConfiguration) WifiConfiguration.class.getMethod("getIpConfiguration").invoke(c);
    }

    private static String assignmentOf(IpConfiguration ip) throws Exception {
        return String.valueOf(IpConfiguration.class.getMethod("getIpAssignment").invoke(ip));
    }

    private static String assignment(WifiConfiguration c) throws Exception {
        return assignmentOf(ipConfig(c));
    }

    private static boolean matchesTarget(IpConfiguration target, WifiConfiguration actual) throws Exception {
        String want = assignmentOf(target);
        String got = assignment(actual);
        if (!want.equals(got)) return false;
        if ("DHCP".equals(want)) return true;
        return target.equals(ipConfig(actual));
    }

    private static String liveWifiLine() throws Exception {
        String line = null;
        java.lang.Process dc = new ProcessBuilder("/system/bin/dumpsys", "connectivity").start();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(dc.getInputStream(), StandardCharsets.UTF_8))) {
            String t;
            while ((t = r.readLine()) != null) {
                if (t.startsWith("  NetworkAgentInfo") && t.contains("Transports: WIFI ")
                        && t.contains("InterfaceName: wlan0 ") && t.contains("NOT_VPN")) {
                    if (line != null) return null;
                    line = t;
                }
            }
        }
        if (dc.waitFor() != 0) return null;
        return line;
    }

    private static String liveGateway() {
        try {
            String line = liveWifiLine();
            if (line == null) return null;
            Matcher m = Pattern.compile("0\\.0\\.0\\.0/0 -> ([0-9.]+) wlan0").matcher(line);
            return m.find() ? m.group(1) : null;
        } catch (Exception e) {
            return null;
        }
    }

    private static void preflight() throws Exception {
        WifiConfiguration c = profile();
        java.lang.Process status = new ProcessBuilder("/system/bin/cmd", "wifi", "status").start();
        String live = new String(status.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        check(status.waitFor() == 0 && live.contains("SSID: " + activeQuotedSsid + ",") && live.contains("Net ID: " + activeNetId + ","),
                "not using requested WiFi");
        check("DHCP".equals(assignment(c)), "not DHCP");
        check("NONE".equals(String.valueOf(IpConfiguration.class.getMethod("getProxySettings")
                .invoke(ipConfig(c)))), "custom proxy in use");
        WifiConfiguration.class.getMethod("setIpConfiguration", IpConfiguration.class);
        String line = liveWifiLine();
        check(line != null, "missing WiFi");
        String id = extract(line, "network\\{(\\d+)\\}");
        addr = InetAddress.getByName(extract(live, "IP: /([0-9.]+)"));
        router = InetAddress.getByName(extract(line, "0\\.0\\.0\\.0/0 -> ([0-9.]+) wlan0"));
        check(addr instanceof Inet4Address && addr.isSiteLocalAddress() && line.contains(addr.getHostAddress() + "/24"),
                "unexpected address or prefix");
        dns = new ArrayList<>();
        for (String item : extract(line, "DnsAddresses: \\[([^\\]]+)\\]").split(",")) {
            String value = item.trim().replace("/", "");
            check(value.matches("[0-9a-fA-F:.]+(%wlan0)?"), "unexpected DNS format");
            if (!value.contains(":")) dns.add(InetAddress.getByName(value));
        }
        check(!dns.isEmpty(), "no IPv4 resolver");
        System.out.println("WiFi: profile=" + activeNetId + " DHCP proxy=NONE /24; IPv4 DNS count=" + dns.size() + " router=" + router.getHostAddress());
        for (Network n : context.getSystemService(ConnectivityManager.class).getAllNetworks()) {
            if (!n.toString().equals(id)) continue;
            for (InetAddress a : n.getAllByName("epdg.epc.mnc015.mcc234.pub.3gppnetwork.org")) {
                if (a instanceof Inet4Address && !a.isSiteLocalAddress()) System.out.println("ePDG=" + a.getHostAddress());
            }
        }
    }

    private static byte[] pack(IpConfiguration ip) {
        Parcel parcel = Parcel.obtain();
        try {
            ip.writeToParcel(parcel, 0);
            return parcel.marshall();
        } finally {
            parcel.recycle();
        }
    }

    private static IpConfiguration unpack(Path path) throws Exception {
        byte[] bytes = Files.readAllBytes(path);
        Parcel parcel = Parcel.obtain();
        try {
            parcel.unmarshall(bytes, 0, bytes.length);
            parcel.setDataPosition(0);
            return IpConfiguration.CREATOR.createFromParcel(parcel);
        } finally {
            parcel.recycle();
        }
    }

    private static void store(Path path, IpConfiguration ip) throws Exception {
        Files.write(path, pack(ip), StandardOpenOption.CREATE_NEW);
        check(matchesTarget(ip, profile()) || ip.equals(unpack(path)), "IP backup verification failed");
    }

    private static void setIp(WifiConfiguration c, IpConfiguration ip, String expectedGw, boolean bounceWifiToUnthrottleIwlan) throws Exception {
        WifiConfiguration.class.getMethod("setIpConfiguration", IpConfiguration.class).invoke(c, ip);
        wifi.save(c, null);
        boolean saved = false;
        for (int i = 0; i < 20; i++) {
            if (matchesTarget(ip, profile())) {
                saved = true;
                break;
            }
            Thread.sleep(250);
        }
        if (!saved) {
            check(wifi.updateNetwork(c) == activeNetId, "WiFi update denied");
            for (int i = 0; i < 12; i++) {
                if (matchesTarget(ip, profile())) {
                    saved = true;
                    break;
                }
                Thread.sleep(250);
            }
        }
        check(saved, "IP setting not confirmed");

        if (bounceWifiToUnthrottleIwlan) {
            setWifiEnabled(false);
            Thread.sleep(2200);
            setWifiEnabled(true);
            Thread.sleep(1000);
            try {
                wifi.connect(activeNetId, null);
            } catch (Exception ignored) {
            }
        }

        if (expectedGw != null && !expectedGw.isEmpty()) {
            for (int i = 0; i < (bounceWifiToUnthrottleIwlan ? 64 : 12); i++) {
                if (expectedGw.equals(liveGateway())) return;
                Thread.sleep(250);
            }
            wifi.disconnect();
            Thread.sleep(500);
            wifi.connect(activeNetId, null);
            for (int i = 0; i < 60; i++) {
                if (expectedGw.equals(liveGateway())) return;
                Thread.sleep(250);
            }
            throw new IllegalStateException("Live gateway did not switch to " + expectedGw + " (current=" + liveGateway() + ")");
        }
    }

    private static String setting(String action) throws Exception {
        List<String> args = new ArrayList<>(Arrays.asList("/system/bin/settings", action, "global", KEY));
        if ("put".equals(action)) args.add(HTTPS);
        java.lang.Process p = new ProcessBuilder(args).start();
        String result = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8).trim();
        check(p.waitFor() == 0, "settings command failed");
        return result;
    }

    private static void restore() throws Exception {
        try {
            try {
                setWifiEnabled(true);
            } catch (Exception ignored) {
            }
            for (int i = 0; i < 24; i++) {
                try {
                    profile();
                    break;
                } catch (Exception e) {
                    Thread.sleep(250);
                }
            }
            if (Files.exists(BACKUP)) {
                IpConfiguration orig = unpack(BACKUP);
                String origGw = Files.exists(ORIG_ROUTER)
                        ? Files.readString(ORIG_ROUTER, StandardCharsets.UTF_8).trim()
                        : null;
                WifiConfiguration c = profile();
                boolean alreadyDhcp = "DHCP".equals(assignment(c));
                boolean needRoute = origGw != null && !origGw.isEmpty() && !origGw.equals(liveGateway());
                if (!alreadyDhcp) {
                    if (Files.exists(STATIC)) {
                        check(matchesTarget(unpack(STATIC), c), "WiFi changed separately, not overwriting");
                    }
                    setIp(c, orig, origGw, false);
                } else if (needRoute) {
                    wifi.disconnect();
                    Thread.sleep(500);
                    wifi.connect(activeNetId, null);
                    for (int i = 0; i < 60; i++) {
                        if (origGw.equals(liveGateway())) break;
                        Thread.sleep(250);
                    }
                }
                check("DHCP".equals(assignment(profile())), "DHCP restore not confirmed");
                if (origGw != null && !origGw.isEmpty()) {
                    check(origGw.equals(liveGateway()), "DHCP live gateway restore not confirmed");
                }
                Files.deleteIfExists(NET_ID_FILE);
                System.out.println("DHCP restored");
            }
        } finally {
            if (HTTPS.equals(setting("get"))) {
                setting("delete");
                check("null".equals(setting("get")), "probe restore not confirmed");
            }
        }
        if (!Files.exists(Paths.get("done"))) {
            Files.write(Paths.get("done"), new byte[0]);
        }
    }

    private static void trial(String mac, String expected, boolean dry) throws Exception {
        preflight();
        check(mac.matches("[0-9.]+") && addr.getHostAddress().equals(expected), "client mismatch");
        InetAddress gateway = InetAddress.getByName(mac);
        check(!gateway.equals(router) && !gateway.equals(addr) && gateway instanceof Inet4Address
                && Arrays.equals(Arrays.copyOf(gateway.getAddress(), 3), Arrays.copyOf(addr.getAddress(), 3)),
                "gateway not distinct and on same LAN");
        LinkAddress local = LinkAddress.class.getConstructor(InetAddress.class, int.class).newInstance(addr, 24);
        StaticIpConfiguration tmp = new StaticIpConfiguration.Builder()
                .setIpAddress(local).setGateway(gateway).setDnsServers(dns).build();
        IpConfiguration planned = new IpConfiguration.Builder().setStaticIpConfiguration(tmp).build();
        WifiConfiguration c = profile();
        check("DHCP".equals(assignment(c)) && "null".equals(setting("get")), "baseline changed");
        check(!Files.exists(BACKUP) && !Files.exists(ORIG_ROUTER) && !Files.exists(PROBE) && !Files.exists(STATIC)
                && !Files.exists(Paths.get("done")) && !Files.exists(Paths.get("stop")), "trial already used");
        Files.writeString(NET_ID_FILE, activeNetId + "\n" + activeQuotedSsid, StandardCharsets.UTF_8, StandardOpenOption.CREATE_NEW);
        store(BACKUP, ipConfig(c));
        Files.writeString(ORIG_ROUTER, router.getHostAddress(), StandardCharsets.UTF_8, StandardOpenOption.CREATE_NEW);
        store(STATIC, planned);
        if (dry) {
            check("DHCP".equals(assignmentOf(unpack(BACKUP))), "backup mismatch");
            Files.delete(STATIC);
            Files.delete(ORIG_ROUTER);
            Files.delete(BACKUP);
            Files.deleteIfExists(NET_ID_FILE);
            System.out.println("DRY_RUN: backup roundtrip OK; no IP settings changed");
            return;
        }
        try {
            Files.createFile(PROBE);
            setting("put");
            check(HTTPS.equals(setting("get")), "network probe setting rejected");
            setIp(c, planned, gateway.getHostAddress(), true);
            System.out.println("TEMPORARY_IP_CONFIGURED");
            for (int n = 0; n < 68 && !Files.exists(Paths.get("stop")); n++) Thread.sleep(1000);
        } finally {
            restore();
        }
    }

    public static void main(String[] args) {
        try {
            Looper.prepareMainLooper();
            Class<?> at = Class.forName("android.app.ActivityThread");
            Object thread = at.getMethod("systemMain").invoke(null);
            Context sys = (Context) at.getMethod("getSystemContext").invoke(thread);
            context = sys.createPackageContext("com.android.shell", 0);
            fixContextPackage(context, "com.android.shell");
            wifi = context.getSystemService(WifiManager.class);
            if (args.length == 1 && "check".equals(args[0])) preflight();
            else if (args.length == 1 && "restore".equals(args[0])) restore();
            else if (args.length == 3 && ("run".equals(args[0]) || "dry".equals(args[0])))
                trial(args[1], args[2], "dry".equals(args[0]));
            else throw new IllegalArgumentException("Bad mode");
            System.exit(0);
        } catch (Throwable t) {
            for (int i = 0; i < 4; i++) {
                System.err.println(t.getClass().getSimpleName());
                if (t.getMessage() != null) System.err.println(t.getMessage());
                for (StackTraceElement e : t.getStackTrace()) {
                    if (e.getClassName().equals("WifiTrial")) System.err.println(e);
                }
                if (t.getCause() == null) break;
                t = t.getCause();
            }
            System.exit(1);
        }
    }
}
