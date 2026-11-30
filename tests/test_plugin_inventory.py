#!/usr/bin/env python3
"""Offline unit tests for audit/plugin-inventory.

Uses synthetic temporary fixture directories and a stub yabridgectl script.
Verifies 100% read-only behavior: never launches Wine, never loads plugins,
plays no audio, touches no RME device, and never leaks private paths or plugin
names in default text or JSON summaries.
"""
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPT = os.path.join(REPO, "audit", "plugin-inventory")


def load_module():
    loader = SourceFileLoader("plugin_inventory", SCRIPT)
    spec = importlib.util.spec_from_loader("plugin_inventory", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def strict_json_loads(text):
    def _reject_constant(val):
        raise ValueError(f"Non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject_constant)


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write("")


def _mkdir(path):
    os.makedirs(path, exist_ok=True)


class PluginInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-plugin-inv-test-")
        self.home = os.path.join(self.tmp, "fake_home_user")
        self.guard = os.path.join(self.tmp, "guard")
        self.stubbin = os.path.join(self.tmp, "stubbin")
        self.sys_root = os.path.join(self.tmp, "sys")
        os.makedirs(self.home)
        os.makedirs(self.guard)
        os.makedirs(self.stubbin)
        os.makedirs(self.sys_root)

        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()

        # Guard stubs: wine, audio, and device tools must NEVER be executed
        for tool in (
            "wine",
            "wine64",
            "wineserver",
            "yabridge-host.exe",
            "yabridge-host-32.exe",
            "pw-play",
            "pw-cat",
            "pw-record",
            "pw-metadata",
            "adi2",
            "sudo",
            "stress-ng",
        ):
            p = os.path.join(self.guard, tool)
            with open(p, "w") as fh:
                fh.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 99\n')
            os.chmod(p, 0o755)

        self.base_env = {
            "HOME": self.home,
            "PATH": f"{self.guard}:{self.stubbin}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def assert_guard_unused(self):
        with open(self.called) as fh:
            called = fh.read().strip()
        self.assertEqual(called, "", f"Forbidden guard stub(s) executed:\n{called}")

    def run_tool(self, *args, env_extra=None):
        env = dict(self.base_env)
        if env_extra:
            env.update(env_extra)
        return sp.run(
            [SCRIPT, *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def _make_stub_yabridgectl(self, script_body, name="yabridgectl"):
        path = os.path.join(self.stubbin, name)
        with open(path, "w") as fh:
            fh.write("#!/bin/sh\n" + script_body + "\n")
        os.chmod(path, 0o755)
        return path

    def _build_synthetic_native_tree(self):
        """Create synthetic LV2, CLAP, VST3, VST2 directories with realistic layouts."""
        lv2_user = os.path.join(self.home, ".lv2")
        lv2_sys = os.path.join(self.sys_root, "lv2")
        clap_user = os.path.join(self.home, ".clap")
        vst3_user = os.path.join(self.home, ".vst3")
        vst3_sys = os.path.join(self.sys_root, "vst3")
        vst2_user = os.path.join(self.home, ".vst")
        vst2_sys = os.path.join(self.sys_root, "vst")

        # LV2: 2 user bundles + 1 system bundle (internal .so must not be counted)
        _touch(os.path.join(lv2_user, "SynthOne.lv2", "manifest.ttl"))
        _touch(os.path.join(lv2_user, "SynthOne.lv2", "synth.so"))
        _touch(os.path.join(lv2_user, "ReverbTwo.lv2", "reverb.so"))
        _touch(os.path.join(lv2_sys, "EqSystem.lv2", "eq.so"))

        # CLAP: 2 .clap files + 1 .clap bundle dir + 1 yabridge dir (must be skipped)
        _touch(os.path.join(clap_user, "VendorA", "Lead.clap"))
        _touch(os.path.join(clap_user, "Delay.clap"))
        _touch(os.path.join(clap_user, "BundlePlugin.clap", "Contents", "plugin.so"))
        _touch(os.path.join(clap_user, "yabridge", "BridgedClap.clap"))

        # VST3: 2 user bundles + 1 single file + 1 system bundle + yabridge dir (skipped)
        _touch(os.path.join(vst3_user, "SecretNativeSynth.vst3", "Contents", "x86_64-linux", "SecretNativeSynth.so"))
        _touch(os.path.join(vst3_user, "SubVendor", "Chorus.vst3", "Contents", "x86_64-linux", "Chorus.so"))
        _touch(os.path.join(vst3_user, "FlatFile.vst3"))
        _touch(os.path.join(vst3_sys, "SysLimiter.vst3", "Contents", "x86_64-linux", "SysLimiter.so"))
        _touch(os.path.join(vst3_user, "yabridge", "BridgedVst3.vst3", "Contents", "x86_64-linux", "BridgedVst3.so"))

        # VST2: 1 user .so + 2 system .so + yabridge dir (skipped) + stray .vst3 bundle (internal .so ignored)
        _touch(os.path.join(vst2_user, "NativeComp.so"))
        _touch(os.path.join(vst2_user, "yabridge", "BridgedVst2.so"))
        _touch(os.path.join(vst2_user, "StrayBundle.vst3", "Contents", "x86_64-linux", "internal.so"))
        _touch(os.path.join(vst2_sys, "SysGate.so"))
        _touch(os.path.join(vst2_sys, "Nested", "SysFilter.so"))

        return {
            "PLUGIN_INVENTORY_LV2_DIRS": f"{lv2_user}:{lv2_sys}",
            "PLUGIN_INVENTORY_CLAP_DIRS": f"{clap_user}:{os.path.join(self.sys_root, 'missing_clap')}",
            "PLUGIN_INVENTORY_VST3_DIRS": f"{vst3_user}:{vst3_sys}",
            "PLUGIN_INVENTORY_VST2_DIRS": f"{vst2_user}:{vst2_sys}",
        }

    # ------------------------------------------------------------------ CLI safety
    def test_help_flags_exit_0_no_side_effects(self):
        # Put a failing yabridgectl stub to prove --help never invokes it
        yab_log = os.path.join(self.tmp, "yab_called")
        self._make_stub_yabridgectl(f'echo called >> "{yab_log}"\nexit 1')
        for args in (("-h",), ("--help",), ("--help", "--json")):
            with self.subTest(args=args):
                r = self.run_tool(*args)
                self.assertEqual(r.returncode, 0, f"args={args} stderr={r.stderr}")
                self.assertIn("usage: plugin-inventory", r.stdout)
                self.assertEqual(r.stderr, "")
        self.assertFalse(os.path.exists(yab_log), "--help must not invoke yabridgectl")
        self.assert_guard_unused()

    def test_unknown_and_invalid_flags_exit_2_no_side_effects(self):
        yab_log = os.path.join(self.tmp, "yab_called")
        self._make_stub_yabridgectl(f'echo called >> "{yab_log}"\nexit 1')
        bad_cases = [
            ("--no-such-flag",),
            ("--json", "--no-such-flag"),
            ("unexpected-positional",),
            ("--lv2-dir",),
            ("--lv2-dir", ""),
            ("--clap-dir",),
            ("--vst3-dir",),
            ("--vst2-dir",),
            ("--yabridgectl",),
            ("--yabridgectl", ""),
        ]
        for args in bad_cases:
            with self.subTest(args=args):
                r = self.run_tool(*args)
                self.assertEqual(r.returncode, 2, f"args={args} rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
                self.assertEqual(r.stdout, "")
                self.assertIn("usage: plugin-inventory", r.stderr)
        self.assertFalse(os.path.exists(yab_log), "bad flags must not invoke yabridgectl")
        self.assert_guard_unused()

    # ------------------------------------------------------------------ Native scanning
    def test_native_scan_counts_and_skips_yabridge_subdirs(self):
        env_dirs = self._build_synthetic_native_tree()
        env_dirs["PLUGIN_INVENTORY_YABRIDGECTL"] = "none"

        r = self.run_tool("--json", env_extra=env_dirs)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = strict_json_loads(r.stdout)

        self.assertEqual(data["schema"], "omarchy-studio.plugin-inventory.v1")
        self.assertTrue(data["read_only"])
        self.assertEqual(data["native"]["by_format"], {"lv2": 3, "clap": 3, "vst3": 4, "vst2": 3})
        self.assertEqual(data["native"]["total"], 13)
        self.assertEqual(data["native"]["skipped_yabridge_dirs"], 3)
        self.assertEqual(data["yabridge"]["status"], "absent")
        self.assertFalse(data["yabridge"]["available"])
        self.assertEqual(data["totals"], {"native": 13, "bridged": 0, "all": 13})

        # Ensure private paths and plugin names do not leak into JSON
        self.assertNotIn(self.home, r.stdout)
        self.assertNotIn("SecretNativeSynth", r.stdout)
        self.assertNotIn("fake_home_user", r.stdout)
        self.assert_guard_unused()

    def test_cli_dir_flags_override_env_and_deduplicate(self):
        lv2_dir = os.path.join(self.tmp, "cli_lv2")
        _mkdir(os.path.join(lv2_dir, "Alpha.lv2"))
        _mkdir(os.path.join(lv2_dir, "Beta.lv2"))
        link_lv2 = os.path.join(self.tmp, "cli_lv2_link")
        os.symlink(lv2_dir, link_lv2)

        env_extra = {
            "PLUGIN_INVENTORY_LV2_DIRS": "/nonexistent/ignored",
            "PLUGIN_INVENTORY_CLAP_DIRS": "",
            "PLUGIN_INVENTORY_VST3_DIRS": "",
            "PLUGIN_INVENTORY_VST2_DIRS": "",
            "PLUGIN_INVENTORY_YABRIDGECTL": "none",
        }
        r = self.run_tool("--json", "--lv2-dir", lv2_dir, "--lv2-dir", link_lv2, env_extra=env_extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = strict_json_loads(r.stdout)
        self.assertEqual(data["native"]["by_format"], {"lv2": 2, "clap": 0, "vst3": 0, "vst2": 0})
        self.assertEqual(data["native"]["total"], 2)
        self.assertNotIn(lv2_dir, r.stdout)
        self.assert_guard_unused()

    # ------------------------------------------------------------------ yabridgectl parsing & privacy
    def test_yabridgectl_stub_parsing_grouping_warnings_and_privacy(self):
        env_dirs = self._build_synthetic_native_tree()
        custom_yab_target = os.path.join(self.home, ".vst3", "custom_bridge_target")
        _touch(os.path.join(custom_yab_target, "ExtraBridged.vst3", "Contents", "x86_64-linux", "ExtraBridged.so"))

        stub_output = f"""yabridge path: <auto>
VST2 location: '{self.home}/.vst/yabridge'
VST3 location: '{custom_yab_target}'
CLAP location: '{self.home}/.clap/yabridge'

libyabridge-chainloader-vst2.so: '/usr/lib/libyabridge-chainloader-vst2.so' (64-bit)
libyabridge-chainloader-vst3.so: '/usr/lib/libyabridge-chainloader-vst3.so' (64-bit)
libyabridge-chainloader-clap.so: <not found>

yabridge-host.exe: '/usr/bin/yabridge-host.exe'
yabridge-host-32.exe: <not found>

{self.home}/.wine/drive_c/Program Files/Common Files/VST3/
  VendorX/SecretSynthPro.vst3 :: VST3, legacy, 64-bit, synced
  VendorX/SecretPadBundle.vst3 :: VST3, bundle, 64-bit, synced
  VendorY/PendingReverb.vst3 :: VST3, bundle, 64-bit, not synced

{self.home}/.wine/drive_c/Program Files/Steinberg/VstPlugins/
  PrivateComp.dll :: VST2, 64-bit, synced
  Old32BitEq.dll :: VST2, 32-bit, synced

/mnt/storage/MyCustomBottle/drive_c/Program Files/Common Files/CLAP/
  CustomBottleClap.clap :: CLAP, 64-bit, outdated
"""
        stub_path = self._make_stub_yabridgectl(f"cat <<'EOF'\n{stub_output}EOF")

        # Test JSON output
        r_json = self.run_tool("--json", "--yabridgectl", stub_path, env_extra=env_dirs)
        self.assertEqual(r_json.returncode, 0, r_json.stderr)
        data = strict_json_loads(r_json.stdout)

        # Custom yabridge target dir inside ~/.vst3 must NOT be double-counted as native
        self.assertEqual(data["native"]["by_format"]["vst3"], 4)
        self.assertEqual(data["native"]["skipped_yabridge_dirs"], 4)

        yab = data["yabridge"]
        self.assertTrue(yab["available"])
        self.assertEqual(yab["status"], "ok")
        self.assertEqual(yab["total"], 6)
        self.assertEqual(yab["directories_count"], 3)
        self.assertEqual(yab["by_format"], {"vst2": 2, "vst3": 3, "clap": 1})
        self.assertEqual(yab["by_status"], {"not_synced": 1, "outdated": 1, "synced": 4})
        self.assertEqual(yab["by_arch"], {"32-bit": 1, "64-bit": 5})
        self.assertEqual(
            yab["by_path_category"],
            {
                "custom-wine:common-clap": 1,
                "default-wine:common-vst3": 3,
                "default-wine:steinberg-vst2": 2,
            },
        )
        self.assertTrue(yab["host_64_present"])
        self.assertFalse(yab["host_32_present"])
        self.assertEqual(yab["chainloaders"], {"vst2": True, "vst3": True, "clap": False})
        self.assertEqual(data["totals"], {"native": 13, "bridged": 6, "all": 19})
        self.assertEqual(len(data["warnings"]), 2)
        self.assertTrue(any("32-bit" in w for w in data["warnings"]))
        self.assertTrue(any("not in synced state" in w for w in data["warnings"]))

        # Test default text summary
        r_txt = self.run_tool("--yabridgectl", stub_path, env_extra=env_dirs)
        self.assertEqual(r_txt.returncode, 0, r_txt.stderr)
        self.assertIn("Native Linux plugins: 13", r_txt.stdout)
        self.assertIn("Bridged Windows plugins (yabridgectl): 6 across 3 dir(s)", r_txt.stdout)
        self.assertIn("Total plugins: 19 (native: 13, bridged: 6)", r_txt.stdout)
        self.assertIn("default-wine:common-vst3=3", r_txt.stdout)
        self.assertIn("custom-wine:common-clap=1", r_txt.stdout)

        # Privacy: ZERO private paths, bottle names, or plugin names in text OR JSON
        for secret in (
            self.home,
            "fake_home_user",
            "MyCustomBottle",
            "SecretSynthPro",
            "SecretPadBundle",
            "PendingReverb",
            "PrivateComp",
            "Old32BitEq",
            "CustomBottleClap",
            "SecretNativeSynth",
        ):
            self.assertNotIn(secret, r_json.stdout, f"Leaked {secret!r} in --json output")
            self.assertNotIn(secret, r_txt.stdout, f"Leaked {secret!r} in text summary")

        self.assert_guard_unused()

    # ------------------------------------------------------------------ Degradation modes
    def test_degrades_cleanly_when_yabridgectl_absent_or_skipped(self):
        env_dirs = self._build_synthetic_native_tree()
        # PATH with python3 but guaranteed no yabridgectl
        no_yab_bin = os.path.join(self.tmp, "no_yab_bin")
        os.makedirs(no_yab_bin)
        os.symlink(sys.executable, os.path.join(no_yab_bin, "python3"))
        env_no_yab = dict(env_dirs)
        env_no_yab["PATH"] = f"{self.guard}:{no_yab_bin}"

        r_abs = self.run_tool("--json", env_extra=env_no_yab)
        self.assertEqual(r_abs.returncode, 0, r_abs.stderr)
        d_abs = strict_json_loads(r_abs.stdout)
        self.assertEqual(d_abs["yabridge"]["status"], "absent")
        self.assertFalse(d_abs["yabridge"]["available"])
        self.assertEqual(d_abs["totals"]["bridged"], 0)
        self.assertEqual(d_abs["totals"]["native"], 13)

        r_abs_txt = self.run_tool(env_extra=env_no_yab)
        self.assertEqual(r_abs_txt.returncode, 0, r_abs_txt.stderr)
        self.assertIn("absent (yabridgectl not installed)", r_abs_txt.stdout)

        # --no-yabridge skips even when a stub is present
        yab_log = os.path.join(self.tmp, "skip_called")
        stub = self._make_stub_yabridgectl(f'echo called >> "{yab_log}"\nexit 0')
        r_skip = self.run_tool("--json", "--no-yabridge", "--yabridgectl", stub, env_extra=env_dirs)
        self.assertEqual(r_skip.returncode, 0, r_skip.stderr)
        d_skip = strict_json_loads(r_skip.stdout)
        self.assertEqual(d_skip["yabridge"]["status"], "skipped")
        self.assertFalse(os.path.exists(yab_log))
        self.assert_guard_unused()

    def test_degrades_cleanly_when_yabridgectl_fails(self):
        env_dirs = self._build_synthetic_native_tree()
        stub = self._make_stub_yabridgectl(f'echo "failed reading {self.home}/secret.toml" >&2\nexit 1')
        r = self.run_tool("--json", "--yabridgectl", stub, env_extra=env_dirs)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = strict_json_loads(r.stdout)
        self.assertEqual(data["yabridge"]["status"], "error")
        self.assertFalse(data["yabridge"]["available"])
        self.assertIn("error", data["yabridge"])
        self.assertNotIn(self.home, r.stdout, "Error message must scrub HOME")
        self.assertEqual(data["native"]["total"], 13)
        self.assertTrue(any("degraded" in w for w in data["warnings"]))
        self.assert_guard_unused()

    # ------------------------------------------------------------------ Unit tests for helpers
    def test_classify_path_category_cases(self):
        mod = load_module()
        home = "/home/exampleuser"
        cases = [
            (f"{home}/.wine/drive_c/Program Files/Common Files/VST3/", "default-wine:common-vst3"),
            (f"{home}/.wine/drive_c/Program Files/Common Files/CLAP/", "default-wine:common-clap"),
            (f"{home}/.wine/drive_c/Program Files/Steinberg/VstPlugins/", "default-wine:steinberg-vst2"),
            (f"{home}/.wine/drive_c/Program Files/VSTPlugins/", "default-wine:program-files-vst2"),
            (f"{home}/.wine/drive_c/Program Files (x86)/Common Files/VST3/", "default-wine:x86-common-vst3"),
            (f"{home}/.wine/drive_c/Program Files (x86)/VstPlugins/", "default-wine:x86-vst2"),
            (f"{home}/.wine/drive_c/Program Files (x86)/Other/", "default-wine:program-files-x86"),
            (f"{home}/.wine/drive_c/Program Files/CustomVendor/", "default-wine:program-files-other"),
            (f"{home}/.wine/drive_c/CustomRoot/", "default-wine:other"),
            ("/mnt/drive/bottles/studio/drive_c/Program Files/Common Files/VST3/", "custom-wine:common-vst3"),
            ("/mnt/drive/audio/plugins/", "external-mount"),
            ("/usr/local/share/plugins/", "system"),
            (f"{home}/custom-plugins/", "user-home:other"),
            ("/var/tmp/misc", "system"),
            ("relative/dir", "other"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(mod.classify_path_category(raw, home=home), expected)


if __name__ == "__main__":
    unittest.main()
