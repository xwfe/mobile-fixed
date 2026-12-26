#!/usr/bin/env python3
"""
Idempotent source patcher for ryfineZ/carrier-ims-for-pixel (Carrier IMS / TurboIMS).
Adds Mainland China + Overseas Dual-SIM (e.g. China 5G SIM + UK VOXI eSIM) enhancements:
  1. Roaming Airplane Mode VoWiFi QNS unlock switch (qns.block_iwlan_in_international_roaming_without_wwan_bool=false)
  2. All-null ITelephony.setCarrierTestOverride clearing so real SIM IMSI/ICCID/GID1 are never wiped to ""
  3. Smart one-time null-safe CarrierId bounce (23410 -> null) for foreign/roaming SIMs so QNS reloads loadQnsConfigurations() without dropping domestic 460 5G data
  4. Background Boot Auto-Reapplier (BootAutoReapplier): listens for Shevery/Shizuku binder on boot via Application.onCreate() and silently restores saved dual-SIM configs once per boot
  5. Quick Settings 1-Tap Tile (RoamingVoWiFiTileService + AirplaneWfcController): toggles Airplane Mode + Wi-Fi + QNS unlock + CN 204 heal + IMS reset for instant VoWiFi calling, and 1-tap return to Dual-SIM cellular standby
  6. Mainland China NTP Time Sync Fix (ntp.aliyun.com) in Extra Tools alongside Captive Portal Fix
  7. Indoor & Dual-SIM IMS registration stability (two-phase non-destructive registerIms avoiding 0ms resetIms collision,
     explicit true/false CarrierConfig bundle writes so VoNR can be cleanly disabled indoors, ProvisioningManager + ImsMmTelManager
     sync, live 5s foreground IMS status auto-refresh, and roaming non-airplane guidance)
  8. Optional variant switching (--set-variant coexist | replace)
"""
import argparse
import re
from pathlib import Path


def must_replace(text: str, old: str, new: str, label: str) -> str:
    if new in text:
        return text
    if old not in text:
        raise RuntimeError(f"[{label}] anchor not found in upstream file; upstream structure may have changed")
    return text.replace(old, new, 1)


def write_new_files(repo: Path) -> None:
    # 1. Crisp 24dp monochrome vector icon for Quick Settings Tile (Wi-Fi waves + handset)
    icon_xml = """<?xml version="1.0" encoding="utf-8"?>
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <path
        android:fillColor="#FFFFFFFF"
        android:pathData="M16.5,3C13.6,3 11.05,4.18 9.25,6.06L10.67,7.48C12.11,5.96 14.19,5 16.5,5C18.81,5 20.89,5.96 22.33,7.48L23.75,6.06C21.95,4.18 19.4,3 16.5,3ZM16.5,7C14.74,7 13.15,7.72 12.01,8.88L13.43,10.3C14.21,9.5 15.3,9 16.5,9C17.7,9 18.79,9.5 19.57,10.3L20.99,8.88C19.85,7.72 18.26,7 16.5,7ZM16.5,11C15.4,11 14.45,11.45 13.78,12.17L16.5,14.9L19.22,12.17C18.55,11.45 17.6,11 16.5,11ZM6.54,5C6.6,5.89 6.75,6.76 6.99,7.59L5.79,8.79C5.38,7.59 5.12,6.32 5.03,5H6.54ZM16.4,17.02C17.25,17.26 18.12,17.41 19,17.47V18.96C17.68,18.87 16.41,18.61 15.2,18.21L16.4,17.02ZM7.5,3H4C3.45,3 3,3.45 3,4C3,13.39 10.61,21 20,21C20.55,21 21,20.55 21,20V16.51C21,15.96 20.55,15.51 20,15.51C18.76,15.51 17.55,15.31 16.43,14.94C16.08,14.82 15.69,14.9 15.41,15.18L13.21,17.38C10.38,15.93 8.06,13.62 6.62,10.79L8.82,8.59C9.1,8.31 9.18,7.92 9.07,7.57C8.7,6.45 8.5,5.25 8.5,4C8.5,3.45 8.05,3 7.5,3Z" />
</vector>
"""
    (repo / "app/src/main/res/drawable/ic_qs_roaming_vowifi.xml").write_text(icon_xml, encoding="utf-8")

    # 2. Privileged AirplaneWfcController Instrumentation
    airplane_ctrl = """package io.github.vvb2060.ims.privileged

import android.app.Activity
import android.app.IActivityManager
import android.app.Instrumentation
import android.content.Context
import android.net.ConnectivityManager
import android.net.wifi.WifiManager
import android.os.Bundle
import android.os.ServiceManager
import android.provider.Settings
import android.system.Os
import android.util.Log
import rikka.shizuku.ShizukuBinderWrapper

class AirplaneWfcController : Instrumentation() {
    companion object {
        private const val TAG = "AirplaneWfcController"
        const val BUNDLE_ENABLE = "enable"
        const val BUNDLE_RESULT = "result"
        const val BUNDLE_RESULT_MSG = "result_msg"
        const val BUNDLE_AIRPLANE_ON = "airplane_on"
        const val BUNDLE_WIFI_ENABLED = "wifi_enabled"
    }

    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        val result = Bundle()
        if (!waitForShizukuBinderReady()) {
            result.putBoolean(BUNDLE_RESULT, false)
            result.putString(BUNDLE_RESULT_MSG, "shizuku binder is not ready")
            finish(Activity.RESULT_OK, result)
            return
        }
        val enable = arguments?.getBoolean(BUNDLE_ENABLE, true) ?: true
        val binder = ServiceManager.getService(Context.ACTIVITY_SERVICE)
        val am = IActivityManager.Stub.asInterface(ShizukuBinderWrapper(binder))
        var delegated = false
        try {
            am.startDelegateShellPermissionIdentity(Os.getuid(), null)
            delegated = true
            val resolver = context.contentResolver
            val cm = context.getSystemService(ConnectivityManager::class.java)
                ?: throw IllegalStateException("ConnectivityManager unavailable")
            val wm = context.getSystemService(WifiManager::class.java)

            val currentAirplane = Settings.Global.getInt(resolver, Settings.Global.AIRPLANE_MODE_ON, 0) == 1
            if (currentAirplane != enable) {
                Log.i(TAG, "setAirplaneMode($enable)")
                cm.javaClass
                    .getMethod("setAirplaneMode", Boolean::class.javaPrimitiveType)
                    .invoke(cm, enable)
                var waited = 0
                while (waited < 1500) {
                    val nowOn = Settings.Global.getInt(resolver, Settings.Global.AIRPLANE_MODE_ON, 0) == 1
                    if (nowOn == enable) break
                    Thread.sleep(100)
                    waited += 100
                }
            }

            if (enable && wm != null) {
                // Ensure Wi-Fi stays enabled or re-enables immediately after Airplane Mode broadcast settles
                Thread.sleep(450)
                @Suppress("DEPRECATION")
                if (!wm.isWifiEnabled) {
                    Log.i(TAG, "Re-enabling Wi-Fi in Airplane Mode (pass 1)")
                    wm.setWifiEnabled(true)
                }
                Thread.sleep(450)
                @Suppress("DEPRECATION")
                if (!wm.isWifiEnabled) {
                    Log.i(TAG, "Re-enabling Wi-Fi in Airplane Mode (pass 2)")
                    wm.setWifiEnabled(true)
                }
            }

            val finalAirplane = Settings.Global.getInt(resolver, Settings.Global.AIRPLANE_MODE_ON, 0) == 1
            result.putBoolean(BUNDLE_AIRPLANE_ON, finalAirplane)
            result.putBoolean(BUNDLE_WIFI_ENABLED, wm?.isWifiEnabled ?: false)
            result.putBoolean(BUNDLE_RESULT, finalAirplane == enable)
            if (finalAirplane != enable) {
                result.putString(BUNDLE_RESULT_MSG, "airplane state did not change to $enable")
            }
        } catch (t: Throwable) {
            Log.e(TAG, "toggle airplane VoWiFi mode failed", t)
            result.putBoolean(BUNDLE_RESULT, false)
            result.putString(BUNDLE_RESULT_MSG, t.message ?: t.javaClass.simpleName)
        } finally {
            if (delegated) {
                runCatching { am.stopDelegateShellPermissionIdentityCompat() }
                    .onFailure { Log.w(TAG, "stop delegate shell identity failed", it) }
            }
        }
        finish(Activity.RESULT_OK, result)
    }
}
"""
    (repo / "app/src/main/java/io/github/vvb2060/ims/privileged/AirplaneWfcController.kt").write_text(
        airplane_ctrl, encoding="utf-8"
    )

    # 3. BootAutoReapplier & Dual-SIM China Helper
    boot_reapplier = """package io.github.vvb2060.ims

import android.app.Application
import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Bundle
import android.provider.Settings
import android.util.Log
import androidx.core.content.edit
import io.github.vvb2060.ims.model.Feature
import io.github.vvb2060.ims.model.FeatureValue
import io.github.vvb2060.ims.model.FeatureValueType
import io.github.vvb2060.ims.model.SimSelection
import io.github.vvb2060.ims.model.SupportRules
import io.github.vvb2060.ims.privileged.ImsModifier
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import rikka.shizuku.Shizuku

object BootAutoReapplier {
    private const val TAG = "BootAutoReapplier"
    private const val RUNTIME_PREFS = "runtime_state"
    private const val COUNTRY_MCC_PREF_KEY = "__country_mcc_override__"
    private const val TIKTOK_RANDOM_ISO_PREF_KEY = "__tiktok_random_iso__"
    private const val KEY_LAST_BOOT_COUNT = "last_boot_count"
    private const val KEY_AUTO_REAPPLY_ENABLED = "auto_reapply_on_boot"
    private const val KEY_APPLIED_BOOT_TOKEN = "auto_reapply_boot_token"
    private const val KEY_LAST_SUMMARY = "auto_reapply_last_summary"

    private val installed = AtomicBoolean(false)
    private val restoreMutex = Mutex()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    data class RestoreSummary(
        val attempted: Int,
        val success: Int,
        val failed: Int,
        val skippedAlreadyApplied: Boolean = false,
    )

    fun install(application: Application) {
        if (!installed.compareAndSet(false, true)) return
        Shizuku.addBinderReceivedListenerSticky {
            if (isAutoReapplyEnabled(application)) {
                scope.launch {
                    triggerIfNeeded(
                        context = application,
                        source = "shizuku_binder",
                        force = false,
                        initialDelayMs = 1_500L,
                    )
                }
            }
        }
        Shizuku.addRequestPermissionResultListener { _, grantResult ->
            if (grantResult == PackageManager.PERMISSION_GRANTED && isAutoReapplyEnabled(application)) {
                scope.launch {
                    triggerIfNeeded(
                        context = application,
                        source = "shizuku_permission",
                        force = false,
                        initialDelayMs = 500L,
                    )
                }
            }
        }
    }

    fun isAutoReapplyEnabled(context: Context): Boolean {
        return context.getSharedPreferences(RUNTIME_PREFS, Context.MODE_PRIVATE)
            .getBoolean(KEY_AUTO_REAPPLY_ENABLED, true)
    }

    fun setAutoReapplyEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences(RUNTIME_PREFS, Context.MODE_PRIVATE).edit {
            putBoolean(KEY_AUTO_REAPPLY_ENABLED, enabled)
        }
    }

    fun getLastSummary(context: Context): String {
        return context.getSharedPreferences(RUNTIME_PREFS, Context.MODE_PRIVATE)
            .getString(KEY_LAST_SUMMARY, "")
            .orEmpty()
    }

    fun markCurrentBootApplied(context: Context, summary: String? = null) {
        val prefs = context.getSharedPreferences(RUNTIME_PREFS, Context.MODE_PRIVATE)
        val bootToken = resolveBootToken(context)
        val bootCount = readBootCount(context)
        prefs.edit {
            if (bootToken.isNotBlank()) {
                putString(KEY_APPLIED_BOOT_TOKEN, bootToken)
            }
            if (bootCount >= 0) {
                putInt(KEY_LAST_BOOT_COUNT, bootCount)
            }
            if (!summary.isNullOrBlank()) {
                putString(KEY_LAST_SUMMARY, summary)
            }
        }
    }

    fun isChinaDomesticSim(mccRaw: String, iccIdRaw: String): Boolean {
        if (iccIdRaw.trim().startsWith("8986")) return true
        val mcc = mccRaw.filter { it.isDigit() }.take(3)
        return mcc == "460"
    }

    fun selectTargetRoamingSim(sims: List<SimSelection>): SimSelection? {
        val realSims = sims.filter { it.subId >= 0 }
        if (realSims.isEmpty()) return null
        return realSims.firstOrNull { !isChinaDomesticSim(it.mcc, it.iccId) }
            ?: realSims.first()
    }

    fun shouldAdviseAirplaneForRoamingRegister(
        sim: SimSelection?,
        airplaneModeOn: Boolean,
        hasDomesticChinaSim: Boolean,
        isNetworkRoaming: Boolean,
    ): Boolean {
        if (sim == null || sim.subId < 0 || airplaneModeOn) return false
        if (isChinaDomesticSim(sim.mcc, sim.iccId)) return false
        return isNetworkRoaming || hasDomesticChinaSim
    }

    fun sanitizeApnTypeForCarrier(mccRaw: String, apnRaw: String, requestedType: String): String {
        val mcc = mccRaw.filter { it.isDigit() }.take(3)
        val apn = apnRaw.trim().lowercase(Locale.US)
        if (mcc == "460" && apn != "ims") {
            val parts = requestedType.split(",")
                .map { it.trim() }
                .filter { it.isNotBlank() && !it.equals("ims", ignoreCase = true) }
            return if (parts.isEmpty()) "default,supl,hipri,fota,cbs" else parts.joinToString(",")
        }
        return requestedType.trim().ifBlank { "default,supl,ims" }
    }

    suspend fun triggerIfNeeded(
        context: Context,
        source: String,
        force: Boolean = false,
        initialDelayMs: Long = 0L,
    ): RestoreSummary = restoreMutex.withLock {
        val appCtx = context.applicationContext
        if (!force && !isAutoReapplyEnabled(appCtx)) {
            return RestoreSummary(0, 0, 0, skippedAlreadyApplied = true)
        }
        val shizukuReady = Shizuku.pingBinder() &&
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED
        if (!shizukuReady) {
            return RestoreSummary(0, 0, 0)
        }

        val prefs = appCtx.getSharedPreferences(RUNTIME_PREFS, Context.MODE_PRIVATE)
        val bootToken = resolveBootToken(appCtx)
        if (!force && bootToken.isNotBlank() && prefs.getString(KEY_APPLIED_BOOT_TOKEN, "") == bootToken) {
            return RestoreSummary(0, 0, 0, skippedAlreadyApplied = true)
        }

        if (!force && initialDelayMs > 0L) {
            delay(initialDelayMs)
        }

        val expectedSavedCount = countSavedPositiveSimConfigs(appCtx)
        var sims: List<SimSelection> = emptyList()
        val maxAttempts = if (force) 2 else 6
        for (attempt in 0 until maxAttempts) {
            sims = ShizukuProvider.readSimInfoList(appCtx).filter { it.subId >= 0 }
            val enoughSims = sims.isNotEmpty() &&
                (expectedSavedCount <= 1 || sims.size >= expectedSavedCount || attempt >= 3)
            if (enoughSims) break
            if (attempt < maxAttempts - 1) {
                delay(1_500L)
            }
        }
        if (sims.isEmpty()) {
            Log.w(TAG, "triggerIfNeeded($source): no active SIMs detected yet")
            return RestoreSummary(0, 0, 0)
        }

        var attempted = 0
        var success = 0
        var failed = 0
        for (sim in sims) {
            val savedConfig = loadSavedFeatureMap(appCtx, sim.subId) ?: continue
            attempted++
            val savedMcc = loadSavedCountryMcc(appCtx, sim.subId)
            val err = applyFeatureMapToSim(appCtx, sim, savedConfig, savedMcc)
            if (err == null) {
                success++
            } else {
                failed++
                Log.w(TAG, "auto-restore($source) failed for subId=${sim.subId}: $err")
            }
        }

        val stamp = SimpleDateFormat("MM-dd HH:mm:ss", Locale.getDefault()).format(Date())
        if (attempted == 0) {
            markCurrentBootApplied(appCtx)
        } else if (failed == 0) {
            markCurrentBootApplied(appCtx, "$stamp · 已恢复 $success/$attempted 张 SIM")
            Log.i(TAG, "auto-restore($source) completed: $success/$attempted SIMs")
        } else {
            prefs.edit {
                putString(KEY_LAST_SUMMARY, "$stamp · 成功 $success / 失败 $failed")
            }
        }
        return RestoreSummary(attempted, success, failed)
    }

    suspend fun ensureRoamingVoWiFiUnlocked(context: Context, sim: SimSelection): String? {
        val appCtx = context.applicationContext
        val current = ShizukuProvider.readCarrierConfig(
            appCtx,
            sim.subId,
            arrayOf(ImsModifier.KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN)
        )
        val alreadyUnblocked = current != null &&
            current.containsKey(ImsModifier.KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN) &&
            !current.getBoolean(ImsModifier.KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)
        if (alreadyUnblocked) {
            return null
        }

        val existingSaved = loadSavedFeatureMap(appCtx, sim.subId)
        val mapToApply = LinkedHashMap<Feature, FeatureValue>().apply {
            Feature.entries.forEach { feature ->
                put(
                    feature,
                    existingSaved?.get(feature) ?: FeatureValue(feature.defaultValue, feature.valueType)
                )
            }
            put(Feature.VOWIFI, FeatureValue(true, FeatureValueType.BOOLEAN))
            put(Feature.VOWIFI_ROAMING_AIRPLANE, FeatureValue(true, FeatureValueType.BOOLEAN))
        }
        val savedMcc = loadSavedCountryMcc(appCtx, sim.subId)
        val err = applyFeatureMapToSim(appCtx, sim, mapToApply, savedMcc)
        if (err == null && existingSaved == null) {
            saveFeatureMapIfAbsent(appCtx, sim.subId, mapToApply)
        }
        return err
    }

    private suspend fun applyFeatureMapToSim(
        context: Context,
        sim: SimSelection,
        map: Map<Feature, FeatureValue>,
        countryMccOverride: String?,
    ): String? {
        val enableTikTokFix = (map[Feature.TIKTOK_NETWORK_FIX]?.data as? Boolean) == true
        val countryISO = resolveCountryIsoOverride(context, sim, enableTikTokFix)
        val countryMcc = countryMccOverride
            ?.let { SupportRules.normalizeMcc(it) }
            ?.takeIf { it.length == 3 }
        val flags = context.applicationInfo.flags
        val canUsePersistent = (flags and ApplicationInfo.FLAG_SYSTEM) != 0 ||
            (flags and ApplicationInfo.FLAG_UPDATED_SYSTEM_APP) != 0

        val bundle = ImsModifier.buildBundle(
            carrierName = null,
            countryISO = countryISO,
            countryMcc = countryMcc,
            countryMncHint = sim.mnc,
            enableVoLTE = (map[Feature.VOLTE]?.data ?: true) as Boolean,
            enableVoWiFi = (map[Feature.VOWIFI]?.data ?: true) as Boolean,
            enableVT = (map[Feature.VT]?.data ?: true) as Boolean,
            enableVoNR = (map[Feature.VONR]?.data ?: true) as Boolean,
            enableCrossSIM = (map[Feature.CROSS_SIM]?.data ?: true) as Boolean,
            enableUT = (map[Feature.UT]?.data ?: true) as Boolean,
            enable5GNR = (map[Feature.FIVE_G_NR]?.data ?: true) as Boolean,
            enable5GThreshold = (map[Feature.FIVE_G_THRESHOLDS]?.data ?: true) as Boolean,
            enable5GPlusIcon = (map[Feature.FIVE_G_PLUS_ICON]?.data ?: true) as Boolean,
            enableShow4GForLTE = (map[Feature.SHOW_4G_FOR_LTE]?.data ?: false) as Boolean,
            enableVoWiFiRoamingAirplane = (map[Feature.VOWIFI_ROAMING_AIRPLANE]?.data ?: true) as Boolean,
        )
        bundle.putInt(ImsModifier.BUNDLE_SELECT_SIM_ID, sim.subId)
        bundle.putBoolean(ImsModifier.BUNDLE_PREFER_PERSISTENT, canUsePersistent)
        return ShizukuProvider.overrideImsConfig(context, bundle)
    }

    private fun loadSavedFeatureMap(context: Context, subId: Int): Map<Feature, FeatureValue>? {
        val directPrefs = context.getSharedPreferences("sim_config_$subId", Context.MODE_PRIVATE)
        val prefs = if (directPrefs.all.isNotEmpty()) {
            directPrefs
        } else {
            val allSimPrefs = context.getSharedPreferences("sim_config_-1", Context.MODE_PRIVATE)
            if (allSimPrefs.all.isNotEmpty()) allSimPrefs else return null
        }
        val map = linkedMapOf<Feature, FeatureValue>()
        Feature.entries.forEach { feature ->
            if (prefs.contains(feature.name)) {
                when (feature.valueType) {
                    FeatureValueType.BOOLEAN -> {
                        map[feature] = FeatureValue(
                            prefs.getBoolean(feature.name, feature.defaultValue as Boolean),
                            feature.valueType
                        )
                    }
                    FeatureValueType.STRING -> {
                        map[feature] = FeatureValue(
                            prefs.getString(feature.name, feature.defaultValue as String).orEmpty(),
                            feature.valueType
                        )
                    }
                }
            } else {
                map[feature] = FeatureValue(feature.defaultValue, feature.valueType)
            }
        }
        return map
    }

    private fun saveFeatureMapIfAbsent(
        context: Context,
        subId: Int,
        map: Map<Feature, FeatureValue>,
    ) {
        val prefs = context.getSharedPreferences("sim_config_$subId", Context.MODE_PRIVATE)
        if (prefs.all.isNotEmpty()) return
        prefs.edit {
            map.forEach { (feature, value) ->
                when (value.valueType) {
                    FeatureValueType.BOOLEAN -> putBoolean(feature.name, value.data as Boolean)
                    FeatureValueType.STRING -> putString(feature.name, value.data as String)
                }
            }
        }
    }

    private fun loadSavedCountryMcc(context: Context, subId: Int): String {
        val direct = context.getSharedPreferences("sim_config_$subId", Context.MODE_PRIVATE)
            .getString(COUNTRY_MCC_PREF_KEY, "")
            .orEmpty()
        if (direct.isNotBlank()) return direct
        return context.getSharedPreferences("sim_config_-1", Context.MODE_PRIVATE)
            .getString(COUNTRY_MCC_PREF_KEY, "")
            .orEmpty()
    }

    private fun resolveCountryIsoOverride(
        context: Context,
        sim: SimSelection,
        enableTikTokFix: Boolean,
    ): String? {
        val mcc = sim.mcc.filter { it.isDigit() }.take(3)
        val fallbackIso = sim.countryIso.trim().lowercase(Locale.US).filter { it.isLetterOrDigit() }.take(8)
        val mccInt = mcc.toIntOrNull()
        val homeIso = when {
            mcc.isBlank() -> fallbackIso
            mcc == "460" -> "cn"
            mcc == "454" -> "hk"
            mcc == "466" -> "tw"
            mccInt != null && mccInt in 310..316 -> "us"
            mccInt != null && mccInt in 440..441 -> "jp"
            mccInt != null && mccInt in 234..235 -> "gb"
            mcc == "450" -> "kr"
            mcc == "525" -> "sg"
            else -> fallbackIso
        }.ifBlank { null }

        if (!enableTikTokFix || !isChinaDomesticSim(sim.mcc, sim.iccId)) {
            return homeIso
        }
        val prefs = context.getSharedPreferences("sim_config_${sim.subId}", Context.MODE_PRIVATE)
        val existing = prefs.getString(TIKTOK_RANDOM_ISO_PREF_KEY, "").orEmpty().filter { it.isDigit() }
        if (existing.length == 3) return existing
        val generated = (1..999).random().toString().padStart(3, '0')
        prefs.edit { putString(TIKTOK_RANDOM_ISO_PREF_KEY, generated) }
        return generated
    }

    private fun countSavedPositiveSimConfigs(context: Context): Int {
        val prefsDir = File(context.applicationInfo.dataDir, "shared_prefs")
        val files = prefsDir.listFiles() ?: return 0
        return files.count { file ->
            val name = file.name
            if (!name.startsWith("sim_config_") || !name.endsWith(".xml")) {
                false
            } else {
                val idPart = name.removePrefix("sim_config_").removeSuffix(".xml")
                val id = idPart.toIntOrNull()
                id != null && id >= 0 && file.length() > 80L
            }
        }
    }

    private fun readBootCount(context: Context): Int {
        return runCatching {
            Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, -1)
        }.getOrDefault(-1)
    }

    private fun resolveBootToken(context: Context): String {
        val kernelBootId = runCatching {
            File("/proc/sys/kernel/random/boot_id").readText().trim()
        }.getOrDefault("")
        if (kernelBootId.isNotBlank()) {
            return "id:$kernelBootId"
        }
        val bootCount = readBootCount(context)
        return if (bootCount >= 0) "count:$bootCount" else ""
    }
}
"""
    (repo / "app/src/main/java/io/github/vvb2060/ims/BootAutoReapplier.kt").write_text(
        boot_reapplier, encoding="utf-8"
    )

    # 4. ChinaDualSimCards UI Components (Auto-Restore on Boot + Domestic NTP Server Fix)
    china_cards = """package io.github.vvb2060.ims.ui

import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.vvb2060.ims.BootAutoReapplier
import io.github.vvb2060.ims.R
import io.github.vvb2060.ims.ShizukuProvider
import io.github.vvb2060.ims.model.ShizukuStatus
import io.github.vvb2060.ims.privileged.CaptivePortalFixer
import kotlinx.coroutines.launch

@Composable
fun ChinaDualSimExtraCards(
    shizukuStatus: ShizukuStatus,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val isReady = shizukuStatus == ShizukuStatus.READY

    var autoRestoreEnabled by remember {
        mutableStateOf(BootAutoReapplier.isAutoReapplyEnabled(context))
    }
    var lastAutoSummary by remember {
        mutableStateOf(BootAutoReapplier.getLastSummary(context))
    }
    var runningManualReapply by remember { mutableStateOf(false) }

    var checkingNtp by remember { mutableStateOf(false) }
    var applyingNtp by remember { mutableStateOf(false) }
    var ntpConfig by remember { mutableStateOf<ShizukuProvider.NtpServerConfig?>(null) }

    LaunchedEffect(shizukuStatus) {
        lastAutoSummary = BootAutoReapplier.getLastSummary(context)
        if (shizukuStatus == ShizukuStatus.READY) {
            checkingNtp = true
            ntpConfig = ShizukuProvider.queryNtpServerConfig(context)
            checkingNtp = false
        } else {
            checkingNtp = false
            ntpConfig = null
        }
    }

    // Card 1: Boot Auto-Reapply with Shevery / Shizuku
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .padding(bottom = 16.dp),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = stringResource(R.string.boot_auto_restore_title),
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                        color = MaterialTheme.colorScheme.primary,
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = stringResource(R.string.boot_auto_restore_desc),
                        fontSize = 12.sp,
                        color = MaterialTheme.colorScheme.outline,
                    )
                }
                Switch(
                    checked = autoRestoreEnabled,
                    onCheckedChange = { checked ->
                        autoRestoreEnabled = checked
                        BootAutoReapplier.setAutoReapplyEnabled(context, checked)
                    },
                )
            }
            Spacer(modifier = Modifier.height(10.dp))
            OutlinedButton(
                onClick = {
                    if (runningManualReapply || !isReady) return@OutlinedButton
                    scope.launch {
                        runningManualReapply = true
                        val summary = BootAutoReapplier.triggerIfNeeded(
                            context = context,
                            source = "manual_button",
                            force = true,
                        )
                        lastAutoSummary = BootAutoReapplier.getLastSummary(context)
                        runningManualReapply = false
                        val msg = if (summary.attempted == 0) {
                            context.getString(R.string.boot_auto_restore_no_saved)
                        } else if (summary.failed == 0) {
                            context.getString(R.string.boot_auto_restore_manual_ok, summary.success)
                        } else {
                            context.getString(
                                R.string.boot_auto_restore_manual_partial,
                                summary.success,
                                summary.failed
                            )
                        }
                        Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                    }
                },
                enabled = isReady && !runningManualReapply,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(42.dp),
            ) {
                Text(
                    text = stringResource(
                        if (runningManualReapply) {
                            R.string.boot_auto_restore_running
                        } else {
                            R.string.boot_auto_restore_run_now
                        }
                    )
                )
            }
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = if (lastAutoSummary.isNotBlank()) {
                    stringResource(R.string.boot_auto_restore_last_record, lastAutoSummary)
                } else {
                    stringResource(R.string.boot_auto_restore_waiting)
                },
                fontSize = 11.sp,
                color = MaterialTheme.colorScheme.outline,
            )
        }
    }

    // Card 2: Mainland China NTP Server Fix (ntp.aliyun.com)
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .padding(bottom = 16.dp),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Text(
                text = stringResource(R.string.ntp_fix_title),
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold,
                color = MaterialTheme.colorScheme.primary,
            )
            Spacer(modifier = Modifier.height(8.dp))
            Text(
                text = stringResource(R.string.ntp_fix_desc),
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.outline,
            )
            Spacer(modifier = Modifier.height(10.dp))
            val isOverridden = ntpConfig?.isOverridden == true
            val currentServerLabel = if (isOverridden) {
                ntpConfig?.server.orEmpty()
            } else {
                stringResource(R.string.ntp_fix_default_server)
            }
            Button(
                onClick = {
                    if (applyingNtp || !isReady) return@Button
                    scope.launch {
                        applyingNtp = true
                        val restoring = isOverridden
                        val err = if (restoring) {
                            ShizukuProvider.restoreDefaultNtpServer(context)
                        } else {
                            ShizukuProvider.applyCnNtpServer(context)
                        }
                        applyingNtp = false
                        if (err == null) {
                            Toast.makeText(
                                context,
                                if (restoring) {
                                    context.getString(R.string.ntp_restore_success)
                                } else {
                                    context.getString(R.string.ntp_fix_success, CaptivePortalFixer.CN_NTP_SERVER)
                                },
                                Toast.LENGTH_SHORT
                            ).show()
                        } else {
                            Toast.makeText(
                                context,
                                context.getString(R.string.ntp_fix_failed, err),
                                Toast.LENGTH_LONG
                            ).show()
                        }
                        checkingNtp = true
                        ntpConfig = ShizukuProvider.queryNtpServerConfig(context)
                        checkingNtp = false
                    }
                },
                enabled = isReady && !applyingNtp && !checkingNtp,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(44.dp),
            ) {
                Text(
                    text = stringResource(
                        when {
                            applyingNtp && isOverridden -> R.string.ntp_restore_running
                            applyingNtp -> R.string.ntp_fix_running
                            checkingNtp -> R.string.captive_portal_fix_checking
                            isOverridden -> R.string.ntp_restore_action
                            else -> R.string.ntp_fix_action
                        }
                    )
                )
            }
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = stringResource(R.string.ntp_fix_current_server, currentServerLabel),
                fontSize = 11.sp,
                color = MaterialTheme.colorScheme.outline,
            )
        }
    }
}
"""
    (repo / "app/src/main/java/io/github/vvb2060/ims/ui/ChinaDualSimCards.kt").write_text(
        china_cards, encoding="utf-8"
    )

    # 5. Unit tests for Mainland China + Overseas Roaming Dual-SIM selection rules
    unit_test = """package io.github.vvb2060.ims

import io.github.vvb2060.ims.model.SimSelection
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class DualSimChinaHelperTest {
    @Test
    fun identifiesChinaMainlandSimByMccOrIccid() {
        assertTrue(BootAutoReapplier.isChinaDomesticSim("460", "898601234567890"))
        assertTrue(BootAutoReapplier.isChinaDomesticSim("460", ""))
        assertTrue(BootAutoReapplier.isChinaDomesticSim("", "898603999"))
        assertFalse(BootAutoReapplier.isChinaDomesticSim("234", "894410001234567"))
        assertFalse(BootAutoReapplier.isChinaDomesticSim("454", "898520001234567"))
    }

    @Test
    fun selectsOverseasSimFirstForRoamingVoWiFiTile() {
        val chinaSim = SimSelection(
            subId = 1,
            displayName = "China Unicom",
            carrierName = "CHN-UNICOM",
            simSlotIndex = 0,
            countryIso = "cn",
            mcc = "460",
            mnc = "01",
            iccId = "8986012345",
        )
        val voxiSim = SimSelection(
            subId = 2,
            displayName = "VOXI",
            carrierName = "Vodafone UK",
            simSlotIndex = 1,
            countryIso = "gb",
            mcc = "234",
            mnc = "15",
            iccId = "8944109876",
        )
        val allSimPlaceholder = SimSelection(
            subId = -1,
            displayName = "",
            carrierName = "",
            simSlotIndex = -1,
            showTitle = "All SIM",
        )

        val picked = BootAutoReapplier.selectTargetRoamingSim(
            listOf(chinaSim, voxiSim, allSimPlaceholder)
        )
        assertEquals(2, picked?.subId)
    }

    @Test
    fun fallsBackToSingleSimOrNullWhenOnlyPlaceholderExists() {
        val onlyDomestic = SimSelection(
            subId = 3,
            displayName = "CMCC",
            carrierName = "CMCC",
            simSlotIndex = 0,
            mcc = "460",
            mnc = "00",
        )
        assertEquals(3, BootAutoReapplier.selectTargetRoamingSim(listOf(onlyDomestic))?.subId)

        val placeholder = SimSelection(-1, "", "", -1, "All SIM")
        assertNull(BootAutoReapplier.selectTargetRoamingSim(listOf(placeholder)))
    }

    @Test
    fun advisesAirplaneModeOnlyForOverseasRoamingRegisterWithoutAirplane() {
        val chinaSim = SimSelection(
            subId = 1,
            displayName = "China Telecom",
            carrierName = "CT",
            simSlotIndex = 0,
            mcc = "460",
            mnc = "11",
            iccId = "89860312345",
        )
        val voxiSim = SimSelection(
            subId = 9,
            displayName = "VOXI",
            carrierName = "Vodafone UK",
            simSlotIndex = 1,
            mcc = "234",
            mnc = "15",
            iccId = "8944109876",
        )
        assertTrue(
            BootAutoReapplier.shouldAdviseAirplaneForRoamingRegister(
                sim = voxiSim,
                airplaneModeOn = false,
                hasDomesticChinaSim = true,
                isNetworkRoaming = false,
            )
        )
        assertFalse(
            BootAutoReapplier.shouldAdviseAirplaneForRoamingRegister(
                sim = voxiSim,
                airplaneModeOn = true,
                hasDomesticChinaSim = true,
                isNetworkRoaming = false,
            )
        )
        assertFalse(
            BootAutoReapplier.shouldAdviseAirplaneForRoamingRegister(
                sim = chinaSim,
                airplaneModeOn = false,
                hasDomesticChinaSim = true,
                isNetworkRoaming = false,
            )
        )
        assertFalse(
            BootAutoReapplier.shouldAdviseAirplaneForRoamingRegister(
                sim = voxiSim,
                airplaneModeOn = false,
                hasDomesticChinaSim = false,
                isNetworkRoaming = false,
            )
        )
    }

    @Test
    fun stripsImsFromChinaDomesticDataApnTypeToPreventImsBearerHijack() {
        assertEquals(
            "default,supl",
            BootAutoReapplier.sanitizeApnTypeForCarrier("460", "ctnet", "default,supl,ims")
        )
        assertEquals(
            "ims",
            BootAutoReapplier.sanitizeApnTypeForCarrier("460", "ims", "ims")
        )
        assertEquals(
            "default,supl,ims",
            BootAutoReapplier.sanitizeApnTypeForCarrier("234", "wap.vodafone.co.uk", "default,supl,ims")
        )
    }
}
"""
    (repo / "app/src/test/java/io/github/vvb2060/ims/DualSimChinaHelperTest.kt").write_text(
        unit_test, encoding="utf-8"
    )


def patch_manifest_and_proguard(repo: Path) -> None:
    manifest_path = repo / "app/src/main/AndroidManifest.xml"
    m = manifest_path.read_text(encoding="utf-8")
    m = must_replace(
        m,
        '<uses-permission android:name="android.permission.INTERNET" />',
        '<uses-permission android:name="android.permission.INTERNET" />\n'
        '    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />\n'
        '    <uses-permission android:name="android.permission.ACCESS_WIFI_STATE" />',
        "AndroidManifest.permissions",
    )
    tile_anchor = """        <service
            android:name="io.github.vvb2060.ims.tiles.SIM2IMSStatusTileService"
            android:exported="true"
            android:label="@string/qs_status_tile_title_sim_2"
            android:icon="@mipmap/ic_launcher"
            android:permission="android.permission.BIND_QUICK_SETTINGS_TILE">
            <intent-filter>
                <action android:name="android.service.quicksettings.action.QS_TILE" />
            </intent-filter>
        </service>"""
    tile_addition = tile_anchor + """
        <service
            android:name="io.github.vvb2060.ims.tiles.RoamingVoWiFiTileService"
            android:exported="true"
            android:label="@string/qs_roaming_vowifi_tile_title"
            android:icon="@drawable/ic_qs_roaming_vowifi"
            android:permission="android.permission.BIND_QUICK_SETTINGS_TILE">
            <intent-filter>
                <action android:name="android.service.quicksettings.action.QS_TILE" />
            </intent-filter>
            <meta-data android:name="android.service.quicksettings.TOGGLEABLE_TILE" android:value="true" />
        </service>"""
    m = must_replace(m, tile_anchor, tile_addition, "AndroidManifest.tileService")

    instr_anchor = """    <instrumentation
        android:name="io.github.vvb2060.ims.privileged.ApnModifier"
        android:label="ApnModifier"
        android:targetPackage="${applicationId}" />"""
    instr_addition = instr_anchor + """
    <instrumentation
        android:name="io.github.vvb2060.ims.privileged.AirplaneWfcController"
        android:label="AirplaneWfcController"
        android:targetPackage="${applicationId}" />"""
    m = must_replace(m, instr_anchor, instr_addition, "AndroidManifest.instrumentation")
    manifest_path.write_text(m, encoding="utf-8")

    pg_path = repo / "app/proguard-rules.pro"
    pg = pg_path.read_text(encoding="utf-8")
    pg = must_replace(
        pg,
        "-keep public class * extends android.app.Service",
        "-keep public class * extends android.app.Service\n-keep public class * extends android.app.Instrumentation",
        "proguard.instrumentation",
    )
    pg_path.write_text(pg, encoding="utf-8")


def patch_application_kt(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/Application.kt"
    s = p.read_text(encoding="utf-8")
    s = must_replace(
        s,
        "UpdateApkCleanup.cleanupIfUpdated(this)",
        "UpdateApkCleanup.cleanupIfUpdated(this)\n        BootAutoReapplier.install(this)",
        "Application.onCreate",
    )
    p.write_text(s, encoding="utf-8")


def patch_feature_kt(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/model/Feature.kt"
    s = p.read_text(encoding="utf-8")
    anchor = """    VOWIFI(
        FeatureValueType.BOOLEAN,
        R.string.vowifi,
        R.string.vowifi_desc,
        true,
    ),"""
    addition = anchor + """
    VOWIFI_ROAMING_AIRPLANE(
        FeatureValueType.BOOLEAN,
        R.string.vowifi_roaming_airplane,
        R.string.vowifi_roaming_airplane_desc,
        true,
    ),"""
    p.write_text(must_replace(s, anchor, addition, "Feature.kt"), encoding="utf-8")


def patch_feature_mapper_kt(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/model/FeatureConfigMapper.kt"
    s = p.read_text(encoding="utf-8")
    s = must_replace(
        s,
        'private const val KEY_SIM_COUNTRY_ISO_OVERRIDE = "sim_country_iso_override_string"',
        'private const val KEY_SIM_COUNTRY_ISO_OVERRIDE = "sim_country_iso_override_string"\n'
        '    const val KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN = "qns.block_iwlan_in_international_roaming_without_wwan_bool"',
        "FeatureConfigMapper.const",
    )
    s = must_replace(
        s,
        "KEY_SIM_COUNTRY_ISO_OVERRIDE,",
        "KEY_SIM_COUNTRY_ISO_OVERRIDE,\n        KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN,",
        "FeatureConfigMapper.readKeys",
    )
    vowifi_anchor = """        map[Feature.VOWIFI] = FeatureValue(
            bundle.getBooleanOrDefault(
                CarrierConfigManager.KEY_CARRIER_WFC_IMS_AVAILABLE_BOOL,
                Feature.VOWIFI.defaultValue as Boolean
            ),
            FeatureValueType.BOOLEAN
        )"""
    vowifi_new = vowifi_anchor + """

        val qnsRoamingAirplaneAllowed = if (bundle.containsKey(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN)) {
            !bundle.getBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)
        } else {
            Feature.VOWIFI_ROAMING_AIRPLANE.defaultValue as Boolean
        }
        map[Feature.VOWIFI_ROAMING_AIRPLANE] = FeatureValue(
            qnsRoamingAirplaneAllowed,
            FeatureValueType.BOOLEAN
        )"""
    s = must_replace(s, vowifi_anchor, vowifi_new, "FeatureConfigMapper.fromBundle")
    p.write_text(s, encoding="utf-8")


def patch_captive_portal_and_shizuku_provider(repo: Path) -> None:
    cp_path = repo / "app/src/main/java/io/github/vvb2060/ims/privileged/CaptivePortalFixer.kt"
    cp = cp_path.read_text(encoding="utf-8")
    cp = must_replace(
        cp,
        'private const val ACTION_RESTORE_DEFAULT = "restore_default"',
        'private const val ACTION_RESTORE_DEFAULT = "restore_default"\n'
        '        private const val KEY_NTP_SERVER = "ntp_server"\n'
        '        private const val ACTION_APPLY_CN_NTP = "apply_cn_ntp"\n'
        '        private const val ACTION_QUERY_NTP = "query_ntp"\n'
        '        private const val ACTION_RESTORE_DEFAULT_NTP = "restore_default_ntp"',
        "CaptivePortalFixer.actions",
    )
    cp = must_replace(
        cp,
        'const val CN_HTTPS_URL = "https://www.google.cn/generate_204"',
        'const val CN_HTTPS_URL = "https://www.google.cn/generate_204"\n'
        '        const val CN_NTP_SERVER = "ntp.aliyun.com"',
        "CaptivePortalFixer.cnNtpConst",
    )
    cp = must_replace(
        cp,
        'const val BUNDLE_IS_OVERRIDDEN = "is_overridden"',
        'const val BUNDLE_IS_OVERRIDDEN = "is_overridden"\n'
        '        const val BUNDLE_NTP_SERVER = "ntp_server"\n'
        '        const val BUNDLE_IS_CN_NTP = "is_cn_ntp"\n'
        '        const val BUNDLE_IS_NTP_OVERRIDDEN = "is_ntp_overridden"',
        "CaptivePortalFixer.ntpBundles",
    )
    cp = must_replace(
        cp,
        "fun actionRestoreDefault(): String = ACTION_RESTORE_DEFAULT",
        "fun actionRestoreDefault(): String = ACTION_RESTORE_DEFAULT\n"
        "        fun actionApplyCnNtp(): String = ACTION_APPLY_CN_NTP\n"
        "        fun actionQueryNtp(): String = ACTION_QUERY_NTP\n"
        "        fun actionRestoreDefaultNtp(): String = ACTION_RESTORE_DEFAULT_NTP",
        "CaptivePortalFixer.actionFns",
    )
    query_anchor = """                ACTION_QUERY -> {
                    val currentHttp = Settings.Global.getString(resolver, KEY_CAPTIVE_PORTAL_HTTP_URL).orEmpty()
                    val currentHttps = Settings.Global.getString(resolver, KEY_CAPTIVE_PORTAL_HTTPS_URL).orEmpty()
                    fillUrlState(result, currentHttp, currentHttps)
                }"""
    ntp_branches = query_anchor + """

                ACTION_APPLY_CN_NTP -> {
                    val ok = Settings.Global.putString(resolver, KEY_NTP_SERVER, CN_NTP_SERVER)
                    val cur = Settings.Global.getString(resolver, KEY_NTP_SERVER).orEmpty()
                    fillNtpState(result, cur)
                    if (!ok || cur != CN_NTP_SERVER) {
                        throw IllegalStateException("verify ntp failed, ntp=$cur, put=$ok")
                    }
                }

                ACTION_RESTORE_DEFAULT_NTP -> {
                    val ok = Settings.Global.putString(resolver, KEY_NTP_SERVER, null)
                    val cur = Settings.Global.getString(resolver, KEY_NTP_SERVER).orEmpty()
                    fillNtpState(result, cur)
                    if (!ok || cur.isNotBlank()) {
                        throw IllegalStateException("restore ntp failed, ntp=$cur, put=$ok")
                    }
                }

                ACTION_QUERY_NTP -> {
                    val cur = Settings.Global.getString(resolver, KEY_NTP_SERVER).orEmpty()
                    fillNtpState(result, cur)
                }"""
    cp = must_replace(cp, query_anchor, ntp_branches, "CaptivePortalFixer.whenBranches")
    fill_anchor = """    private fun fillUrlState(result: Bundle, currentHttp: String, currentHttps: String) {
        result.putString(BUNDLE_HTTP_URL, currentHttp)
        result.putString(BUNDLE_HTTPS_URL, currentHttps)
        result.putBoolean(BUNDLE_IS_CN_URL, currentHttp == CN_HTTP_URL && currentHttps == CN_HTTPS_URL)
        result.putBoolean(BUNDLE_IS_OVERRIDDEN, currentHttp.isNotBlank() || currentHttps.isNotBlank())
    }"""
    fill_new = fill_anchor + """

    private fun fillNtpState(result: Bundle, currentNtp: String) {
        result.putString(BUNDLE_NTP_SERVER, currentNtp)
        result.putBoolean(BUNDLE_IS_CN_NTP, currentNtp == CN_NTP_SERVER)
        result.putBoolean(BUNDLE_IS_NTP_OVERRIDDEN, currentNtp.isNotBlank())
    }"""
    cp = must_replace(cp, fill_anchor, fill_new, "CaptivePortalFixer.fillNtpState")
    cp_path.write_text(cp, encoding="utf-8")

    sp_path = repo / "app/src/main/java/io/github/vvb2060/ims/ShizukuProvider.kt"
    sp = sp_path.read_text(encoding="utf-8")
    sp = must_replace(
        sp,
        "import io.github.vvb2060.ims.privileged.ApnModifier",
        "import io.github.vvb2060.ims.privileged.AirplaneWfcController\n"
        "import io.github.vvb2060.ims.privileged.ApnModifier",
        "ShizukuProvider.imports",
    )
    sp = must_replace(
        sp,
        "    companion object {",
        """    data class NtpServerConfig(
        val server: String,
        val isCnNtp: Boolean,
        val isOverridden: Boolean,
    )

    companion object {""",
        "ShizukuProvider.dataClasses",
    )
    restore_anchor = """        suspend fun restoreCaptivePortalDefaultUrls(context: Context): String? {
            val args = Bundle().apply {
                putString(CaptivePortalFixer.BUNDLE_ACTION, CaptivePortalFixer.actionRestoreDefault())
            }
            val result = startInstrumentation(context, CaptivePortalFixer::class.java, args, true)
            if (result == null) {
                return "failed with empty result"
            }
            return if (result.getBoolean(CaptivePortalFixer.BUNDLE_RESULT)) {
                null
            } else {
                result.getString(CaptivePortalFixer.BUNDLE_RESULT_MSG) ?: "unknown error"
            }
        }"""
    extra_methods = restore_anchor + """

        suspend fun queryNtpServerConfig(context: Context): NtpServerConfig? {
            val args = Bundle().apply {
                putString(CaptivePortalFixer.BUNDLE_ACTION, CaptivePortalFixer.actionQueryNtp())
            }
            val result = startInstrumentation(context, CaptivePortalFixer::class.java, args, true)
            if (result == null || !result.getBoolean(CaptivePortalFixer.BUNDLE_RESULT, false)) {
                return null
            }
            return NtpServerConfig(
                server = result.getString(CaptivePortalFixer.BUNDLE_NTP_SERVER).orEmpty(),
                isCnNtp = result.getBoolean(CaptivePortalFixer.BUNDLE_IS_CN_NTP, false),
                isOverridden = result.getBoolean(CaptivePortalFixer.BUNDLE_IS_NTP_OVERRIDDEN, false),
            )
        }

        suspend fun applyCnNtpServer(context: Context): String? {
            val args = Bundle().apply {
                putString(CaptivePortalFixer.BUNDLE_ACTION, CaptivePortalFixer.actionApplyCnNtp())
            }
            val result = startInstrumentation(context, CaptivePortalFixer::class.java, args, true)
                ?: return "failed with empty result"
            return if (result.getBoolean(CaptivePortalFixer.BUNDLE_RESULT)) {
                null
            } else {
                result.getString(CaptivePortalFixer.BUNDLE_RESULT_MSG) ?: "unknown error"
            }
        }

        suspend fun restoreDefaultNtpServer(context: Context): String? {
            val args = Bundle().apply {
                putString(CaptivePortalFixer.BUNDLE_ACTION, CaptivePortalFixer.actionRestoreDefaultNtp())
            }
            val result = startInstrumentation(context, CaptivePortalFixer::class.java, args, true)
                ?: return "failed with empty result"
            return if (result.getBoolean(CaptivePortalFixer.BUNDLE_RESULT)) {
                null
            } else {
                result.getString(CaptivePortalFixer.BUNDLE_RESULT_MSG) ?: "unknown error"
            }
        }

        suspend fun setAirplaneWfcMode(context: Context, enable: Boolean): String? {
            val args = Bundle().apply {
                putBoolean(AirplaneWfcController.BUNDLE_ENABLE, enable)
            }
            val result = startInstrumentation(context, AirplaneWfcController::class.java, args, true)
                ?: return "failed with empty result"
            return if (result.getBoolean(AirplaneWfcController.BUNDLE_RESULT)) {
                null
            } else {
                result.getString(AirplaneWfcController.BUNDLE_RESULT_MSG) ?: "unknown error"
            }
        }"""
    sp = must_replace(sp, restore_anchor, extra_methods, "ShizukuProvider.extraMethods")
    sp_path.write_text(sp, encoding="utf-8")


def patch_qs_tiles(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/tiles/QsTiles.kt"
    s = p.read_text(encoding="utf-8")
    if "class RoamingVoWiFiTileService" in s:
        return
    s = must_replace(
        s,
        "import android.os.Build",
        "import android.net.ConnectivityManager\n"
        "import android.net.NetworkCapabilities\n"
        "import android.os.Build\n"
        "import android.provider.Settings",
        "QsTiles.imports1",
    )
    s = must_replace(
        s,
        "import io.github.vvb2060.ims.ShizukuProvider",
        "import io.github.vvb2060.ims.BootAutoReapplier\n"
        "import io.github.vvb2060.ims.R\n"
        "import io.github.vvb2060.ims.ShizukuProvider",
        "QsTiles.imports2",
    )
    s = must_replace(
        s,
        "import kotlinx.coroutines.launch",
        "import kotlinx.coroutines.delay\nimport kotlinx.coroutines.launch",
        "QsTiles.imports3",
    )
    tile_class = """
class RoamingVoWiFiTileService : BaseSimTileService() {
    override val simSlotIndex: Int = 1

    @Volatile
    private var switching = false

    override fun onStartListening() {
        super.onStartListening()
        if (!switching) {
            launch { refreshRoamingTile() }
        }
    }

    override fun onClick() {
        super.onClick()
        if (switching) return
        if (!isShizukuReady()) {
            openMainActivity()
            return
        }
        launch { toggleRoamingAirplaneCallMode() }
    }

    private fun isAirplaneModeOn(): Boolean {
        return Settings.Global.getInt(contentResolver, Settings.Global.AIRPLANE_MODE_ON, 0) == 1
    }

    private fun checkWifiState(): Pair<Boolean, Boolean> {
        val cm = getSystemService(ConnectivityManager::class.java) ?: return false to false
        var connected = false
        var validated = false
        for (network in cm.allNetworks) {
            val caps = cm.getNetworkCapabilities(network) ?: continue
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                connected = true
                if (caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) {
                    validated = true
                }
            }
        }
        return connected to validated
    }

    private suspend fun refreshRoamingTile() {
        val airplaneOn = isAirplaneModeOn()
        if (!isShizukuReady()) {
            updateTileState(
                if (airplaneOn) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE,
                getString(R.string.qs_voxi_sub_need_shizuku)
            )
            return
        }
        if (!airplaneOn) {
            updateTileState(Tile.STATE_INACTIVE, getString(R.string.qs_voxi_sub_dual_standby))
            return
        }
        val targetSim = BootAutoReapplier.selectTargetRoamingSim(
            ShizukuProvider.readSimInfoList(applicationContext)
        )
        if (targetSim == null) {
            updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_airplane_on))
            return
        }
        val registered = ShizukuProvider.readImsRegistrationStatus(applicationContext, targetSim.subId)
        val subtitle = when (registered) {
            true -> getString(R.string.qs_voxi_sub_ready)
            false -> getString(R.string.qs_voxi_sub_airplane_pending)
            null -> getString(R.string.qs_voxi_sub_airplane_on)
        }
        updateTileState(Tile.STATE_ACTIVE, subtitle)
    }

    private suspend fun toggleRoamingAirplaneCallMode() {
        switching = true
        try {
            val currentlyAirplane = isAirplaneModeOn()
            if (currentlyAirplane) {
                // Exit call mode -> return to Dual-SIM cellular standby
                updateTileState(Tile.STATE_INACTIVE, getString(R.string.qs_voxi_sub_switching_off))
                val err = ShizukuProvider.setAirplaneWfcMode(applicationContext, enable = false)
                if (err != null) {
                    Log.w(TAG, "disable airplane mode failed: $err")
                }
                updateTileState(Tile.STATE_INACTIVE, getString(R.string.qs_voxi_sub_dual_standby))
                return
            }

            // Enter Roaming Airplane VoWiFi Call Mode
            updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_switching_on))
            val sims = ShizukuProvider.readSimInfoList(applicationContext)
            val targetSim = BootAutoReapplier.selectTargetRoamingSim(sims)
            if (targetSim != null) {
                val unlockErr = BootAutoReapplier.ensureRoamingVoWiFiUnlocked(applicationContext, targetSim)
                if (unlockErr != null) {
                    Log.w(TAG, "ensureRoamingVoWiFiUnlocked failed: $unlockErr")
                }
            }

            val airErr = ShizukuProvider.setAirplaneWfcMode(applicationContext, enable = true)
            if (airErr != null) {
                Log.w(TAG, "enable airplane VoWiFi mode failed: $airErr")
                refreshRoamingTile()
                return
            }

            // Wait up to 8s for Wi-Fi transport; auto-heal Mainland China 204 portal if Wi-Fi is unvalidated
            var healedPortal = false
            for (step in 0 until 16) {
                val (wifiConnected, wifiValidated) = checkWifiState()
                if (wifiConnected && wifiValidated) break
                if (wifiConnected && !wifiValidated && !healedPortal && step >= 4) {
                    healedPortal = true
                    val portalCfg = ShizukuProvider.queryCaptivePortalConfig(applicationContext)
                    if (portalCfg != null && !portalCfg.isCnUrl) {
                        Log.i(TAG, "Wi-Fi connected without validation; applying CN generate_204 URLs")
                        ShizukuProvider.applyCaptivePortalCnUrls(applicationContext)
                    }
                }
                delay(500L)
            }

            if (targetSim != null) {
                updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_registering))
                // Phase 1: allow natural QNS/IWLAN ePDG handshake after Wi-Fi validation without tearing it down
                for (settle in 0 until 3) {
                    if (ShizukuProvider.readImsRegistrationStatus(applicationContext, targetSim.subId) == true) {
                        updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_ready))
                        return
                    }
                    delay(1_200L)
                }
                if (ShizukuProvider.readImsRegistrationStatus(applicationContext, targetSim.subId) == true) {
                    updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_ready))
                    return
                }
                // Phase 2: fallback hard reset + 15s ePDG registration poll
                ShizukuProvider.restartImsRegistration(applicationContext, targetSim.subId)
                for (poll in 0 until 10) {
                    delay(1_500L)
                    if (ShizukuProvider.readImsRegistrationStatus(applicationContext, targetSim.subId) == true) {
                        updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_ready))
                        return
                    }
                }
                updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_airplane_pending))
            } else {
                updateTileState(Tile.STATE_ACTIVE, getString(R.string.qs_voxi_sub_airplane_on))
            }
        } finally {
            switching = false
        }
    }
}
"""
    p.write_text(s.rstrip() + "\n" + tile_class, encoding="utf-8")


def patch_strings(repo: Path) -> None:
    en_strings = {
        "vowifi_roaming_airplane": "Roaming Airplane VoWiFi",
        "vowifi_roaming_airplane_desc": "Allow WiFi calling in airplane mode while roaming",
        "qs_roaming_vowifi_tile_title": "Roaming VoWiFi",
        "qs_add_roaming_vowifi": "Roaming VoWiFi",
        "qs_voxi_sub_need_shizuku": "Need Shizuku",
        "qs_voxi_sub_dual_standby": "Dual-SIM Standby",
        "qs_voxi_sub_switching_on": "Switching…",
        "qs_voxi_sub_switching_off": "Restoring…",
        "qs_voxi_sub_registering": "Registering…",
        "qs_voxi_sub_ready": "VoWiFi Ready",
        "qs_voxi_sub_airplane_pending": "Pending",
        "qs_voxi_sub_airplane_on": "Airplane ON",
        "boot_auto_restore_title": "Auto-Restore on Boot",
        "boot_auto_restore_desc": "Auto-apply saved SIM configs after reboot when Shizuku is ready",
        "boot_auto_restore_run_now": "Restore Now",
        "boot_auto_restore_running": "Restoring…",
        "boot_auto_restore_last_record": "Last restore: %s",
        "boot_auto_restore_waiting": "Takes effect on next reboot",
        "boot_auto_restore_no_saved": "No saved SIM config yet",
        "boot_auto_restore_manual_ok": "Restored %d SIM(s)",
        "boot_auto_restore_manual_partial": "Restored %1$d, failed %2$d",
        "ntp_fix_title": "NTP Time Sync Fix",
        "ntp_fix_desc": "Switch to Alibaba Cloud NTP to fix time sync timeouts in China",
        "ntp_fix_action": "One-tap NTP Fix",
        "ntp_restore_action": "Restore Default",
        "ntp_fix_running": "Applying…",
        "ntp_restore_running": "Restoring…",
        "ntp_fix_default_server": "System default",
        "ntp_fix_current_server": "Current: %s",
        "ntp_fix_success": "Switched NTP to %s",
        "ntp_restore_success": "Default NTP restored",
        "ntp_fix_failed": "NTP fix failed: %s",
        "ims_register_roaming_need_airplane": "Roaming tower may block IMS; enable Roaming VoWiFi tile first",
        "ims_register_cn_carrier_settling": "Domestic SIM IMS can take 30-60s on Android 17; stay on this page to auto-refresh",
    }

    zh_strings = {
        "vowifi_roaming_airplane": "漫游飞行 VoWiFi",
        "vowifi_roaming_airplane_desc": "解除国际漫游飞行模式下的 WiFi 通话限制",
        "qs_roaming_vowifi_tile_title": "漫游飞行通话",
        "qs_add_roaming_vowifi": "漫游飞行通话",
        "qs_voxi_sub_need_shizuku": "需授权 Shizuku",
        "qs_voxi_sub_dual_standby": "双卡待机",
        "qs_voxi_sub_switching_on": "切换中…",
        "qs_voxi_sub_switching_off": "恢复中…",
        "qs_voxi_sub_registering": "注册中…",
        "qs_voxi_sub_ready": "VoWiFi 已就绪",
        "qs_voxi_sub_airplane_pending": "待注册",
        "qs_voxi_sub_airplane_on": "飞行已开启",
        "boot_auto_restore_title": "开机自动恢复配置",
        "boot_auto_restore_desc": "重启且 Shizuku 就绪后自动恢复已保存的 SIM 配置",
        "boot_auto_restore_run_now": "立即恢复配置",
        "boot_auto_restore_running": "正在恢复…",
        "boot_auto_restore_last_record": "上次恢复：%s",
        "boot_auto_restore_waiting": "下次重启后自动生效",
        "boot_auto_restore_no_saved": "暂无已保存的 SIM 配置",
        "boot_auto_restore_manual_ok": "已恢复 %d 张 SIM 配置",
        "boot_auto_restore_manual_partial": "成功 %1$d 张，失败 %2$d 张",
        "ntp_fix_title": "国内授时修复",
        "ntp_fix_desc": "切换为阿里云授时，修复国内重启后时间同步超时问题",
        "ntp_fix_action": "一键切换国内授时",
        "ntp_restore_action": "一键恢复默认",
        "ntp_fix_running": "正在切换…",
        "ntp_restore_running": "正在恢复默认…",
        "ntp_fix_default_server": "系统默认",
        "ntp_fix_current_server": "当前：%s",
        "ntp_fix_success": "已切换为 %s",
        "ntp_restore_success": "已恢复系统默认授时",
        "ntp_fix_failed": "授时设置失败：%s",
        "ims_register_roaming_need_airplane": "海外卡挂漫游基站易被拦截，请开启「漫游飞行通话」磁贴后再试",
        "ims_register_cn_carrier_settling": "国内卡基带注册约需30-60秒，请勿连点，留在此页会自动刷新",
    }
    for rel_path, table in (
        ("app/src/main/res/values/strings.xml", en_strings),
        ("app/src/main/res/values-zh-rCN/strings.xml", zh_strings),
    ):
        p = repo / rel_path
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8")
        if "</resources>" not in txt:
            raise RuntimeError(f"[{rel_path}] missing </resources>")
        additions = []
        for k, v in table.items():
            if f'name="{k}"' not in txt:
                additions.append(f'    <string name="{k}">{v}</string>')
        if additions:
            block = "\n".join(additions) + "\n</resources>"
            p.write_text(txt.replace("</resources>", block, 1), encoding="utf-8")


def patch_view_model_and_activity(repo: Path) -> None:
    vm_path = repo / "app/src/main/java/io/github/vvb2060/ims/viewmodel/MainViewModel.kt"
    vm = vm_path.read_text(encoding="utf-8")
    vm = must_replace(
        vm,
        "import io.github.vvb2060.ims.BuildConfig",
        "import io.github.vvb2060.ims.BootAutoReapplier\nimport io.github.vvb2060.ims.BuildConfig",
        "MainViewModel.importBootAutoReapplier",
    )
    vm = must_replace(
        vm,
        "val enableVoWiFi = (map[Feature.VOWIFI]?.data ?: true) as Boolean",
        "val enableVoWiFi = (map[Feature.VOWIFI]?.data ?: true) as Boolean\n"
        "        val enableVoWiFiRoamingAirplane = (map[Feature.VOWIFI_ROAMING_AIRPLANE]?.data ?: true) as Boolean",
        "MainViewModel.enableVoWiFiRoamingAirplane",
    )
    vm = must_replace(
        vm,
        "            enable5GPlusIcon,\n            enableShow4GForLTE\n        )",
        "            enable5GPlusIcon,\n            enableShow4GForLTE,\n            enableVoWiFiRoamingAirplane\n        )",
        "MainViewModel.buildBundleArgs",
    )
    vm = must_replace(
        vm,
        "saveConfiguration(selectedSim.subId, map, countryMccOverride)",
        "saveConfiguration(selectedSim.subId, map, countryMccOverride)\n"
        "            BootAutoReapplier.markCurrentBootApplied(application)",
        "MainViewModel.markBootApplied",
    )
    vm = must_replace(
        vm,
        '"sim_country_iso_override_string" to "SIM ISO 覆盖",',
        '"sim_country_iso_override_string" to "SIM ISO 覆盖",\n'
        '            "qns.block_iwlan_in_international_roaming_without_wwan_bool" to "QNS 漫游无蜂窝拦截",',
        "MainViewModel.diagKey",
    )
    vm = must_replace(
        vm,
        'Feature.VOWIFI to "VoWiFi",',
        'Feature.VOWIFI to "VoWiFi",\n'
        '                Feature.VOWIFI_ROAMING_AIRPLANE to "漫游飞行 VoWiFi (QNS)",',
        "MainViewModel.diagRow",
    )
    vm = must_replace(
        vm,
        'emitLine("- 本地保存 MCC 覆盖 = ${savedMcc.ifBlank { "(空)" }}")',
        'emitLine("- 本地保存 MCC 覆盖 = ${savedMcc.ifBlank { "(空)" }}")\n'
        '        val ntpCfg = runCatching { ShizukuProvider.queryNtpServerConfig(application) }.getOrNull()\n'
        '        emitLine("- NTP 授时服务器 = ${ntpCfg?.server?.ifBlank { "系统默认 (time.android.com)" } ?: "读取失败"}")',
        "MainViewModel.diagNtp",
    )
    old_maybe_restore = """    private suspend fun maybeRestoreSavedConfigurationAfterBoot() {
        if (!pendingConfigRestoreAfterBoot || restoringConfigAfterBoot) return
        restoringConfigAfterBoot = true
        try {
            val result = restoreSavedConfigurationAfterBoot()
            pendingConfigRestoreAfterBoot = false
            if (result.attempted > 0) {
                Log.i(
                    TAG,
                    "auto restore saved config after boot finished: attempted=${result.attempted}, success=${result.success}, failed=${result.failed}"
                )
            }
        } finally {
            restoringConfigAfterBoot = false
        }
    }"""
    new_maybe_restore = """    private suspend fun maybeRestoreSavedConfigurationAfterBoot() {
        if (restoringConfigAfterBoot) return
        restoringConfigAfterBoot = true
        try {
            val result = BootAutoReapplier.triggerIfNeeded(application, source = "viewmodel")
            pendingConfigRestoreAfterBoot = false
            if (result.attempted > 0) {
                Log.i(
                    TAG,
                    "auto restore saved config after boot finished: attempted=${result.attempted}, success=${result.success}, failed=${result.failed}"
                )
            }
        } finally {
            restoringConfigAfterBoot = false
        }
    }"""
    vm = must_replace(vm, old_maybe_restore, new_maybe_restore, "MainViewModel.delegateBootRestore")

    old_retry_consts = """        private const val IMS_REGISTER_RETRY_COUNT = 4
        private const val IMS_REGISTER_RETRY_DELAY_MS = 2_000L"""
    new_retry_consts = """        private const val IMS_REGISTER_SETTLE_RETRY_COUNT = 3
        private const val IMS_REGISTER_SETTLE_DELAY_MS = 1_200L
        private const val IMS_REGISTER_CN_SETTLE_RETRY_COUNT = 10
        private const val IMS_REGISTER_CN_SETTLE_DELAY_MS = 1_500L
        private const val IMS_REGISTER_RETRY_COUNT = 10
        private const val IMS_REGISTER_RETRY_DELAY_MS = 1_500L"""
    vm = must_replace(vm, old_retry_consts, new_retry_consts, "MainViewModel.imsRetryConsts")

    old_register_ims = """    suspend fun registerIms(subId: Int): ImsRegisterResult {
        if (subId < 0) return ImsRegisterResult(null, "invalid subId")
        val resultMsg = ShizukuProvider.restartImsRegistration(application, subId)
        if (resultMsg != null) {
            toast(application.getString(R.string.ims_restart_failed, resultMsg), false)
            return ImsRegisterResult(null, resultMsg)
        }
        val status = waitForImsRegistrationStatus(subId)
        when (status) {
            true -> toast(application.getString(R.string.ims_register_success))
            false -> toast(application.getString(R.string.ims_register_pending), false)
            null -> toast(application.getString(R.string.ims_register_unknown), false)
        }
        return ImsRegisterResult(status, null)
    }

    private suspend fun waitForImsRegistrationStatus(subId: Int): Boolean? {
        var lastStatus: Boolean? = null
        repeat(IMS_REGISTER_RETRY_COUNT) {
            delay(IMS_REGISTER_RETRY_DELAY_MS)
            val status = readImsRegistrationStatus(subId)
            lastStatus = status
            if (status == true) return true
        }
        return lastStatus
    }"""

    new_register_ims = """    suspend fun registerIms(subId: Int): ImsRegisterResult {
        if (subId < 0) return ImsRegisterResult(null, "invalid subId")
        if (readImsRegistrationStatus(subId) == true) {
            toast(application.getString(R.string.ims_register_success))
            return ImsRegisterResult(true, null)
        }
        val targetSim = _allSimList.value.firstOrNull { it.subId == subId }
        val isDomesticCn = targetSim != null &&
            BootAutoReapplier.isChinaDomesticSim(targetSim.mcc, targetSim.iccId)

        // Phase 1: allow natural IMS PDN / ePDG attach triggered by ACTION_CARRIER_CONFIG_CHANGED.
        // On Android 17 + China Telecom (460/11), cellular IMS registration takes 15-60s and firing
        // resetIms prematurely at 0-3s aborts the in-progress attach. Give domestic 460 SIMs a full
        // 15s natural settle window before considering resetIms.
        val settledStatus = waitForImsRegistrationStatus(
            subId = subId,
            retries = if (isDomesticCn) IMS_REGISTER_CN_SETTLE_RETRY_COUNT else IMS_REGISTER_SETTLE_RETRY_COUNT,
            delayMs = if (isDomesticCn) IMS_REGISTER_CN_SETTLE_DELAY_MS else IMS_REGISTER_SETTLE_DELAY_MS,
        )
        if (settledStatus == true) {
            toast(application.getString(R.string.ims_register_success))
            return ImsRegisterResult(true, null)
        }

        // Phase 2: fallback hard reset + 15s poll
        val resultMsg = ShizukuProvider.restartImsRegistration(application, subId)
        if (resultMsg != null) {
            toast(application.getString(R.string.ims_restart_failed, resultMsg), false)
            return ImsRegisterResult(null, resultMsg)
        }
        val status = waitForImsRegistrationStatus(
            subId = subId,
            retries = IMS_REGISTER_RETRY_COUNT,
            delayMs = IMS_REGISTER_RETRY_DELAY_MS,
        )
        when (status) {
            true -> toast(application.getString(R.string.ims_register_success))
            false -> {
                if (shouldShowRoamingAirplaneAdvice(subId)) {
                    toast(application.getString(R.string.ims_register_roaming_need_airplane), false)
                } else if (isDomesticCn) {
                    toast(application.getString(R.string.ims_register_cn_carrier_settling), false)
                } else {
                    toast(application.getString(R.string.ims_register_pending), false)
                }
            }
            null -> toast(application.getString(R.string.ims_register_unknown), false)
        }
        return ImsRegisterResult(status, null)
    }

    private fun shouldShowRoamingAirplaneAdvice(subId: Int): Boolean {
        val sims = _allSimList.value.filter { it.subId >= 0 }
        val targetSim = sims.firstOrNull { it.subId == subId } ?: return false
        val airplaneOn = runCatching {
            Settings.Global.getInt(application.contentResolver, Settings.Global.AIRPLANE_MODE_ON, 0) == 1
        }.getOrDefault(false)
        val hasDomesticChinaSim = sims.any { BootAutoReapplier.isChinaDomesticSim(it.mcc, it.iccId) }
        val isRoaming = runCatching {
            application.getSystemService(TelephonyManager::class.java)
                ?.createForSubscriptionId(subId)
                ?.isNetworkRoaming == true
        }.getOrDefault(false)
        return BootAutoReapplier.shouldAdviseAirplaneForRoamingRegister(
            sim = targetSim,
            airplaneModeOn = airplaneOn,
            hasDomesticChinaSim = hasDomesticChinaSim,
            isNetworkRoaming = isRoaming,
        )
    }

    private suspend fun waitForImsRegistrationStatus(
        subId: Int,
        retries: Int = IMS_REGISTER_RETRY_COUNT,
        delayMs: Long = IMS_REGISTER_RETRY_DELAY_MS,
    ): Boolean? {
        var lastStatus: Boolean? = null
        repeat(retries) {
            delay(delayMs)
            val status = readImsRegistrationStatus(subId)
            lastStatus = status
            if (status == true) return true
        }
        return lastStatus
    }"""
    vm = must_replace(vm, old_register_ims, new_register_ims, "MainViewModel.twoPhaseRegisterIms")

    old_apn_suggest = """        return ApnDraftConfig(
            name = name,
            apn = apn,
            type = "default,supl,ims",
            mcc = mcc,
            mnc = mnc,
        )"""
    new_apn_suggest = """        val apnType = if (mcc == "460") "default,supl,hipri,fota,cbs" else "default,supl,ims"
        return ApnDraftConfig(
            name = name,
            apn = apn,
            type = apnType,
            mcc = mcc,
            mnc = mnc,
        )"""
    vm = must_replace(vm, old_apn_suggest, new_apn_suggest, "MainViewModel.safeDomesticApnType")
    vm_path.write_text(vm, encoding="utf-8")

    act_path = repo / "app/src/main/java/io/github/vvb2060/ims/ui/MainActivity.kt"
    act = act_path.read_text(encoding="utf-8")
    act = must_replace(
        act,
        "import io.github.vvb2060.ims.tiles.SIM2VoLTETileService",
        "import io.github.vvb2060.ims.tiles.RoamingVoWiFiTileService\n"
        "import io.github.vvb2060.ims.tiles.SIM2VoLTETileService",
        "MainActivity.importTile",
    )
    act = must_replace(
        act,
        "import io.github.vvb2060.ims.BuildConfig",
        "import io.github.vvb2060.ims.BootAutoReapplier\nimport io.github.vvb2060.ims.BuildConfig",
        "MainActivity.importBootAutoReapplier",
    )
    old_reg_toggle_switches = """                                val oldVolteUi =
                                    featureSwitches[Feature.VOLTE] ?: defaultFeatureValue(Feature.VOLTE)
                                val oldVowifiUi =
                                    featureSwitches[Feature.VOWIFI] ?: defaultFeatureValue(Feature.VOWIFI)
                                val oldVolteCommitted =
                                    committedFeatureSwitches[Feature.VOLTE] ?: defaultFeatureValue(Feature.VOLTE)
                                val oldVowifiCommitted =
                                    committedFeatureSwitches[Feature.VOWIFI] ?: defaultFeatureValue(Feature.VOWIFI)
                                try {
                                    val enabledValue = FeatureValue(true, FeatureValueType.BOOLEAN)
                                    featureSwitches[Feature.VOLTE] = enabledValue
                                    featureSwitches[Feature.VOWIFI] = enabledValue
                                    committedFeatureSwitches[Feature.VOLTE] = enabledValue
                                    committedFeatureSwitches[Feature.VOWIFI] = enabledValue"""
    new_reg_toggle_switches = """                                val oldVolteUi =
                                    featureSwitches[Feature.VOLTE] ?: defaultFeatureValue(Feature.VOLTE)
                                val oldVowifiUi =
                                    featureSwitches[Feature.VOWIFI] ?: defaultFeatureValue(Feature.VOWIFI)
                                val oldVonrUi =
                                    featureSwitches[Feature.VONR] ?: defaultFeatureValue(Feature.VONR)
                                val oldVolteCommitted =
                                    committedFeatureSwitches[Feature.VOLTE] ?: defaultFeatureValue(Feature.VOLTE)
                                val oldVowifiCommitted =
                                    committedFeatureSwitches[Feature.VOWIFI] ?: defaultFeatureValue(Feature.VOWIFI)
                                val oldVonrCommitted =
                                    committedFeatureSwitches[Feature.VONR] ?: defaultFeatureValue(Feature.VONR)
                                val isDomesticCn = BootAutoReapplier.isChinaDomesticSim(sim.mcc, sim.iccId)
                                try {
                                    val enabledValue = FeatureValue(true, FeatureValueType.BOOLEAN)
                                    val disabledValue = FeatureValue(false, FeatureValueType.BOOLEAN)
                                    featureSwitches[Feature.VOLTE] = enabledValue
                                    committedFeatureSwitches[Feature.VOLTE] = enabledValue
                                    if (isDomesticCn) {
                                        // Mainland China 460 carriers have no 3GPP VoWiFi ePDG; keeping VoWiFi enabled
                                        // causes Pixel QNS to hand IMS over to dead IWLAN on indoor Wi-Fi and block VoLTE!
                                        // Also disable VoNR on register so Android 17 anchors reliably on 4G LTE VoLTE.
                                        featureSwitches[Feature.VOWIFI] = disabledValue
                                        committedFeatureSwitches[Feature.VOWIFI] = disabledValue
                                        featureSwitches[Feature.VOWIFI_ROAMING_AIRPLANE] = disabledValue
                                        committedFeatureSwitches[Feature.VOWIFI_ROAMING_AIRPLANE] = disabledValue
                                        featureSwitches[Feature.VONR] = disabledValue
                                        committedFeatureSwitches[Feature.VONR] = disabledValue
                                    } else {
                                        featureSwitches[Feature.VOWIFI] = enabledValue
                                        committedFeatureSwitches[Feature.VOWIFI] = enabledValue
                                    }"""
    act = must_replace(act, old_reg_toggle_switches, new_reg_toggle_switches, "MainActivity.smartDomesticRegisterProfile")
    old_reg_rollback = """                                        featureSwitches[Feature.VOLTE] = oldVolteUi
                                        featureSwitches[Feature.VOWIFI] = oldVowifiUi
                                        committedFeatureSwitches[Feature.VOLTE] = oldVolteCommitted
                                        committedFeatureSwitches[Feature.VOWIFI] = oldVowifiCommitted"""
    new_reg_rollback = """                                        featureSwitches[Feature.VOLTE] = oldVolteUi
                                        featureSwitches[Feature.VOWIFI] = oldVowifiUi
                                        featureSwitches[Feature.VONR] = oldVonrUi
                                        committedFeatureSwitches[Feature.VOLTE] = oldVolteCommitted
                                        committedFeatureSwitches[Feature.VOWIFI] = oldVowifiCommitted
                                        committedFeatureSwitches[Feature.VONR] = oldVonrCommitted"""
    act = must_replace(act, old_reg_rollback, new_reg_rollback, "MainActivity.smartDomesticRollback")
    act = must_replace(
        act,
        "AndroidIcon.createWithResource(context, R.mipmap.ic_launcher),",
        "AndroidIcon.createWithResource(\n"
        "                context,\n"
        "                if (tileClass == RoamingVoWiFiTileService::class.java) R.drawable.ic_qs_roaming_vowifi else R.mipmap.ic_launcher\n"
        "            ),",
        "MainActivity.tileIcon",
    )
    act = must_replace(
        act,
        "enableShow4GForLTE = (mapToDump[Feature.SHOW_4G_FOR_LTE]?.data ?: false) as Boolean,",
        "enableShow4GForLTE = (mapToDump[Feature.SHOW_4G_FOR_LTE]?.data ?: false) as Boolean,\n"
        "                                    enableVoWiFiRoamingAirplane = (mapToDump[Feature.VOWIFI_ROAMING_AIRPLANE]?.data ?: true) as Boolean,",
        "MainActivity.buildBundleArgs",
    )
    act = must_replace(
        act,
        """    CaptivePortalFixCard(
        shizukuStatus = shizukuStatus,
        checkingCaptivePortalStatus = checkingCaptivePortalStatus,
        fixingCaptivePortal = fixingCaptivePortal,
        state = captivePortalFixState,
        onFixCaptivePortal = onFixCaptivePortal,
    )""",
        """    CaptivePortalFixCard(
        shizukuStatus = shizukuStatus,
        checkingCaptivePortalStatus = checkingCaptivePortalStatus,
        fixingCaptivePortal = fixingCaptivePortal,
        state = captivePortalFixState,
        onFixCaptivePortal = onFixCaptivePortal,
    )
    ChinaDualSimExtraCards(shizukuStatus = shizukuStatus)""",
        "MainActivity.chinaExtraCards",
    )
    qs_anchor = """            Text(
                text = stringResource(R.string.qs_guide_desc),
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.outline,
            )"""
    qs_addition = qs_anchor + """
            QuickTileButton(
                label = stringResource(R.string.qs_add_roaming_vowifi),
                modifier = Modifier.fillMaxWidth(),
                onClick = {
                    onAddQuickTile(
                        RoamingVoWiFiTileService::class.java,
                        R.string.qs_roaming_vowifi_tile_title
                    )
                },
            )"""
    act = must_replace(act, qs_anchor, qs_addition, "MainActivity.qsRoamingButton")
    act = must_replace(
        act,
        "import androidx.lifecycle.compose.collectAsStateWithLifecycle",
        "import androidx.lifecycle.Lifecycle\nimport androidx.lifecycle.compose.collectAsStateWithLifecycle",
        "MainActivity.importLifecycle",
    )
    act = must_replace(
        act,
        "import kotlinx.coroutines.Job",
        "import kotlinx.coroutines.Job\nimport kotlinx.coroutines.delay",
        "MainActivity.importDelay",
    )
    ims_poll_anchor = """                allSimList.filter { it.subId >= 0 }.forEach { sim ->
                    imsRegistrationStatusMap[sim.subId] =
                        if (shizukuStatus == ShizukuStatus.READY) {
                            viewModel.readImsRegistrationStatus(sim.subId)
                        } else {
                            null
                        }
                }
            }
        }"""
    ims_poll_addition = ims_poll_anchor + """
        LaunchedEffect(selectedTab, selectedSim?.subId, shizukuStatus, applyingConfiguration) {
            if (selectedTab != MainTab.IMS || shizukuStatus != ShizukuStatus.READY || applyingConfiguration) {
                return@LaunchedEffect
            }
            while (true) {
                delay(5_000L)
                if (!this@MainActivity.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
                    continue
                }
                if (applyingConfiguration) continue
                val currentSelected = selectedSim ?: continue
                if (currentSelected.subId >= 0) {
                    if (imsRegistrationLoadingMap[currentSelected.subId] != true) {
                        imsRegistrationStatusMap[currentSelected.subId] =
                            viewModel.readImsRegistrationStatus(currentSelected.subId)
                    }
                } else {
                    allSimList.filter { it.subId >= 0 }.forEach { sim ->
                        if (imsRegistrationLoadingMap[sim.subId] != true) {
                            imsRegistrationStatusMap[sim.subId] =
                                viewModel.readImsRegistrationStatus(sim.subId)
                        }
                    }
                }
            }
        }"""
    act = must_replace(act, ims_poll_anchor, ims_poll_addition, "MainActivity.liveImsStatusPoll")
    act_path.write_text(act, encoding="utf-8")


def patch_ims_modifier(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/privileged/ImsModifier.kt"
    s = p.read_text(encoding="utf-8")
    s = must_replace(
        s,
        "import android.telephony.TelephonyManager",
        "import android.telephony.TelephonyManager\n"
        "import android.telephony.ims.ImsManager\n"
        "import android.telephony.ims.ImsMmTelManager\n"
        "import android.telephony.ims.feature.MmTelFeature\n"
        "import android.telephony.ims.stub.ImsRegistrationImplBase",
        "ImsModifier.imsImports",
    )
    s = must_replace(
        s,
        'private const val BUNDLE_COUNTRY_MNC_HINT = "country_mnc_hint"',
        'private const val BUNDLE_COUNTRY_MNC_HINT = "country_mnc_hint"\n'
        '        const val KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN = "qns.block_iwlan_in_international_roaming_without_wwan_bool"\n'
        '        const val KEY_QNS_SUPPORT_WFC_AIRPLANE = "qns.support_wfc_during_airplane_mode_bool"',
        "ImsModifier.consts",
    )
    s = must_replace(
        s,
        "            enableShow4GForLTE: Boolean,\n        ): Bundle {",
        "            enableShow4GForLTE: Boolean,\n            enableVoWiFiRoamingAirplane: Boolean = true,\n        ): Bundle {",
        "ImsModifier.buildBundleSig",
    )

    old_feature_blocks = """            // VoLTE 配置
            if (enableVoLTE) {
                bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_VOLTE_AVAILABLE_BOOL, true)
                bundle.putBoolean(CarrierConfigManager.KEY_EDITABLE_ENHANCED_4G_LTE_BOOL, true)
                bundle.putBoolean(CarrierConfigManager.KEY_HIDE_ENHANCED_4G_LTE_BOOL, false)
                bundle.putBoolean(CarrierConfigManager.KEY_HIDE_LTE_PLUS_DATA_ICON_BOOL, false)
            }

            // LTE 显示为 4G
            if (enableShow4GForLTE) {
                bundle.putBoolean("show_4g_for_lte_data_icon_bool", true)
            }

            // VT (视频通话) 配置
            if (enableVT) {
                bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_VT_AVAILABLE_BOOL, true)
            }

            // UT 补充服务配置
            if (enableUT) {
                bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_SUPPORTS_SS_OVER_UT_BOOL, true)
            }

            // 跨 SIM 通话配置
            if (enableCrossSIM) {
                bundle.putBoolean(
                    CarrierConfigManager.KEY_CARRIER_CROSS_SIM_IMS_AVAILABLE_BOOL,
                    true
                )
                bundle.putBoolean(
                    CarrierConfigManager.KEY_ENABLE_CROSS_SIM_CALLING_ON_OPPORTUNISTIC_DATA_BOOL,
                    true
                )
            }

            // VoWiFi 配置
            if (enableVoWiFi) {
                bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_WFC_IMS_AVAILABLE_BOOL, true)
                bundle.putBoolean(
                    CarrierConfigManager.KEY_CARRIER_WFC_SUPPORTS_WIFI_ONLY_BOOL,
                    true
                )
                bundle.putBoolean(CarrierConfigManager.KEY_EDITABLE_WFC_MODE_BOOL, true)
                bundle.putBoolean(CarrierConfigManager.KEY_EDITABLE_WFC_ROAMING_MODE_BOOL, true)
                // KEY_SHOW_WIFI_CALLING_ICON_IN_STATUS_BAR_BOOL
                bundle.putBoolean("show_wifi_calling_icon_in_status_bar_bool", true)
                // KEY_WFC_SPN_FORMAT_IDX_INT
                bundle.putInt("wfc_spn_format_idx_int", 6)
            }

            // VoNR (5G 语音) 配置
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                if (enableVoNR) {
                    bundle.putBoolean(CarrierConfigManager.KEY_VONR_ENABLED_BOOL, true)
                    bundle.putBoolean(CarrierConfigManager.KEY_VONR_SETTING_VISIBILITY_BOOL, true)
                }
            }"""

    new_feature_blocks = """            // 旁路运营商 OMADM / Entitlement Provisioning 门控，防止室内弱信号或未认证运营商卡在等待激活校验
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_VOLTE_PROVISIONING_REQUIRED_BOOL, false)
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_UT_PROVISIONING_REQUIRED_BOOL, false)

            // VoLTE 配置（显式写入 true/false，修复 CarrierConfigLoader.overrideConfig putAll 合并导致关闭开关不生效的问题）
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_VOLTE_AVAILABLE_BOOL, enableVoLTE)
            bundle.putBoolean("carrier_default_volte_switch_on_bool", enableVoLTE)
            if (enableVoLTE) {
                bundle.putBoolean(CarrierConfigManager.KEY_EDITABLE_ENHANCED_4G_LTE_BOOL, true)
                bundle.putBoolean(CarrierConfigManager.KEY_HIDE_ENHANCED_4G_LTE_BOOL, false)
                bundle.putBoolean(CarrierConfigManager.KEY_HIDE_LTE_PLUS_DATA_ICON_BOOL, false)
            }

            // LTE 显示为 4G
            bundle.putBoolean("show_4g_for_lte_data_icon_bool", enableShow4GForLTE)

            // VT (视频通话) 配置
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_VT_AVAILABLE_BOOL, enableVT)

            // UT 补充服务配置
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_SUPPORTS_SS_OVER_UT_BOOL, enableUT)

            // 跨 SIM 通话配置
            bundle.putBoolean(
                CarrierConfigManager.KEY_CARRIER_CROSS_SIM_IMS_AVAILABLE_BOOL,
                enableCrossSIM
            )
            bundle.putBoolean(
                CarrierConfigManager.KEY_ENABLE_CROSS_SIM_CALLING_ON_OPPORTUNISTIC_DATA_BOOL,
                enableCrossSIM
            )

            // VoWiFi 配置（当国内 460 卡关闭 VoWiFi 时，显式写入 false 防止 QNS 在连着室内 Wi-Fi 时把 IMS 切到不存在的 IWLAN ePDG）
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_WFC_IMS_AVAILABLE_BOOL, enableVoWiFi)
            bundle.putBoolean(CarrierConfigManager.KEY_CARRIER_DEFAULT_WFC_IMS_ENABLED_BOOL, enableVoWiFi)
            bundle.putBoolean(
                CarrierConfigManager.KEY_CARRIER_WFC_SUPPORTS_WIFI_ONLY_BOOL,
                enableVoWiFi
            )
            if (enableVoWiFi) {
                bundle.putBoolean(CarrierConfigManager.KEY_EDITABLE_WFC_MODE_BOOL, true)
                bundle.putBoolean(CarrierConfigManager.KEY_EDITABLE_WFC_ROAMING_MODE_BOOL, true)
                bundle.putBoolean("show_wifi_calling_icon_in_status_bar_bool", true)
                bundle.putInt("wfc_spn_format_idx_int", 6)
                if (enableVoWiFiRoamingAirplane) {
                    bundle.putBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, false)
                    bundle.putBoolean(KEY_QNS_SUPPORT_WFC_AIRPLANE, true)
                    bundle.putBoolean("carrier_wfc_ims_roaming_available_bool", true)
                    bundle.putBoolean("carrier_default_wfc_ims_roaming_enabled_bool", true)
                    bundle.putInt(CarrierConfigManager.KEY_CARRIER_DEFAULT_WFC_IMS_ROAMING_MODE_INT, 2)
                } else {
                    bundle.putBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)
                    bundle.putBoolean("carrier_wfc_ims_roaming_available_bool", false)
                    bundle.putBoolean("carrier_default_wfc_ims_roaming_enabled_bool", false)
                }
            } else {
                bundle.putBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)
                bundle.putBoolean("carrier_wfc_ims_roaming_available_bool", false)
                bundle.putBoolean("carrier_default_wfc_ims_roaming_enabled_bool", false)
            }

            // VoNR (5G 语音) 配置：显式写入 false 可在室内 5G SA 弱信号时彻底关停 VoNR，稳定锚定 4G VoLTE
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                bundle.putBoolean(CarrierConfigManager.KEY_VONR_ENABLED_BOOL, enableVoNR)
                bundle.putBoolean(CarrierConfigManager.KEY_VONR_ON_BY_DEFAULT_BOOL, enableVoNR)
                bundle.putBoolean(CarrierConfigManager.KEY_VONR_SETTING_VISIBILITY_BOOL, true)
            }"""
    s = must_replace(s, old_feature_blocks, new_feature_blocks, "ImsModifier.explicitFeatureBlocks")

    old_loop = """            for (subId in subIds) {
                val values = baseValues?.let { PersistableBundle(it) }
                Log.i(TAG, "overrideConfig for subId $subId with values $values")
                applyOverrideConfig(
                    cm,
                    subId,
                    values,
                    preferPersistent = preferPersistent
                )
                if (reset) {
                    clearCarrierTestOverride(subId)
                } else if (!countryMccOverride.isNullOrBlank()) {
                    applyCarrierTestMccOverride(subId, countryMccOverride, countryMncHint)
                }
            }"""
    new_loop = """            for (subId in subIds) {
                val values = baseValues?.let { PersistableBundle(it) }
                val prevCfg = runCatching { cm.getConfigForSubId(subId) }.getOrNull()
                val alreadyUnblocked = prevCfg != null &&
                    prevCfg.containsKey(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN) &&
                    !prevCfg.getBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)
                val wantsQnsUnblock = values != null &&
                    values.containsKey(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN) &&
                    !values.getBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)

                Log.i(TAG, "overrideConfig for subId $subId with values $values")
                applyOverrideConfig(
                    cm,
                    subId,
                    values,
                    preferPersistent = preferPersistent
                )
                if (reset) {
                    clearCarrierTestOverride(subId)
                } else {
                    if (!countryMccOverride.isNullOrBlank()) {
                        applyCarrierTestMccOverride(subId, countryMccOverride, countryMncHint)
                    } else if (wantsQnsUnblock && !alreadyUnblocked) {
                        reloadQnsCarrierIdSafely(cm, subId, values, preferPersistent)
                    }
                    if (values != null) {
                        syncImsUserSettingsSafely(subId, values)
                    }
                }
            }"""
    s = must_replace(s, old_loop, new_loop, "ImsModifier.overrideLoop")

    if "private fun reloadQnsCarrierIdSafely(" not in s:
        pattern = re.compile(
            r'telephony\.setCarrierTestOverride\(\s*subId,\s*mccmnc,\s*"",\s*"",\s*"",\s*"",\s*"",\s*"",\s*null,\s*null\s*\)\s*\}\s*@Throws\(Exception::class\)\s*private fun clearCarrierTestOverride\(subId: Int\)\s*\{.*?\n    \}',
            re.DOTALL,
        )
        replacement = """// Pass null (never empty string "") for IMSI/ICCID/GID/SPN so genuine SIM credentials remain intact.
        telephony.setCarrierTestOverride(
            subId,
            mccmnc,
            null,
            null,
            null,
            null,
            null,
            null,
            null,
            null
        )
    }

    @Throws(Exception::class)
    private fun clearCarrierTestOverride(subId: Int) {
        val binder = ServiceManager.getService(Context.TELEPHONY_SERVICE)
            ?: throw IllegalStateException("phone service unavailable")
        val telephony = ITelephony.Stub.asInterface(ShizukuBinderWrapper(binder))
            ?: throw IllegalStateException("ITelephony unavailable")

        Log.i(TAG, "clearCarrierTestOverride (all-null isClearOverride=true) for subId=$subId")
        telephony.setCarrierTestOverride(
            subId,
            null,
            null,
            null,
            null,
            null,
            null,
            null,
            null,
            null
        )
    }

    private fun syncImsUserSettingsSafely(subId: Int, values: PersistableBundle) {
        val imsManager = runCatching { context.getSystemService(ImsManager::class.java) }.getOrNull() ?: return
        val mccmnc = resolveActiveSubscriptionMccMnc(subId).orEmpty()
        val isDomestic460 = mccmnc.startsWith("460")
        val volteEnabled = values.getBoolean(CarrierConfigManager.KEY_CARRIER_VOLTE_AVAILABLE_BOOL, true)
        val vowifiEnabled = values.getBoolean(CarrierConfigManager.KEY_CARRIER_WFC_IMS_AVAILABLE_BOOL, !isDomestic460)
        val vtEnabled = values.getBoolean(CarrierConfigManager.KEY_CARRIER_VT_AVAILABLE_BOOL, true)
        val vonrEnabled = values.getBoolean(CarrierConfigManager.KEY_VONR_ENABLED_BOOL, !isDomestic460)
        val roamingWfcAllowed = vowifiEnabled &&
            values.containsKey(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN) &&
            !values.getBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, true)

        runCatching {
            val pm = imsManager.getProvisioningManager(subId)
            val voiceCap = MmTelFeature.MmTelCapabilities.CAPABILITY_TYPE_VOICE
            if (volteEnabled) {
                runCatching {
                    pm.setProvisioningStatusForCapability(
                        voiceCap,
                        ImsRegistrationImplBase.REGISTRATION_TECH_LTE,
                        true
                    )
                }
            }
            if (!isDomestic460 || !vowifiEnabled) {
                runCatching {
                    pm.setProvisioningStatusForCapability(
                        voiceCap,
                        ImsRegistrationImplBase.REGISTRATION_TECH_IWLAN,
                        vowifiEnabled && !isDomestic460
                    )
                }
            }
            if (!isDomestic460 || !vonrEnabled) {
                runCatching {
                    pm.setProvisioningStatusForCapability(
                        voiceCap,
                        ImsRegistrationImplBase.REGISTRATION_TECH_NR,
                        vonrEnabled
                    )
                }
            }
        }.onFailure { Log.w(TAG, "syncImsUserSettingsSafely: ProvisioningManager sync skipped for subId=$subId", it) }

        runCatching {
            val mmTel = imsManager.getImsMmTelManager(subId)
            val boolType = Boolean::class.javaPrimitiveType
            val intType = Int::class.javaPrimitiveType
            runCatching {
                mmTel.javaClass.getMethod("setAdvancedCallingSettingEnabled", boolType)
                    .invoke(mmTel, volteEnabled)
            }
            if (volteEnabled) {
                runCatching {
                    mmTel.javaClass.getMethod("setVtSettingEnabled", boolType)
                        .invoke(mmTel, vtEnabled)
                }
            }
            // Always write BOTH true and false so turning VoWiFi OFF on a 460 SIM immediately clears
            // telephony.db wfc_ims_enabled=0 and stops QNS from hijacking IMS onto dead IWLAN!
            runCatching {
                mmTel.javaClass.getMethod("setVoWiFiSettingEnabled", boolType)
                    .invoke(mmTel, vowifiEnabled)
            }
            runCatching {
                mmTel.javaClass.getMethod("setVoWiFiRoamingSettingEnabled", boolType)
                    .invoke(mmTel, roamingWfcAllowed)
            }
            if (roamingWfcAllowed && !isDomestic460) {
                runCatching {
                    mmTel.javaClass.getMethod("setVoWiFiRoamingModeSetting", intType)
                        .invoke(mmTel, ImsMmTelManager.WIFI_MODE_WIFI_PREFERRED)
                }
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                runCatching {
                    mmTel.javaClass.getMethod("setVoNRSettingEnabled", boolType)
                        .invoke(mmTel, vonrEnabled)
                }
            }
        }.onFailure { Log.w(TAG, "syncImsUserSettingsSafely: ImsMmTelManager sync skipped for subId=$subId", it) }
    }

    @Throws(Exception::class)
    private fun reloadQnsCarrierIdSafely(
        cm: CarrierConfigManager,
        subId: Int,
        values: PersistableBundle,
        preferPersistent: Boolean,
    ) {
        val currentMccMnc = resolveActiveSubscriptionMccMnc(subId).orEmpty()
        if (currentMccMnc.startsWith("460")) {
            val tm = context.getSystemService(TelephonyManager::class.java)?.createForSubscriptionId(subId)
            val isRoaming = runCatching { tm?.isNetworkRoaming == true }.getOrDefault(false)
            if (!isRoaming) {
                Log.i(TAG, "reloadQnsCarrierIdSafely: skip CarrierId bounce for non-roaming domestic 460 subId=$subId")
                return
            }
        }
        val binder = ServiceManager.getService(Context.TELEPHONY_SERVICE) ?: return
        val telephony = ITelephony.Stub.asInterface(ShizukuBinderWrapper(binder)) ?: return
        val bounceMccMnc = if (currentMccMnc == "23410") "23415" else "23410"
        Log.i(TAG, "reloadQnsCarrierIdSafely: bouncing subId=$subId via $bounceMccMnc -> null")
        try {
            telephony.setCarrierTestOverride(
                subId, bounceMccMnc, null, null, null, null, null, null, null, null
            )
            Thread.sleep(2200)
        } finally {
            telephony.setCarrierTestOverride(
                subId, null, null, null, null, null, null, null, null, null
            )
        }
        Thread.sleep(2400)
        applyOverrideConfig(cm, subId, PersistableBundle(values), preferPersistent)
    }"""
        new_s, count = pattern.subn(replacement, s, count=1)
        if count != 1:
            raise RuntimeError("[ImsModifier.clearCarrierTestOverride] regex anchor did not match")
        s = new_s

    p.write_text(s, encoding="utf-8")



def patch_apn_modifier(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/privileged/ApnModifier.kt"
    s = p.read_text(encoding="utf-8")
    if "ensureDedicatedDomesticImsApn(" in s:
        return
    s = must_replace(
        s,
        "import rikka.shizuku.ShizukuBinderWrapper",
        "import io.github.vvb2060.ims.BootAutoReapplier\nimport rikka.shizuku.ShizukuBinderWrapper",
        "ApnModifier.importHelper",
    )
    old_type_line = 'val type = arguments.getString(BUNDLE_TYPE).orEmpty().trim().ifBlank { "default,supl,ims" }'
    new_type_line = (
        'val rawType = arguments.getString(BUNDLE_TYPE).orEmpty()\n'
        '        val mccEarly = arguments.getString(BUNDLE_MCC).orEmpty()\n'
        '        val type = BootAutoReapplier.sanitizeApnTypeForCarrier(mccEarly, apn, rawType)'
    )
    s = must_replace(s, old_type_line, new_type_line, "ApnModifier.sanitizeType")

    old_find_call = "val existingId = findExistingApnId(subId, numeric, apn, type)"
    new_find_call = (
        "val existingId = findExistingApnId(subId, numeric, apn, type)\n"
        '            ?: if (mcc == "460" && !apn.equals("ims", ignoreCase = true)) {\n'
        '                findExistingApnId(subId, numeric, apn, "default,supl,ims")\n'
        "            } else null"
    )
    s = must_replace(s, old_find_call, new_find_call, "ApnModifier.healPoisonedRow")

    old_log_end = '        Log.i(TAG, "APN inserted for subId=$subId id=$apnId name=$name apn=$apn")\n    }'
    new_log_end = (
        '        Log.i(TAG, "APN inserted for subId=$subId id=$apnId name=$name apn=$apn type=$type")\n'
        '        if (mcc == "460" && !apn.equals("ims", ignoreCase = true)) {\n'
        "            ensureDedicatedDomesticImsApn(subId, mcc, mnc, numeric)\n"
        "        }\n"
        "    }\n\n"
        "    private fun ensureDedicatedDomesticImsApn(subId: Int, mcc: String, mnc: String, numeric: String) {\n"
        '        val existingIms = findExistingApnId(subId, numeric, "ims", "ims")\n'
        "        val imsValues = ContentValues().apply {\n"
        '            put("name", "IMS")\n'
        '            put("apn", "ims")\n'
        '            put("type", "ims")\n'
        '            put("mcc", mcc)\n'
        '            put("mnc", mnc)\n'
        '            put("numeric", numeric)\n'
        '            put("protocol", "IPV4V6")\n'
        '            put("roaming_protocol", "IPV4V6")\n'
        '            put("carrier_enabled", 1)\n'
        '            put("edited", 1)\n'
        '            put("sub_id", subId)\n'
        "        }\n"
        "        runCatching {\n"
        "            if (existingIms != null) {\n"
        "                context.contentResolver.update(\n"
        "                    Uri.withAppendedPath(APN_URI, existingIms.toString()),\n"
        "                    imsValues, null, null\n"
        "                )\n"
        "            } else {\n"
        "                context.contentResolver.insert(APN_URI, imsValues)\n"
        "            }\n"
        '        }.onFailure { Log.w(TAG, "ensureDedicatedDomesticImsApn skipped", it) }\n'
        "    }"
    )
    s = must_replace(s, old_log_end, new_log_end, "ApnModifier.ensureImsApn")
    p.write_text(s, encoding="utf-8")


def set_variant(repo: Path, variant: str) -> None:
    gradle_file = repo / "app/build.gradle.kts"
    g = gradle_file.read_text(encoding="utf-8")
    if variant == "coexist":
        g = re.sub(r'val applicationIdName = "[^"]+"', 'val applicationIdName = "io.github.vvb2060.ims.voxi"', g, count=1)
        app_label = "Carrier IMS VOXI"
    else:
        g = re.sub(r'val applicationIdName = "[^"]+"', 'val applicationIdName = "io.github.vvb2060.ims.mod"', g, count=1)
        app_label = "Carrier IMS"
    gradle_file.write_text(g, encoding="utf-8")

    for rel in ("app/src/main/res/values/strings.xml", "app/src/main/res/values-zh-rCN/strings.xml"):
        sp = repo / rel
        if sp.exists():
            txt = sp.read_text(encoding="utf-8")
            txt = re.sub(r'<string name="app_name">[^<]+</string>', f'<string name="app_name">{app_label}</string>', txt, count=1)
            sp.write_text(txt, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Apply VOXI QNS Roaming Airplane Mode VoWiFi & Mainland China Dual-SIM patch to carrier-ims-for-pixel"
    )
    ap.add_argument("repo_dir", type=Path, help="Path to cloned carrier-ims-for-pixel repository")
    ap.add_argument("--set-variant", choices=["replace", "coexist"], default=None, help="Optionally switch applicationId & app_name")
    args = ap.parse_args()

    repo = args.repo_dir.resolve()
    if not (repo / "app/build.gradle.kts").exists():
        raise SystemExit(f"Invalid repo_dir: {repo}")

    write_new_files(repo)
    patch_manifest_and_proguard(repo)
    patch_application_kt(repo)
    patch_feature_kt(repo)
    patch_feature_mapper_kt(repo)
    patch_captive_portal_and_shizuku_provider(repo)
    patch_qs_tiles(repo)
    patch_strings(repo)
    patch_view_model_and_activity(repo)
    patch_ims_modifier(repo)
    patch_apn_modifier(repo)
    if args.set_variant:
        set_variant(repo, args.set_variant)
    print(f"VOXI QNS & Mainland China Dual-SIM patch applied cleanly to {repo}" + (f" (variant={args.set_variant})" if args.set_variant else ""))


if __name__ == "__main__":
    main()
