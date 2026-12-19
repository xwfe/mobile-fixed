#!/usr/bin/env python3
"""
Idempotent source patcher for ryfineZ/carrier-ims-for-pixel (Carrier IMS / TurboIMS).
Adds:
  1. Roaming Airplane Mode VoWiFi QNS unlock switch (qns.block_iwlan_in_international_roaming_without_wwan_bool=false)
  2. All-null ITelephony.setCarrierTestOverride clearing so real SIM IMSI/ICCID/GID1 are never wiped to ""
  3. Automatic one-time null-safe CarrierId bounce (23410 -> null) on first apply per boot so QNS reloads loadQnsConfigurations()
  4. Optional variant switching (--set-variant coexist | replace)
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


def patch_strings(repo: Path) -> None:
    entries = [
        (
            "app/src/main/res/values/strings.xml",
            "Roaming Airplane VoWiFi (QNS)",
            "Unblocks Pixel QNS international roaming Wi-Fi Calling in Airplane Mode and reloads QNS safely without wiping SIM IMSI (VOXI / Vodafone UK)",
        ),
        (
            "app/src/main/res/values-zh-rCN/strings.xml",
            "漫游飞行模式 VoWiFi 解锁 (QNS)",
            "解除 Pixel QNS 对国际漫游飞行模式下 Wi-Fi 通话的拦截，并以全 null 安全热重载 QNS 保留真实 SIM IMSI（适配 VOXI / Vodafone UK）",
        ),
    ]
    for rel_path, title, desc in entries:
        p = repo / rel_path
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8")
        if 'name="vowifi_roaming_airplane"' in txt:
            continue
        if "</resources>" not in txt:
            raise RuntimeError(f"[{rel_path}] missing </resources>")
        block = (
            f'    <string name="vowifi_roaming_airplane">{title}</string>\n'
            f'    <string name="vowifi_roaming_airplane_desc">{desc}</string>\n'
            "</resources>"
        )
        p.write_text(txt.replace("</resources>", block, 1), encoding="utf-8")


def patch_view_model_and_activity(repo: Path) -> None:
    vm_path = repo / "app/src/main/java/io/github/vvb2060/ims/viewmodel/MainViewModel.kt"
    vm = vm_path.read_text(encoding="utf-8")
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
    vm_path.write_text(vm, encoding="utf-8")

    act_path = repo / "app/src/main/java/io/github/vvb2060/ims/ui/MainActivity.kt"
    act = act_path.read_text(encoding="utf-8")
    act = must_replace(
        act,
        "enableShow4GForLTE = (mapToDump[Feature.SHOW_4G_FOR_LTE]?.data ?: false) as Boolean,",
        "enableShow4GForLTE = (mapToDump[Feature.SHOW_4G_FOR_LTE]?.data ?: false) as Boolean,\n"
        "                                    enableVoWiFiRoamingAirplane = (mapToDump[Feature.VOWIFI_ROAMING_AIRPLANE]?.data ?: true) as Boolean,",
        "MainActivity.buildBundleArgs",
    )
    act_path.write_text(act, encoding="utf-8")


def patch_ims_modifier(repo: Path) -> None:
    p = repo / "app/src/main/java/io/github/vvb2060/ims/privileged/ImsModifier.kt"
    s = p.read_text(encoding="utf-8")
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
    s = must_replace(
        s,
        '                bundle.putInt("wfc_spn_format_idx_int", 6)\n            }',
        '                bundle.putInt("wfc_spn_format_idx_int", 6)\n'
        "                if (enableVoWiFiRoamingAirplane) {\n"
        "                    bundle.putBoolean(KEY_QNS_BLOCK_IWLAN_INTL_ROAM_NO_WWAN, false)\n"
        "                    bundle.putBoolean(KEY_QNS_SUPPORT_WFC_AIRPLANE, true)\n"
        '                    bundle.putBoolean("carrier_wfc_ims_roaming_available_bool", true)\n'
        '                    bundle.putBoolean("carrier_default_wfc_ims_roaming_enabled_bool", true)\n'
        '                    bundle.putInt("carrier_default_wfc_ims_roaming_mode_int", 2)\n'
        "                }\n"
        "            }",
        "ImsModifier.vowifiKeys",
    )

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
                } else if (!countryMccOverride.isNullOrBlank()) {
                    applyCarrierTestMccOverride(subId, countryMccOverride, countryMncHint)
                } else if (wantsQnsUnblock && !alreadyUnblocked) {
                    reloadQnsCarrierIdSafely(cm, subId, values, preferPersistent)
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

    @Throws(Exception::class)
    private fun reloadQnsCarrierIdSafely(
        cm: CarrierConfigManager,
        subId: Int,
        values: PersistableBundle,
        preferPersistent: Boolean,
    ) {
        val binder = ServiceManager.getService(Context.TELEPHONY_SERVICE) ?: return
        val telephony = ITelephony.Stub.asInterface(ShizukuBinderWrapper(binder)) ?: return
        val currentMccMnc = resolveActiveSubscriptionMccMnc(subId).orEmpty()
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
    ap = argparse.ArgumentParser(description="Apply VOXI QNS Roaming Airplane Mode VoWiFi patch to carrier-ims-for-pixel")
    ap.add_argument("repo_dir", type=Path, help="Path to cloned carrier-ims-for-pixel repository")
    ap.add_argument("--set-variant", choices=["replace", "coexist"], default=None, help="Optionally switch applicationId & app_name")
    args = ap.parse_args()

    repo = args.repo_dir.resolve()
    if not (repo / "app/build.gradle.kts").exists():
        raise SystemExit(f"Invalid repo_dir: {repo}")

    patch_feature_kt(repo)
    patch_feature_mapper_kt(repo)
    patch_strings(repo)
    patch_view_model_and_activity(repo)
    patch_ims_modifier(repo)
    if args.set_variant:
        set_variant(repo, args.set_variant)
    print(f"VOXI QNS patch applied cleanly to {repo}" + (f" (variant={args.set_variant})" if args.set_variant else ""))


if __name__ == "__main__":
    main()
