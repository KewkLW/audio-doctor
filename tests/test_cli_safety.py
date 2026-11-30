#!/usr/bin/env python3
"""Offline safety and portability tests for the audio-doctor kit.

Runs with no audio, no device, no sudo, and no writes to the real HOME.
"""
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def load_script(relpath, modname):
    path = os.path.join(REPO, relpath)
    loader = SourceFileLoader(modname, path)
    spec = importlib.util.spec_from_loader(modname, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class CliHelpAndSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-cli-test-")
        self.home = os.path.join(self.tmp, "home")
        self.guard = os.path.join(self.tmp, "guard")
        os.makedirs(self.home)
        os.makedirs(self.guard)
        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()
        for tool in ("pw-play", "pw-cat", "pw-record", "pw-metadata", "pw-dump", "pw-top", "pactl", "adi2", "sudo", "stress-ng"):
            p = os.path.join(self.guard, tool)
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 1\n')
            os.chmod(p, 0o755)
        self.env = os.environ.copy()
        self.env.update({
            "HOME": self.home,
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
            "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"),
            "PATH": f"{self.guard}:{os.environ.get('PATH', '')}",
        })

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cmd(self, relpath, *args):
        return sp.run([os.path.join(REPO, relpath), *args], env=self.env, capture_output=True, text=True, timeout=15)

    def assert_guard_unused(self):
        with open(self.called) as f:
            called = f.read().strip()
        self.assertEqual(called, "", f"Guard stubs were executed:\n{called}")

    def test_help_flags_exit_0_without_side_effects(self):
        cases = [
            ("audio-doctor", "usage: audio-doctor"),
            ("config-audit", "usage: config-audit"),
            ("whatis", "whatis"),
            ("omarchy-audio-audit", "usage: omarchy-audio-audit"),
            ("omarchy-audio-watch", "omarchy-audio-watch"),
            ("audit/footprint", "usage: footprint"),
            ("audit/pw-err-watch", "usage: pw-err-watch"),
            ("audit/plugin-inventory", "usage: plugin-inventory"),
            ("audit/omarchy-studio-session", "usage: omarchy-studio-session"),
            ("audit/omarchy-studio-rates", "usage: omarchy-studio-rates"),
            ("audit/omarchy-studio-freeze", "usage: omarchy-studio-freeze"),
            ("audit/omarchy-studio-runtime", "usage: omarchy-studio-runtime"),
            ("audit/omarchy-studio-stems", "usage: omarchy-studio-stems"),
            ("audit/plugin-compat-db", "usage: plugin-compat-db"),
            ("omarchy-studio", "usage: omarchy-studio"),
        ]
        for script, expected in cases:
            for flag in ("-h", "--help"):
                with self.subTest(script=script, flag=flag):
                    r = self.run_cmd(script, flag)
                    self.assertEqual(r.returncode, 0, f"{script} {flag} stderr={r.stderr}")
                    self.assertIn(expected, r.stdout)
                    self.assertEqual(r.stderr, "")
        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_unknown_flags_exit_2_without_side_effects(self):
        cases = [
            ("audio-doctor", ("--no-such-flag",)),
            ("audio-doctor", ("--secs",)),
            ("audio-doctor", ("--secs", "0")),
            ("config-audit", ("--no-such-flag",)),
            ("whatis", ("--no-such-flag",)),
            ("omarchy-audio-audit", ("--no-such-flag",)),
            ("omarchy-audio-audit", ("--sudo", "bogus")),
            ("omarchy-audio-watch", ("--no-such-flag",)),
            ("omarchy-audio-watch", ("report",)),
            ("audit/footprint", ("--no-such-flag",)),
            ("audit/footprint", ("compare", "onlyone")),
            ("audit/footprint", ("bad/name",)),
            ("audit/pw-err-watch", ("--no-such-flag",)),
            ("audit/pw-err-watch", ("--count",)),
            ("audit/pw-err-watch", ("--count", "-1")),
            ("audit/pw-err-watch", ("--interval", "0")),
            ("audit/plugin-inventory", ("--no-such-flag",)),
            ("audit/plugin-inventory", ("--lv2-dir",)),
            ("audit/plugin-inventory", ("--yabridgectl", "")),
            ("audit/omarchy-studio-session", ("--no-such-flag",)),
            ("audit/omarchy-studio-session", ("no-such-cmd",)),
            ("audit/omarchy-studio-session", ("unpause",)),
            ("audit/omarchy-studio-rates", ("--no-such-flag",)),
            ("audit/omarchy-studio-rates", ("no-such-cmd",)),
            ("audit/omarchy-studio-rates", ("render", "--dry-run")),
            ("audit/omarchy-studio-freeze", ("--no-such-flag",)),
            ("audit/omarchy-studio-freeze", ("no-such-cmd",)),
            ("audit/omarchy-studio-freeze", ("freeze", "--days", "0")),
            ("audit/omarchy-studio-runtime", ("--no-such-flag",)),
            ("audit/omarchy-studio-runtime", ("--orphan-age", "-1")),
            ("audit/omarchy-studio-runtime", ("--wine",)),
            ("audit/omarchy-studio-stems", ("--no-such-flag",)),
            ("audit/omarchy-studio-stems", ()),
            ("audit/omarchy-studio-stems", ("--bits", "12", "/tmp")),
            ("audit/plugin-compat-db", ("--no-such-flag",)),
            ("audit/plugin-compat-db", ("no-such-cmd",)),
            ("audit/plugin-compat-db", ("diff", "onlyone")),
            ("omarchy-studio", ("--no-such-flag",)),
            ("omarchy-studio", ("no-such-cmd",)),
            ("omarchy-studio", ("install", "--start", "--no-start")),
        ]
        for script, args in cases:
            with self.subTest(script=script, args=args):
                r = self.run_cmd(script, *args)
                self.assertEqual(r.returncode, 2, f"{script} {args}: rc={r.returncode} stdout={r.stdout} stderr={r.stderr}")
                self.assertEqual(r.stdout, "")
                self.assertTrue(r.stderr.strip())
        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_json_smoke_omarchy_studio_and_pw_err_watch(self):
        # omarchy-studio --json smoke checks against an empty sysroot (offline, no guard stubs)
        sysroot = os.path.join(self.tmp, "sysroot")
        os.makedirs(sysroot)
        env_os = self.env.copy()
        env_os["OMARCHY_STUDIO_SYSROOT"] = sysroot

        r = sp.run([os.path.join(REPO, "omarchy-studio"), "--json", "--help"],
                   env=env_os, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout)
        self.assertIn("usage", d)
        self.assertIn("version", d)
        self.assertTrue({"install", "undo", "status", "detect", "doctor", "update"} <= set(d["commands"]))

        for sub, expect_keys in (
            ("status", {"command", "version", "install", "hardware"}),
            ("detect", {"command", "hardware"}),
            ("update", {"command", "version", "git", "migrations"}),
        ):
            with self.subTest(omarchy_studio_json=sub):
                r = sp.run([os.path.join(REPO, "omarchy-studio"), sub, "--json"],
                           env=env_os, capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, 0, f"{sub}: stderr={r.stderr}")
                self.assertEqual(r.stderr, "")
                d = json.loads(r.stdout)
                self.assertEqual(d["command"], sub)
                self.assertTrue(expect_keys <= set(d.keys()), d.keys())

        # audit/pw-err-watch --once --json with stub pw-top and stub lsusb (RME absent)
        pw_stub = os.path.join(self.tmp, "pwstub")
        os.makedirs(pw_stub)
        lsusb_p = os.path.join(pw_stub, "lsusb")
        with open(lsusb_p, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(lsusb_p, 0o755)
        pw_top_p = os.path.join(pw_stub, "pw-top")
        with open(pw_top_p, "w") as f:
            f.write(
                "#!/bin/sh\n"
                "cat <<'EOF'\n"
                "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n"
                "R   40    128  48000  10.0us   5.0us  0.01  0.01    2    S32LE 2 48000 alsa_output.usb-Generic-00.pro-output-0\n"
                "R   41    128  48000  10.0us   5.0us  0.01  0.01    5    S32LE 2 48000 alsa_output.usb-RME_ADI-2_Pro__x-00.pro-output-0\n"
                "EOF\n"
            )
        os.chmod(pw_top_p, 0o755)
        env_pw = self.env.copy()
        env_pw["PATH"] = f"{pw_stub}:{self.env['PATH']}"

        r = sp.run([os.path.join(REPO, "audit/pw-err-watch"), "--once", "--json"],
                   env=env_pw, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout)
        self.assertEqual(d["rme_module"], "off")
        self.assertEqual(d["polls"], 1)
        self.assertEqual(d["total_errors"], 0)
        self.assertEqual(len(d["samples"]), 1)
        self.assertIn("alsa_output.usb-Generic-00.pro-output-0#40", d["nodes"])
        self.assertNotIn("alsa_output.usb-RME_ADI-2_Pro__x-00.pro-output-0#41", d["nodes"])

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_json_smoke_plugin_inventory(self):
        # audit/plugin-inventory --json smoke check: offline, empty dirs, no yabridge / no guard stubs
        env_pi = self.env.copy()
        env_pi.update({
            "PLUGIN_INVENTORY_LV2_DIRS": "",
            "PLUGIN_INVENTORY_CLAP_DIRS": "",
            "PLUGIN_INVENTORY_VST3_DIRS": "",
            "PLUGIN_INVENTORY_VST2_DIRS": "",
        })

        def _reject_constant(val):
            raise ValueError(f"Non-RFC-8259 JSON constant: {val}")

        for args, expect_yab_status in (
            (("--json", "--no-yabridge"), "skipped"),
            (("--json", "--yabridgectl", "none"), "absent"),
        ):
            with self.subTest(args=args):
                r = sp.run([os.path.join(REPO, "audit/plugin-inventory"), *args],
                           env=env_pi, capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, 0, f"{args}: stderr={r.stderr}")
                self.assertEqual(r.stderr, "")
                d = json.loads(r.stdout, parse_constant=_reject_constant)
                self.assertEqual(d["schema"], "omarchy-studio.plugin-inventory.v1")
                self.assertEqual(d["tool"], "audit/plugin-inventory")
                self.assertIs(d["read_only"], True)
                self.assertTrue({"totals", "native", "yabridge", "warnings"} <= set(d.keys()), d.keys())
                self.assertEqual(d["totals"], {"native": 0, "bridged": 0, "all": 0})
                self.assertEqual(d["yabridge"]["status"], expect_yab_status)

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_json_smoke_session_rates_and_compat_db(self):
        # Strict RFC 8259 --json smoke checks for omarchy-studio-session,
        # omarchy-studio-rates, and plugin-compat-db (offline, read-only, no guard stubs).
        def _reject_constant(val):
            raise ValueError(f"Non-RFC-8259 JSON constant: {val}")

        # 1. audit/omarchy-studio-session status --json
        r = self.run_cmd("audit/omarchy-studio-session", "status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.session.v1")
        self.assertEqual(d["command"], "status")
        self.assertIs(d["ok"], True)
        self.assertEqual(d["state"], "off")
        self.assertEqual(d["paused"], [])
        self.assertEqual(d["whitelisted"], [])
        self.assertEqual(d["candidates"], [])

        # 2. audit/omarchy-studio-rates render --json (and apply --dry-run --json)
        r = self.run_cmd("audit/omarchy-studio-rates", "render", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.rates.v1")
        self.assertEqual(d["command"], "render")
        self.assertEqual(d["filename"], "10-studio-rates.conf")
        self.assertEqual(d["default_rate"], 48000)
        self.assertEqual(d["allowed_rates"], [44100, 48000, 88200, 96000, 176400, 192000])
        self.assertIsNone(d["force_rate"])
        self.assertIn("default.clock.allowed-rates", d["content"])

        r = self.run_cmd("audit/omarchy-studio-rates", "apply", "--dry-run", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.rates.v1")
        self.assertEqual(d["command"], "apply")
        self.assertIs(d["ok"], True)
        self.assertIs(d["dry_run"], True)
        self.assertIs(d["changed"], False)
        self.assertIs(d["restarted_pipewire"], False)

        # 3. audit/plugin-compat-db grade --json (and diff --json) with absent DB
        r = self.run_cmd("audit/plugin-compat-db", "grade", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.plugin-compat-db.v1")
        self.assertEqual(d["command"], "grade")
        self.assertIs(d["database_present"], False)
        self.assertEqual(d["graded_plugins"], 0)
        self.assertEqual(d["summary"], {"green": 0, "amber": 0, "red": 0, "untested": None})
        self.assertEqual(d["plugins"], [])

        r = self.run_cmd("audit/plugin-compat-db", "diff", "9.21", "9.22", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.plugin-compat-db.v1")
        self.assertEqual(d["command"], "diff")
        self.assertIs(d["database_present"], False)
        self.assertEqual(d["from_runtime"], "9.21")
        self.assertEqual(d["to_runtime"], "9.22")

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_json_smoke_studio_freeze(self):
        # Strict RFC 8259 --json smoke checks for audit/omarchy-studio-freeze
        # (offline, read-only / dry-run, stubbed pacman, no guard stubs).
        def _reject_constant(val):
            raise ValueError(f"Non-RFC-8259 JSON constant: {val}")

        pac_stub = os.path.join(self.tmp, "pacstub")
        os.makedirs(pac_stub)
        pac_p = os.path.join(pac_stub, "pacman")
        with open(pac_p, "w") as f:
            f.write(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"-Q\" ]; then\n"
                "  printf 'linux 6.12.1-arch1-1\\npipewire 1:1.2.7-1\\nwireplumber 0.5.7-1\\n'\n"
                "  exit 0\n"
                "fi\n"
                "exit 1\n"
            )
        os.chmod(pac_p, 0o755)
        env_fr = self.env.copy()
        env_fr["PATH"] = f"{pac_stub}:{self.env['PATH']}"

        # 1. status --json
        r = sp.run([os.path.join(REPO, "audit/omarchy-studio-freeze"), "status", "--json"],
                   env=env_fr, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.freeze.v1")
        self.assertEqual(d["command"], "status")
        self.assertIs(d["ok"], True)
        self.assertIs(d["freeze"]["present"], False)
        self.assertIs(d["freeze"]["active"], False)
        self.assertIn("audio_stack", d)
        self.assertEqual(d["audio_stack"]["pipewire"], {"pipewire": "1:1.2.7-1"})

        # 2. freeze --days 7 --dry-run --json
        r = sp.run([os.path.join(REPO, "audit/omarchy-studio-freeze"), "freeze", "--days", "7", "--dry-run", "--json"],
                   env=env_fr, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.freeze.v1")
        self.assertEqual(d["command"], "freeze")
        self.assertIs(d["ok"], True)
        self.assertIs(d["dry_run"], True)
        self.assertIs(d["written"], False)
        self.assertIn("advisory_note", d)

        # 3. unfreeze --dry-run --json (no state file)
        r = sp.run([os.path.join(REPO, "audit/omarchy-studio-freeze"), "unfreeze", "--dry-run", "--json"],
                   env=env_fr, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.freeze.v1")
        self.assertEqual(d["command"], "unfreeze")
        self.assertIs(d["ok"], True)
        self.assertIs(d["dry_run"], True)
        self.assertIs(d["was_frozen"], False)
        self.assertIs(d["removed"], False)

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))

    def test_json_smoke_studio_runtime_and_stems(self):
        # Strict RFC 8259 --json smoke checks for audit/omarchy-studio-runtime and
        # audit/omarchy-studio-stems (offline, read-only, no guard stubs).
        import struct
        import wave

        def _reject_constant(val):
            raise ValueError(f"Non-RFC-8259 JSON constant: {val}")

        # 1. audit/omarchy-studio-runtime --json (offline stubs, empty /proc)
        proc = os.path.join(self.tmp, "proc")
        os.makedirs(proc)
        env_rt = self.env.copy()
        env_rt.update({
            "OMARCHY_STUDIO_RUNTIME_WINE": "none",
            "OMARCHY_STUDIO_RUNTIME_YABRIDGECTL": "none",
            "OMARCHY_STUDIO_RUNTIME_PROC": proc,
        })
        r = sp.run([os.path.join(REPO, "audit/omarchy-studio-runtime"), "--json"],
                   env=env_rt, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.runtime.v1")
        self.assertEqual(d["command"], "omarchy-studio-runtime")
        self.assertEqual(d["tool"], "audit/omarchy-studio-runtime")
        self.assertIs(d["read_only"], True)
        self.assertEqual(d["verdict"], "INFO")
        self.assertTrue({"versions", "yabridge_config", "prefixes", "wineservers", "findings", "summary"} <= set(d.keys()), d.keys())
        self.assertEqual(d["versions"]["wine"]["status"], "absent")
        self.assertEqual(d["versions"]["yabridgectl"]["status"], "absent")

        # 2. audit/omarchy-studio-stems --json over two synthetic 16-bit 48kHz stereo WAV stems
        stems_dir = os.path.join(self.tmp, "stems")
        os.makedirs(stems_dir)
        for name in ("kick.wav", "bass.wav"):
            with wave.open(os.path.join(stems_dir, name), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(48000)
                w.writeframes(struct.pack("<hh", 10000, -10000) * 480)
        r = sp.run([os.path.join(REPO, "audit/omarchy-studio-stems"), "--json", stems_dir],
                   env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout, parse_constant=_reject_constant)
        self.assertEqual(d["schema"], "omarchy-studio.stems.v1")
        self.assertEqual(d["tool"], "omarchy-studio-stems")
        self.assertIs(d["read_only"], True)
        self.assertIs(d["summary"]["deliverable"], True)
        self.assertEqual(d["summary"]["stems"], 2)
        self.assertEqual(d["summary"]["errors"], 0)
        self.assertEqual(d["summary"]["sample_rate"], 48000)

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state")))


class AudioWatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.watch = load_script("omarchy-audio-watch", "test_audio_watch_mod")

    def test_pw_errs_tracks_generic_hardware_and_daws_and_gates_rme(self):
        sample = "\n".join([
            "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME",
            "R   40    128  48000  10.0us   5.0us  ???   0.00    0    S32LE 2 48000 alsa_output.usb-Focusrite_Scarlett-00.pro-output-0",
            "R   40    128  48000  10.0us   5.0us  0.01  0.01    3    S32LE 2 48000 alsa_output.usb-Focusrite_Scarlett-00.pro-output-0",
            "R   41    128  48000  10.0us   5.0us  0.01  0.01    7    F32LE 2 48000  + REAPER",
            "R   42    128  48000  10.0us   5.0us  0.01  0.01    9    S32LE 2 48000 alsa_output.usb-RME_ADI-2_Pro__x-00.pro-output-0",
            "R   43    128  48000  10.0us   5.0us  0.01  0.01    4    F32LE 2 48000  + rme_phones",
            "R   44    128  48000  10.0us   5.0us  ???   0.00    0    F32LE 2 48000  + Ardour",
        ])
        off = self.watch.pw_errs(rme=False, out=sample)
        self.assertEqual(off, {
            "alsa_output.usb-Focusrite_Scarlett-00.pro-output-0#40": 3,
            "REAPER#41": 7,
        })
        on = self.watch.pw_errs(rme=True, out=sample)
        self.assertIn("alsa_output.usb-RME_ADI-2_Pro__x-00.pro-output-0#42", on)
        self.assertEqual(on["alsa_output.usb-RME_ADI-2_Pro__x-00.pro-output-0#42"], 9)
        # Unmeasured Ardour row (W/Q == ???) must be skipped
        self.assertNotIn("Ardour#44", on)

    def test_report_html_is_generic_without_gpu(self):
        with tempfile.TemporaryDirectory(prefix="ad-watch-rep-") as d:
            old_dir, old_events = self.watch.DIR, self.watch.EVENTS
            try:
                self.watch.DIR = d
                self.watch.EVENTS = os.path.join(d, "events.jsonl")
                samples = [
                    {"ts": "2026-11-23T10:00:00", "activity": "idle", "gpu": None,
                     "cpu": {"temp": 48.0, "busy_pct": 5.0, "throttle_ms": 0, "avg_mhz": 3200},
                     "nvme": {}, "xruns": 0, "xid": [], "self_cpu_s": 0.01},
                    {"ts": "2026-11-23T10:00:30", "activity": "daw", "gpu": None,
                     "cpu": {"temp": 55.0, "busy_pct": 25.0, "throttle_ms": 0, "avg_mhz": 4100},
                     "nvme": {}, "xruns": 2, "xid": [], "self_cpu_s": 0.01},
                ]
                with open(os.path.join(d, "2026-11-23.jsonl"), "w") as f:
                    for s in samples:
                        f.write(json.dumps(s) + "\n")
                out = os.path.join(d, "report.html")
                self.watch.cmd_report(out, None)
                with open(out) as fh:
                    html = fh.read()
                self.assertIn("Audio watch report", html)
                self.assertIn("PipeWire xruns per sample", html)
                self.assertNotIn("4090", html)
                self.assertNotIn("tensor unlock", html)
                self.assertNotIn("RME/Bitwig", html)
                self.assertNotIn("GPU power", html)
            finally:
                self.watch.DIR, self.watch.EVENTS = old_dir, old_events


class PortabilityAndGatingTests(unittest.TestCase):
    def test_audio_doctor_hardware_handles_missing_proc_and_sysfs(self):
        ad = load_script("audio-doctor", "test_audio_doctor_mod")
        real_open = open

        def fake_open(path, *a, **kw):
            if path == "/proc/asound/cards" or str(path).endswith("/bInterfaceClass"):
                raise OSError("missing")
            return real_open(path, *a, **kw)

        with mock.patch("builtins.open", side_effect=fake_open), \
             mock.patch.object(os, "listdir", return_value=["1-1:1.0"]), \
             mock.patch.object(ad, "run", return_value=""):
            hw = ad.hardware()
        self.assertEqual(hw, {"alsa_cards": [], "usb_audio": [], "bt_connected": []})

    def test_config_audit_skips_duplicate_rme_nodes_when_absent(self):
        ca = load_script("config-audit", "test_config_audit_mod")
        f1 = "/tmp/fake1.conf"
        f2 = "/tmp/fake2.conf"
        fake_data = {"context.modules": [{"args": {"capture.props": {"node.name": "rme_phones"}}}]}
        with mock.patch.object(ca, "conf_files", return_value=[(("pipewire", "pipewire.conf.d", "a.conf"), f1),
                                                               (("pipewire", "pipewire.conf.d", "b.conf"), f2)]), \
             mock.patch.object(ca, "parse", return_value=(fake_data, None)), \
             mock.patch.object(ca, "live_graph", return_value=({}, {}, [], {})), \
             mock.patch.object(ca, "card_profiles", return_value={}):
            findings, _ = ca.audit(dump=[], fix=False, rme=False)
        self.assertFalse(any(f["check"] == "dupes" for f in findings), findings)
        self.assertTrue(any(f["check"] == "rme" and f["message"] == ca.RME_OFF for f in findings), findings)

    def test_keepalive_has_no_adi2_set(self):
        with open(os.path.join(REPO, "modules", "rme-adi2", "bin", "studio-keepalive")) as fh:
            ka = fh.read()
        self.assertNotRegex(ka, r"adi2\s+set")

    def test_audit_sudo_mode_and_pw_top_rme_gating(self):
        audit = load_script("omarchy-audio-audit", "test_audio_audit_mod")
        self.assertEqual(audit.resolve_sudo_mode(None, True), "prompt")
        self.assertEqual(audit.resolve_sudo_mode(None, False), "ntfy")
        self.assertEqual(audit.resolve_sudo_mode("keyring", True), "keyring")

        # Prompt mode runs sudo -v on TTY when uncached, then sudo -n for the helper
        fake_proc = mock.MagicMock()
        calls = []

        def fake_sp_run(cmd, **kw):
            calls.append(cmd)
            if cmd == ["sudo", "-n", "true"]:
                return sp.CompletedProcess(cmd, 1)
            return sp.CompletedProcess(cmd, 0)

        with mock.patch.object(audit.sp, "run", side_effect=fake_sp_run), \
             mock.patch.object(audit.sp, "Popen", return_value=fake_proc) as popen:
            h, err = audit.start_root_helper("/tmp/out", "", "prompt", lambda _: None)
        self.assertIsNone(err)
        self.assertIs(h, fake_proc)
        self.assertEqual(calls, [["sudo", "-n", "true"], ["sudo", "-v"]])
        self.assertEqual(popen.call_args[0][0][:2], ["sudo", "-n"])

        # pw_top hides lingering RME nodes when RME_ON is False
        sample = "\n".join([
            "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME",
            "R   40    128  48000  10.0us   5.0us  0.01  0.01    1    S32LE 2 48000 alsa_output.usb-Focusrite_Scarlett-00.pro-output-0",
            "R   41    128  48000  10.0us   5.0us  0.01  0.01    2    F32LE 2 48000  + rme_phones",
        ])
        audit.RME_ON = False
        with mock.patch.object(audit, "run", return_value=sp.CompletedProcess(["pw-top"], 0, sample, "")):
            rows = audit.pw_top()
        self.assertIn("alsa_output.usb-Focusrite_Scarlett-00.pro-output-0", rows)
        self.assertNotIn("rme_phones", rows)


if __name__ == "__main__":
    unittest.main()
