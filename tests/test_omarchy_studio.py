#!/usr/bin/env python3
"""Offline tests for omarchy-studio.

No audio, no device, no sudo, no writes to the real HOME: every subprocess runs with a scratch HOME and
XDG_* dirs, and with logging stubs first on PATH for everything that could play audio or reach a device
(pw-*, pactl, adi2, sudo, stress-ng, and an lsusb that exits 1 so the RME module reports absent). Each
test that runs the command checks that no stub was called.
"""
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import os
import shutil
import subprocess as sp
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CLI = os.path.join(REPO, "omarchy-studio")
GUARDED = ("pw-play", "pw-cat", "pw-record", "pw-metadata", "pw-dump", "pw-top", "pw-link", "pw-cli",
           "pactl", "wpctl", "adi2", "sudo", "stress-ng", "lsusb")


def load_cli():
    loader = SourceFileLoader("omarchy_studio", CLI)
    spec = importlib.util.spec_from_loader("omarchy_studio", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def tree(root):
    out = []
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            out.append(os.path.relpath(os.path.join(d, n), root))
    return sorted(out)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="os-test-")
        self.home = os.path.join(self.tmp, "home")
        self.guard = os.path.join(self.tmp, "guard")
        os.makedirs(self.home)
        os.makedirs(self.guard)
        self.called = os.path.join(self.tmp, "called")
        open(self.called, "w").close()
        for tool in GUARDED:
            p = os.path.join(self.guard, tool)
            write(p, f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 1\n')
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
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args, exe=CLI, timeout=120):
        return sp.run([exe, *args], env=self.env, capture_output=True, text=True, stdin=sp.DEVNULL, timeout=timeout)

    def guard_calls(self, allow=()):
        with open(self.called) as f:
            lines = [ln for ln in f.read().splitlines() if ln.split()[0] not in allow]
        return lines


class CliUsageTests(Scratch):
    def test_help_forms_exit_0_and_list_every_command(self):
        for args in (["--help"], ["-h"], ["help"], [], ["status", "--help"], ["install", "-h"]):
            r = self.cli(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            for c in ("install", "undo", "status", "detect", "first-run", "doctor", "update", "--json", "--install-deps",
                      "--dry-run", "--no-audio"):
                self.assertIn(c, r.stdout, args)
        r = self.cli("--json", "--help")
        self.assertEqual(r.returncode, 0)
        d = json.loads(r.stdout)
        self.assertEqual(set(d["commands"]) >= {"install", "undo", "status", "doctor", "update", "detect"}, True)
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(), [])

    def test_unknown_flags_and_commands_exit_2_without_side_effects(self):
        cases = [["--bogus"], ["bogus"], ["install", "--bogus"], ["install", "--start", "--no-start"],
                 ["undo", "--force"], ["status", "--all"], ["detect", "-x"], ["doctor", "--fix"],
                 ["doctor", "--tone"], ["update", "--fetch"], ["--json", "install", "--nope"],
                 ["install", "--bindir", "/tmp"], ["undo", "extra"],
                 ["first-run", "--bogus"], ["first-run", "--dry-run"], ["first-run", "extra"], ["detect", "--no-audio"],
                 ["install", "--dry-run"], ["install", "--no-audio"], ["install", "--first-run", "--bogus"],
                 ["install", "--install-deps", "--json"], ["--json", "install", "--install-deps", "--force"],
                 ["install", "--install-deps", "--yes"], ["status", "--install-deps"], ["update", "--dry-run"]]
        for args in cases:
            r = self.cli(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("usage:", r.stderr, args)
            self.assertNotIn("Traceback", r.stderr, args)
            self.assertEqual(r.stdout, "", args)
            # nothing ran: no install manifest, nothing at all in the scratch HOME, no stub called
            self.assertEqual(tree(self.home), [], args)
        self.assertEqual(self.guard_calls(), [])

    def test_parse_args_order_free_json(self):
        m = load_cli()
        self.assertEqual(m.parse_args(["status", "--json"])[:3], ("status", set(), True))
        self.assertEqual(m.parse_args(["--json", "doctor", "--audit"])[:3], ("doctor", {"--audit"}, True))
        self.assertEqual(m.parse_args(["install", "--force", "--link"])[1], {"--force", "--link"})
        self.assertEqual(m.parse_args(["first-run", "--no-audio", "--json"])[:3], ("first-run", {"--no-audio"}, True))
        self.assertEqual(m.parse_args(["--json", "install", "--install-deps", "--dry-run"])[1], {"--install-deps", "--dry-run"})
        self.assertEqual(m.parse_args(["install", "--first-run", "--no-audio"])[1], {"--first-run", "--no-audio"})


class FixtureTree:
    """A fake /proc and /sys tree under self.root (serials in the fixture are made up)."""

    def f(self, rel, text):
        write(os.path.join(self.root, rel), text)

    def pci(self, addr, cls, vendor="0x8086"):
        self.f(f"sys/bus/pci/devices/{addr}/class", cls + "\n")
        self.f(f"sys/bus/pci/devices/{addr}/vendor", vendor + "\n")
        return os.path.join(self.root, "sys", "bus", "pci", "devices", addr)

    def link(self, target, rel):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        os.symlink(target, p)

    def hybrid_intel(self):
        self.f("proc/asound/cards",
               " 0 [Iface00000000  ]: USB-Audio - Studio Iface (00000000)\n"
               "                      Acme Studio Iface (00000000) at usb-0000:00:14.0-2, high speed\n"
               " 1 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
               "                      HDA Intel PCH at 0x6000000000 irq 200\n"
               " 2 [NVidia         ]: HDA-Intel - HDA NVidia\n"
               "                      HDA NVidia at 0x70000000 irq 17\n")
        self.f("proc/asound/card0/usbid", "1235:8210\n")
        os.makedirs(os.path.join(self.root, "proc/asound/card1"))
        os.makedirs(os.path.join(self.root, "proc/asound/card2"))
        self.link(self.pci("0000:00:1f.3", "0x040300"), "sys/class/sound/card1/device")
        self.pci("0000:01:00.0", "0x030000", "0x10de")
        self.link(self.pci("0000:01:00.1", "0x040300", "0x10de"), "sys/class/sound/card2/device")
        self.f("proc/cpuinfo", "processor\t: 0\nmodel name\t: Test CPU  Model   X\n")
        self.f("sys/devices/system/cpu/online", "0-5\n")
        self.f("sys/devices/cpu_core/cpus", "0-3\n")
        self.f("sys/devices/cpu_atom/cpus", "4-5\n")
        for c, sib in ((0, "0-1"), (1, "0-1"), (2, "2-3"), (3, "2-3"), (4, "4"), (5, "5")):
            self.f(f"sys/devices/system/cpu/cpu{c}/topology/core_cpus_list", sib + "\n")
            self.f(f"sys/devices/system/cpu/cpu{c}/cpufreq/cpuinfo_max_freq", ("5000000" if c < 4 else "3000000") + "\n")
        self.f("sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "performance\n")
        self.f("sys/devices/system/cpu/smt/active", "1\n")
        gpu = os.path.join(self.root, "sys", "bus", "pci", "devices", "0000:01:00.0")
        self.f("sys/bus/pci/devices/0000:01:00.0/device", "0x2684\n")
        self.f("sys/bus/pci/devices/0000:01:00.0/boot_vga", "1\n")
        os.makedirs(os.path.join(self.root, "sys/bus/pci/drivers/nvidia"))
        os.symlink(os.path.join(self.root, "sys/bus/pci/drivers/nvidia"), os.path.join(gpu, "driver"))
        self.link(gpu, "sys/class/drm/card0/device")
        os.makedirs(os.path.join(self.root, "sys/class/drm/card0-DP-1"))

    def rme_and_pch(self):
        self.f("proc/asound/cards",
               " 0 [Pro00000000    ]: USB-Audio - ADI-2 Pro (00000000)\n"
               "                      RME ADI-2 Pro (00000000) at usb-0000:00:14.0-2, high speed\n"
               " 1 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
               "                      HDA Intel PCH at 0x6000000000 irq 200\n")
        self.f("proc/asound/card0/usbid", "2a39:3fd2\n")
        os.makedirs(os.path.join(self.root, "proc/asound/card1"))
        self.link(self.pci("0000:00:1f.3", "0x040300"), "sys/class/sound/card1/device")
        self.f("sys/devices/system/cpu/online", "0-1\n")


class HardwareFixtureTests(FixtureTree, unittest.TestCase):
    """detect_* against a fake /proc and /sys tree (serials in the fixture are made up)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="os-hw-")
        self.m = load_cli()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_hybrid_intel_with_usb_interface(self):
        self.hybrid_intel()
        hw = self.m.detect_hardware(self.root)
        a = hw["audio"]
        self.assertEqual([c["index"] for c in a], [0, 1, 2])
        self.assertEqual(a[0]["bus"], "usb")
        self.assertEqual(a[0]["usb_id"], "1235:8210")
        self.assertEqual(a[0]["vendor"], "Focusrite")
        self.assertEqual(a[0]["name"], "Acme Studio Iface")   # serial and USB path stripped
        self.assertEqual(a[1]["kind"], "onboard")
        self.assertEqual(a[2]["kind"], "gpu hdmi/dp audio")
        self.assertNotIn("00000000", json.dumps(hw))
        cpu = hw["cpu"]
        self.assertTrue(cpu["hybrid"])
        self.assertEqual(cpu["model"], "Test CPU Model X")
        self.assertEqual(cpu["logical_cpus"], 6)
        p, e = cpu["groups"]
        self.assertEqual((p["type"], p["cpus"], p["physical_cores"], p["logical"], p["max_mhz"]), ("P-core", "0-3", 2, 4, 5000))
        self.assertEqual((e["type"], e["cpus"], e["physical_cores"], e["logical"], e["max_mhz"]), ("E-core", "4-5", 2, 2, 3000))
        self.assertEqual(hw["gpu"], [{"card": "card0", "vendor": "NVIDIA", "driver": "nvidia", "pci": "0000:01:00.0", "boot_vga": True}])
        self.assertTrue(any("P-cores are cpus 0-3" in n for n in hw["notes"]))

    def test_non_hybrid_cpu_and_no_usb_interface(self):
        self.f("proc/asound/cards", " 0 [Generic        ]: HDA-Intel - HD-Audio Generic\n"
                                    "                      HD-Audio Generic at 0xfc000000 irq 80\n")
        os.makedirs(os.path.join(self.root, "proc/asound/card0"))
        self.link(self.pci("0000:0a:00.6", "0x040300", "0x1022"), "sys/class/sound/card0/device")
        self.f("sys/devices/system/cpu/online", "0-3\n")
        hw = self.m.detect_hardware(self.root)
        self.assertEqual(hw["cpu"]["hybrid"], False)
        self.assertEqual([g["type"] for g in hw["cpu"]["groups"]], ["core"])
        self.assertEqual(hw["cpu"]["groups"][0]["logical"], 4)
        self.assertEqual(hw["audio"][0]["kind"], "onboard")
        self.assertTrue(any("No USB audio interface" in n for n in hw["notes"]))

    def test_empty_system_reports_none_without_errors(self):
        hw = self.m.detect_hardware(self.root)
        self.assertEqual(hw["audio"], [])
        self.assertEqual(hw["gpu"], [])
        self.assertEqual(hw["cpu"]["logical_cpus"], 0)
        self.assertTrue(any("No ALSA sound card" in n for n in hw["notes"]))
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.m.print_hardware(hw)
        out = buf.getvalue()
        self.assertIn("none found", out)
        for word in ("RME", "ADI", "rror", "Traceback"):
            self.assertNotIn(word, out)

    def test_cli_on_a_machine_without_the_rme(self):
        # The command itself, end to end, on a fixture machine with no RME: clean report, exit 0.
        self.hybrid_intel()
        home = os.path.join(self.root, "scratch-home")
        os.makedirs(home)
        env = {**os.environ, "OMARCHY_STUDIO_SYSROOT": self.root, "HOME": home,
               "XDG_DATA_HOME": os.path.join(home, "share"), "XDG_CONFIG_HOME": os.path.join(home, "cfg")}
        for args in (["detect"], ["status"], ["--json", "detect"], ["status", "--json"]):
            r = sp.run([CLI, *args], env=env, capture_output=True, text=True, stdin=sp.DEVNULL, timeout=60)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertEqual(r.stderr, "", args)
            for word in ("RME", "ADI-2", "Traceback", "rror", "00000000"):
                self.assertNotIn(word, r.stdout, (args, word))
            if "--json" in args:
                hw = json.loads(r.stdout)["hardware"]
                self.assertEqual([c["name"] for c in hw["audio"]], ["Acme Studio Iface", "HDA Intel PCH", "HDA NVidia"])
                self.assertEqual([g["type"] for g in hw["cpu"]["groups"]], ["P-core", "E-core"])
            else:
                self.assertIn("P-core  cpus 0-3", r.stdout)
                self.assertIn("card0: NVIDIA", r.stdout)
        self.assertEqual(os.listdir(home), [])

    def test_rme_card_is_gated_on_the_module_detect(self):
        # An ADI-2 card in /proc/asound shows only while modules/rme-adi2/detect says present (lsusb stub).
        self.rme_and_pch()
        stub = os.path.join(self.root, "stub")
        home = os.path.join(self.root, "scratch-home")
        os.makedirs(home)
        for present, want in ((False, ["HDA Intel PCH"]), (True, ["RME ADI-2 Pro", "HDA Intel PCH"])):
            write(os.path.join(stub, "lsusb"), f"#!/bin/sh\nexit {0 if present else 1}\n")
            os.chmod(os.path.join(stub, "lsusb"), 0o755)
            env = {**os.environ, "OMARCHY_STUDIO_SYSROOT": self.root, "HOME": home, "PATH": f"{stub}:{os.environ['PATH']}",
                   "XDG_DATA_HOME": os.path.join(home, "share"), "XDG_CONFIG_HOME": os.path.join(home, "cfg")}
            for args in (["detect"], ["status"], ["detect", "--json"], ["--json", "status"]):
                r = sp.run([CLI, *args], env=env, capture_output=True, text=True, stdin=sp.DEVNULL, timeout=60)
                self.assertEqual((r.returncode, r.stderr), (0, ""), (present, args))
                self.assertNotIn("00000000", r.stdout)
                if not present:
                    for word in ("RME", "ADI-2", "2a39", "rror"):
                        self.assertNotIn(word, r.stdout, (args, word))
                if "--json" in args:
                    self.assertEqual([c["name"] for c in json.loads(r.stdout)["hardware"]["audio"]], want, args)
                else:
                    self.assertEqual("ADI-2" in r.stdout, present, args)

    def test_cpulist_and_serial_cleaning(self):
        self.assertEqual(self.m.parse_cpulist("0-2,5,7-8"), [0, 1, 2, 5, 7, 8])
        self.assertEqual(self.m.parse_cpulist("junk"), [])
        self.assertEqual(self.m.fmt_cpulist([0, 1, 2, 5, 7, 8]), "0-2,5,7-8")
        self.assertEqual(self.m.clean_name("Box Pro (12345678) at usb-0000:00:14.0-2, high speed"), "Box Pro")
        self.assertEqual(self.m.clean_name("Thing (Rev A)"), "Thing (Rev A)")


class LiveReadOnlyTests(Scratch):
    """status / detect / doctor on this machine: read only, with every audio and device tool stubbed."""

    def test_detect_and_status_json(self):
        for _ in range(2):
            r = self.cli("detect", "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            hw = json.loads(r.stdout)["hardware"]
            self.assertEqual(set(hw), {"audio", "cpu", "gpu", "notes"})
            self.assertGreater(hw["cpu"]["logical_cpus"], 0)
            r = self.cli("--json", "status")
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads(r.stdout)
            self.assertFalse(d["install"]["installed"])
            self.assertEqual(set(d["hardware"]), {"audio", "cpu", "gpu", "notes"})
            r = self.cli("status")
            self.assertEqual(r.returncode, 0, r.stderr)
            for s in ("Installed: no", "Audio interfaces:", "CPU:", "GPU:"):
                self.assertIn(s, r.stdout)
            self.assertNotIn("Traceback", r.stderr)
            # the lsusb stub makes the RME module's detect say absent: nothing about the ADI-2 is shown
            self.assertNotIn("ADI-2", r.stdout)
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])

    def test_doctor_audit_json_is_one_document(self):
        r = self.cli("doctor", "--audit", "--json")
        self.assertIn(r.returncode, (0, 1), r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["command"], "doctor")
        self.assertIn("files", d["config_audit"]["report"])
        self.assertNotIn("audio_doctor", d)
        # config-audit reads the live graph (pw-dump, pactl list) and lsusb; nothing that plays or writes
        calls = self.guard_calls(allow=("lsusb", "pw-dump"))
        self.assertEqual([c for c in calls if not c.startswith(("pactl -f json list ", "pactl list "))], [], calls)

    def test_doctor_runs_both_tools_and_never_passes_fix_or_tone(self):
        # A copy of the CLI next to stub tools: REPO resolves to the copy's directory.
        fake = os.path.join(self.tmp, "kit")
        os.makedirs(fake)
        shutil.copy(CLI, os.path.join(fake, "omarchy-studio"))
        log = os.path.join(self.tmp, "tools.log")
        for name in ("audio-doctor", "config-audit"):
            write(os.path.join(fake, name),
                  f'#!/bin/sh\necho "{name} $*" >>"{log}"\n'
                  'case " $* " in *" --json "*) echo \'{"findings": [{"severity": "WARN"}], "files": []}\' ;; *) echo report ;; esac\n')
            os.chmod(os.path.join(fake, name), 0o755)
        exe = os.path.join(fake, "omarchy-studio")
        r = self.cli("doctor", exe=exe)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("== audio-doctor", r.stdout)
        self.assertIn("== config-audit", r.stdout)
        r = self.cli("doctor", "--json", exe=exe)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(set(d) - {"command", "exit"}, {"audio_doctor", "config_audit"})
        r = self.cli("doctor", "--audit", exe=exe)
        with open(log) as f:
            calls = f.read().splitlines()
        self.assertEqual(calls, ["audio-doctor ", "config-audit ", "audio-doctor --json", "config-audit --json", "config-audit "])
        # a BREAK finding makes doctor --json exit 1
        write(os.path.join(fake, "config-audit"), '#!/bin/sh\necho \'{"findings": [{"severity": "BREAK"}], "files": []}\'\n')
        r = self.cli("doctor", "--audit", "--json", exe=exe)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["exit"], 1)
        self.assertEqual(self.guard_calls(), [])

    def test_doctor_exits_1_on_audio_doctor_break_in_text_and_json_modes(self):
        # Standalone audio-doctor exits 0 even on BREAK; omarchy-studio doctor must exit 1 in both text and --json modes.
        fake = os.path.join(self.tmp, "kit-break")
        os.makedirs(fake)
        shutil.copy(CLI, os.path.join(fake, "omarchy-studio"))
        exe = os.path.join(fake, "omarchy-studio")
        ad = os.path.join(fake, "audio-doctor")
        ca = os.path.join(fake, "config-audit")
        write(ca, '#!/bin/sh\ncase " $* " in *" --json "*) echo \'{"ok": true, "findings": [], "files": []}\' ;; *) echo "config ok" ;; esac\n')
        os.chmod(ca, 0o755)

        # Case 1: audio-doctor exits 0 with BREAK in both text and JSON output
        write(ad,
              '#!/bin/sh\n'
              'case " $* " in\n'
              '  *" --json "*) echo \'{"verdict": "BROKEN at sink: sink muted", "ok": false, "findings": [{"severity": "BREAK", "hop": "sink", "message": "sink muted"}]}\' ;;\n'
              '  *) printf "VERDICT: BROKEN at sink: sink muted\\n  [BREAK] sink     sink muted\\n" ;;\n'
              'esac\n'
              'exit 0\n')
        os.chmod(ad, 0o755)

        r = self.cli("doctor", exe=exe)
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))
        self.assertIn("VERDICT: BROKEN at sink: sink muted", r.stdout)
        self.assertIn("config ok", r.stdout)

        r = self.cli("doctor", "--json", exe=exe)
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))
        d = json.loads(r.stdout)
        self.assertEqual(d["exit"], 1)
        self.assertEqual(d["audio_doctor"]["exit"], 0)
        self.assertFalse(d["audio_doctor"]["report"]["ok"])

        # Case 2: JSON ok=false without findings still exits 1
        write(ad, '#!/bin/sh\necho \'{"verdict": "BROKEN at routing: unlinked", "ok": false, "findings": []}\'\nexit 0\n')
        r = self.cli("doctor", "--json", exe=exe)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["exit"], 1)

        # Case 3: JSON BROKEN verdict alone (without ok or findings) still exits 1
        write(ad, '#!/bin/sh\necho \'{"verdict": "BROKEN at device: fault"}\'\nexit 0\n')
        r = self.cli("doctor", "--json", exe=exe)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["exit"], 1)

        # Case 4: audio-doctor exits 0 with no BREAK (WARN only) -> both text and --json exit 0
        write(ad,
              '#!/bin/sh\n'
              'case " $* " in\n'
              '  *" --json "*) echo \'{"verdict": "no break found in the chain", "ok": true, "findings": [{"severity": "WARN", "hop": "sink", "message": "low headroom"}]}\' ;;\n'
              '  *) printf "VERDICT: no break found in the chain\\n  [WARN ] sink     low headroom\\n" ;;\n'
              'esac\n'
              'exit 0\n')
        r = self.cli("doctor", exe=exe)
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertIn("VERDICT: no break found in the chain", r.stdout)

        r = self.cli("doctor", "--json", exe=exe)
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertEqual(json.loads(r.stdout)["exit"], 0)
        self.assertEqual(self.guard_calls(), [])

    def test_emit_enforces_strict_rfc8259_allow_nan_false(self):
        import contextlib
        import io
        m = load_cli()
        for bad in (float("nan"), float("inf"), float("-inf")):
            buf = io.StringIO()
            with self.assertRaises(ValueError), contextlib.redirect_stdout(buf):
                m.emit(True, {"value": bad})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.emit(True, {"ok": True, "value": 1.5, "empty": None})
        parsed = json.loads(buf.getvalue(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
        self.assertEqual(parsed, {"ok": True, "value": 1.5, "empty": None})

        # A child tool returning non-RFC-8259 NaN/Infinity JSON is reported as an error cleanly, never a traceback.
        fake = os.path.join(self.tmp, "kit-nan")
        os.makedirs(fake)
        shutil.copy(CLI, os.path.join(fake, "omarchy-studio"))
        exe = os.path.join(fake, "omarchy-studio")
        write(os.path.join(fake, "config-audit"), '#!/bin/sh\necho \'{"ok": true, "level": NaN, "findings": []}\'\nexit 0\n')
        os.chmod(os.path.join(fake, "config-audit"), 0o755)
        r = self.cli("doctor", "--audit", "--json", exe=exe)
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))
        self.assertNotIn("Traceback", r.stderr)
        d = json.loads(r.stdout, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
        self.assertEqual(d["exit"], 1)
        self.assertIn("error", d["config_audit"])
        self.assertEqual(self.guard_calls(), [])


class InstallUndoTests(Scratch):
    """install / undo through omarchy-studio in a scratch HOME: the link goes in and comes out again."""

    def test_install_status_undo_roundtrip(self):
        seed = os.path.join(self.home, ".local", "state", "omarchy-studio", "watch", "keep.jsonl")
        write(seed, "user data\n")
        before = tree(self.home)
        link = os.path.join(self.home, ".local", "bin", "omarchy-studio")
        for n in range(2):   # install twice: safe to run again
            r = self.cli("install", "--no-start", timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
            self.assertIn("Done.", r.stdout)
            self.assertIn("first-run hardware report", r.stdout)
            self.assertIn("CPU:", r.stdout)
            self.assertTrue(os.path.islink(link))
            self.assertEqual(os.readlink(link), CLI)
        # the installed link finds its checkout and reports itself installed
        r = self.cli("--json", "status", exe=link)
        self.assertEqual(r.returncode, 0, r.stderr)
        st = json.loads(r.stdout)["install"]
        self.assertTrue(st["installed"])
        self.assertEqual(st["source"], REPO)
        cmds = {c["name"]: c for c in st["commands"]}
        self.assertEqual(cmds["omarchy-studio"], {"name": "omarchy-studio", "kind": "link", "state": "ok"})
        for k in ("audio-doctor", "config-audit", "whatis", "omarchy-audio-audit", "omarchy-audio-watch", "footprint"):
            self.assertEqual(cmds[k]["state"], "ok", k)
        self.assertIsNotNone(st["unit"])
        self.assertIsNone(st["unit"]["active"])   # a scratch unit dir is never loaded by systemd
        r = self.cli("undo", exe=link, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        self.assertFalse(os.path.lexists(link))
        self.assertEqual(tree(self.home), before)   # only the seeded user data is left
        r = self.cli("undo")   # nothing left to remove
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Nothing to remove", r.stdout)
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])

    def test_install_json_does_not_prompt(self):
        r = self.cli("--json", "install", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:])
        d = json.loads(r.stdout)
        self.assertEqual(d["exit"], 0)
        self.assertIn("not started", d["output"])
        self.assertIn("cpu", d["hardware"])
        r = self.cli("--json", "undo", timeout=300)
        self.assertEqual(json.loads(r.stdout)["exit"], 0)
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])

    def test_installed_status_gates_module_rows_on_detect(self):
        # REVIEW.md rule 2: installed on a machine where modules/rme-adi2/detect says absent, status shows
        # zero RME lines or entries; with detect present, the module row is back.
        r = self.cli("install", "--no-start", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        with open(os.path.join(self.home, ".local", "share", "audio-doctor", "install-manifest")) as f:
            self.assertIn("\trme-adi2", f.read())   # the manifest does list the module
        stub = os.path.join(self.tmp, "stub")
        lsusb = os.path.join(stub, "lsusb")
        for present in (False, True):
            if present:   # an lsusb that finds the ADI-2 (detect reads lsusb -d only)
                write(lsusb, f'#!/bin/sh\necho "lsusb $*" >>"{self.called}"\nexit 0\n')
                os.chmod(lsusb, 0o755)
                self.env["PATH"] = f"{stub}:{self.env['PATH']}"
            r = self.cli("status")
            self.assertEqual((r.returncode, r.stderr), (0, ""), present)
            self.assertIn("Installed: yes", r.stdout)
            self.assertEqual("module rme-adi2" in r.stdout, present, r.stdout)
            if not present:
                for word in ("rme-adi2", "RME", "ADI-2", "2a39"):
                    self.assertNotIn(word, r.stdout, word)
            r = self.cli("status", "--json")
            self.assertEqual((r.returncode, r.stderr), (0, ""), present)
            d = json.loads(r.stdout)
            self.assertTrue(d["install"]["installed"])
            names = [m["name"] for m in d["install"]["modules"]]
            self.assertEqual(names, ["rme-adi2"] if present else [], present)
            if present:
                self.assertEqual(d["install"]["modules"], [{"name": "rme-adi2", "present": True}])
            else:
                for word in ("rme-adi2", "RME", "ADI-2", "2a39"):
                    self.assertNotIn(word, r.stdout, word)
        r = self.cli("undo", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:])
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])

    def test_tilde_only_rewrites_whole_home_components(self):
        m = load_cli()
        self.assertEqual(m.tilde("/h/u", "/h/u"), "~")
        self.assertEqual(m.tilde("/h/u/x and /h/u", "/h/u"), "~/x and ~")
        self.assertEqual(m.tilde("/h/user2/x", "/h/u"), "/h/user2/x")
        self.assertEqual(m.tilde("/h/u.bak", "/h/u"), "/h/u.bak")


class UpdateTests(Scratch):
    def setUp(self):
        super().setUp()
        self.m = load_cli()
        self.genv = {"HOME": self.home}

    def test_migrations_apply_in_order_once_and_stop_at_failure(self):
        ran = []
        reg = [
            {"id": "202612020000-b", "summary": "second", "run": lambda e: ran.append("b") or True},
            {"id": "202612010000-a", "summary": "first", "run": lambda e: ran.append("a") or True},
        ]
        st = self.m.migration_state(self.genv, reg)
        self.assertEqual([p["id"] for p in st["pending"]], ["202612010000-a", "202612020000-b"])
        applied, failed = self.m.apply_migrations(self.genv, reg, log=lambda s: None)
        self.assertEqual((applied, failed, ran), (["202612010000-a", "202612020000-b"], None, ["a", "b"]))
        mdir = os.path.join(self.home, ".local", "state", "omarchy-studio", "migrations")
        self.assertEqual(sorted(os.listdir(mdir)), ["202612010000-a", "202612020000-b"])
        self.assertEqual(self.m.apply_migrations(self.genv, reg, log=lambda s: None), ([], None))
        self.assertEqual(ran, ["a", "b"])

        def boom(e):
            raise RuntimeError("disk on fire")
        reg += [{"id": "202612030000-c", "run": boom}, {"id": "202612040000-d", "run": lambda e: True}]
        applied, failed = self.m.apply_migrations(self.genv, reg, log=lambda s: None)
        self.assertEqual((applied, failed), ([], "202612030000-c"))
        self.assertEqual(sorted(os.listdir(mdir)), ["202612010000-a", "202612020000-b"])
        self.assertEqual([p["id"] for p in self.m.migration_state(self.genv, reg)["pending"]],
                         ["202612030000-c", "202612040000-d"])

    def test_unwritable_migrations_dir_is_a_reported_failure_not_a_traceback(self):
        state = os.path.join(self.home, ".local", "state")
        write(os.path.join(state, "omarchy-studio"), "a file where the state dir should be\n")
        logs = []
        reg = [{"id": "202612010000-a", "run": lambda e: True}, {"id": "202612020000-b", "run": lambda e: True}]
        self.assertEqual(self.m.apply_migrations(self.genv, reg, log=logs.append), ([], "202612010000-a"))
        self.assertTrue(any("could not record 202612010000-a" in ln for ln in logs), logs)

    def test_update_cli_reports_and_apply_with_empty_registry_writes_nothing(self):
        r = self.cli("update")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Migrations: 0 registered", r.stdout)
        r = self.cli("update", "--apply", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["version"], d["applied_now"], d["failed"]), (self.m.VERSION, [], None))
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(), [])

    def test_git_state_without_fetch(self):
        nogit = os.path.join(self.tmp, "plain")
        os.makedirs(nogit)
        os.environ["GIT_CEILING_DIRECTORIES"] = self.tmp
        try:
            self.assertEqual(self.m.git_state(nogit), {"git": False})
        finally:
            del os.environ["GIT_CEILING_DIRECTORIES"]
        genv = {**self.env, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        up, wk = os.path.join(self.tmp, "up"), os.path.join(self.tmp, "wk")

        def git(*a, cwd):
            sp.run(["git", *a], cwd=cwd, env=genv, check=True, capture_output=True)
        os.makedirs(up)
        git("init", "-q", "-b", "main", cwd=up)
        write(os.path.join(up, "f"), "1\n")
        git("add", "f", cwd=up)
        git("commit", "-qm", "one", cwd=up)
        git("clone", "-q", up, wk, cwd=self.tmp)
        write(os.path.join(up, "f"), "2\n")
        git("commit", "-qam", "two", cwd=up)
        git("fetch", "-q", cwd=wk)
        st = self.m.git_state(wk)
        self.assertEqual((st["git"], st["branch"], st["upstream"], st["behind"], st["ahead"], st["dirty"]),
                         (True, "main", "origin/main", 1, 0, False))
        write(os.path.join(wk, "f"), "local\n")
        self.assertTrue(self.m.git_state(wk)["dirty"])
        git("checkout", "-q", "--detach", "HEAD", cwd=wk)
        st = self.m.git_state(wk)
        self.assertEqual((st["branch"], st["upstream"]), (None, None))


class FirstRunTests(FixtureTree, Scratch):
    """first-run on a fixture machine (OMARCHY_STUDIO_SYSROOT), with every audio and device tool stubbed."""

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)
        self.env["OMARCHY_STUDIO_SYSROOT"] = self.root

    def studio_box(self):
        self.hybrid_intel()
        usbdev = os.path.join(self.root, "sys/devices/pci0000:00/0000:00:14.0/usb1/1-2")
        os.makedirs(os.path.join(usbdev, "1-2:1.0"))
        write(os.path.join(usbdev, "power", "control"), "auto\n")
        self.link(os.path.join(usbdev, "1-2:1.0"), "sys/class/sound/card0/device")
        self.f("proc/cmdline", "BOOT_IMAGE=/vmlinuz root=UUID=00000000 rw quiet\n")
        self.f("proc/version", "Linux version 7.0.0 (builder@<host>) #1 SMP PREEMPT_DYNAMIC\n")
        self.f("etc/security/limits.d/99-realtime-privileges.conf", "@realtime - rtprio 98\n@realtime - memlock unlimited\n")
        os.makedirs(os.path.join(self.root, "etc/systemd/system/multi-user.target.wants"))
        os.symlink("/usr/lib/systemd/system/tlp.service",
                   os.path.join(self.root, "etc/systemd/system/multi-user.target.wants/tlp.service"))
        # pipewire.conf's own VM rule must not count; the user drop-in sets the quantum
        self.f("usr/share/pipewire/pipewire.conf",
               "context.properties = {\n    #default.clock.quantum = 1024\n}\ncontext.properties.rules = [\n"
               "    { matches = [ { cpu.vm.name = !null } ]\n      actions = { update-props = {\n"
               "          default.clock.min-quantum = 1024\n      } }\n    }\n]\n")
        write(os.path.join(self.home, ".config/pipewire/pipewire.conf.d/10-q.conf"),
              "context.properties = {\n    default.clock.quantum = 128\n    default.clock.rate = 96000\n}\n")

    def recs(self, d):
        return {r["check"]: r for r in d["recommendations"]}

    def test_first_run_no_audio_reads_only_files(self):
        self.studio_box()
        before = tree(self.home)
        for _ in range(2):
            r = self.cli("first-run", "--no-audio", "--json")
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            d = json.loads(r.stdout)
            self.assertEqual((d["command"], d["no_audio"], d["plays_audio"]), ("first-run", True, False))
            self.assertEqual(set(d["hardware"]), {"audio", "cpu", "gpu", "notes"})
            self.assertEqual([g["type"] for g in d["hardware"]["cpu"]["groups"]], ["P-core", "E-core"])
            self.assertEqual(d["pipewire"], {"source": "config files",
                                             "config": {"default.clock.quantum": 128, "default.clock.rate": 96000}})
            rc = self.recs(d)
            self.assertEqual((rc["frequency governor"]["current"], rc["frequency governor"]["verdict"]), ("performance", "ok"))
            self.assertEqual(rc["hybrid core layout"]["current"], "P-cores 0-3, E-cores 4-5")
            self.assertEqual((rc["preemption"]["current"], rc["preemption"]["verdict"]), ("dynamic (boot default)", "consider"))
            self.assertEqual((rc["threaded interrupts"]["current"], rc["threaded interrupts"]["verdict"]), ("off", "consider"))
            self.assertEqual(rc["realtime priority limits"]["verdict"], "ok")
            usb = rc["Acme Studio Iface: USB power"]
            self.assertEqual((usb["current"], usb["verdict"]), ("power/control=auto", "change"))
            self.assertEqual((rc["power tuners"]["current"], rc["power tuners"]["verdict"]), ("tlp", "change"))
            self.assertEqual(rc["NVIDIA proprietary driver"]["verdict"], "consider")
            self.assertEqual(rc["graph buffer size"]["verdict"], "ok")
            self.assertIn("quantum 128, rate 96000 (config files)", rc["graph buffer size"]["current"])
            self.assertEqual(d["next"][0]["command"], "omarchy-audio-audit --first-run")
            self.assertNotIn("00000000", r.stdout)
            r = self.cli("first-run", "--no-audio")
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            for s in ("Audio interfaces:", "P-core  cpus 0-3", "Baseline (read only, --no-audio",
                      "CHANGE   USB      Acme Studio Iface: USB power: power/control=auto",
                      "OK       PipeWire graph buffer size: quantum 128", "Nothing was changed and nothing was played",
                      "Next:", "omarchy-audio-audit --first-run"):
                self.assertIn(s, r.stdout, s)
            self.assertNotIn("00000000", r.stdout)
        self.assertEqual(tree(self.home), before)   # wrote nothing
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])   # not even a passive PipeWire read

    def test_first_run_live_does_one_passive_settings_read(self):
        self.studio_box()
        r = self.cli("first-run", "--json")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        d = json.loads(r.stdout)
        self.assertFalse(d["no_audio"])
        # the stub exits 1: unreadable, so the config files decide
        self.assertEqual((d["pipewire"]["live"], d["pipewire"]["config"]["default.clock.quantum"]), (None, 128))
        self.assertEqual(self.guard_calls(allow=("lsusb",)), ["pw-metadata -n settings 0"])
        # a pw-metadata that answers: the live graph wins over the config, a forced quantum over the graph's
        pwm = os.path.join(self.guard, "pw-metadata")
        write(pwm, f'#!/bin/sh\necho "pw-metadata $*" >>"{self.called}"\n'
                   "echo \"update: id:0 key:'clock.quantum' value:'1024' type:''\"\n"
                   "echo \"update: id:0 key:'clock.rate' value:'48000' type:''\"\n"
                   "echo \"update: id:0 key:'clock.force-quantum' value:'512' type:''\"\n"
                   "echo \"update: id:0 key:'clock.force-rate' value:'0' type:''\"\n")
        r = self.cli("first-run", "--json")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        d = json.loads(r.stdout)
        self.assertEqual(d["pipewire"]["live"], {"clock.quantum": "1024", "clock.rate": "48000",
                                                 "clock.force-quantum": "512", "clock.force-rate": "0"})
        g = self.recs(d)["graph buffer size"]
        self.assertEqual((g["current"], g["verdict"]), ("quantum 512, rate 48000 (live settings metadata)", "consider"))
        r = self.cli("first-run")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("CONSIDER PipeWire graph buffer size: quantum 512, rate 48000 (live settings metadata)", r.stdout)
        self.assertEqual(self.guard_calls(allow=("lsusb",)), ["pw-metadata -n settings 0"] * 3)
        self.assertEqual(tree(self.home), [".config", ".config/pipewire", ".config/pipewire/pipewire.conf.d",
                                           ".config/pipewire/pipewire.conf.d/10-q.conf"])

    def test_first_run_on_a_machine_where_the_rme_detect_says_absent(self):
        # REVIEW.md rule 2: the ADI-2 card and its USB power row exist in the fixture, detect says absent
        # (the guard lsusb exits 1): zero RME lines, same exit as with it present.
        self.rme_and_pch()
        usbdev = os.path.join(self.root, "sys/devices/pci0000:00/0000:00:14.0/usb1/1-2")
        os.makedirs(os.path.join(usbdev, "1-2:1.0"))
        write(os.path.join(usbdev, "power", "control"), "on\n")
        self.link(os.path.join(usbdev, "1-2:1.0"), "sys/class/sound/card0/device")
        stub = os.path.join(self.tmp, "stub")
        for present in (False, True):
            if present:
                write(os.path.join(stub, "lsusb"), "#!/bin/sh\nexit 0\n")
                os.chmod(os.path.join(stub, "lsusb"), 0o755)
                self.env["PATH"] = f"{stub}:{self.env['PATH']}"
            for args in (["first-run", "--no-audio"], ["first-run", "--no-audio", "--json"], ["first-run", "--json"]):
                r = self.cli(*args)
                self.assertEqual((r.returncode, r.stderr), (0, ""), (present, args))
                self.assertNotIn("00000000", r.stdout)
                for word in ("RME", "ADI-2", "2a39"):
                    self.assertEqual(word in r.stdout, present, (present, args, word))
                if "--json" in args:
                    checks = [x["check"] for x in json.loads(r.stdout)["recommendations"]]
                    self.assertEqual("RME ADI-2 Pro: USB power" in checks, present, checks)
        self.assertEqual([c for c in self.guard_calls(allow=("lsusb",))], ["pw-metadata -n settings 0"] * 2)

    def test_conf_clock_skips_rule_blocks_and_later_files_win(self):
        m = load_cli()
        a, b = os.path.join(self.tmp, "a.conf"), os.path.join(self.tmp, "b.conf")
        write(a, 'context.properties = {\n default.clock.quantum = 256\n "default.clock.rate": 44100\n}\n'
                 "vm.overrides = {\n default.clock.min-quantum = 1024\n}\n default.clock.max-quantum = 2048 # tail\n")
        write(b, "context.properties = {\n    default.clock.quantum = 64\n    #default.clock.rate = 96000\n}\n")
        self.assertEqual(m.conf_clock([a, b]), {"default.clock.quantum": 64, "default.clock.rate": 44100,
                                                "default.clock.max-quantum": 2048})


class InstallFirstRunTests(Scratch):
    """install --first-run and migration state on install, in a scratch HOME."""

    def test_install_first_run_text_and_json(self):
        r = self.cli("install", "--no-start", "--first-run", "--no-audio", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        for s in ("Done.", "first-run hardware report", "CPU:", "Baseline (read only, --no-audio", "Next:"):
            self.assertIn(s, r.stdout, s)
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])
        r = self.cli("--json", "install", "--first-run", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:])
        d = json.loads(r.stdout)
        self.assertEqual((d["exit"], d["first_run"]["no_audio"], d["first_run"]["plays_audio"]), (0, False, False))
        self.assertGreater(len(d["first_run"]["recommendations"]), 0)
        self.assertIn("cpu", d["hardware"])
        self.assertEqual(d["migrations"], {"fresh_install": False, "marked_applied": [], "error": None})   # 2nd install
        self.assertEqual(self.guard_calls(allow=("lsusb",)), ["pw-metadata -n settings 0"])
        r = self.cli("--json", "undo", timeout=300)
        self.assertEqual(json.loads(r.stdout)["exit"], 0)
        self.assertEqual(tree(self.home), [])

    def in_process(self, argv, registry):
        """main(argv) with this test's env and a given migration registry; -> (exit, parsed JSON stdout)."""
        import contextlib
        import io
        from unittest import mock
        m = load_cli()
        m.MIGRATIONS = registry
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(buf):
            rc = m.main(argv)
        return rc, json.loads(buf.getvalue())

    def test_fresh_install_records_bundled_migrations_and_update_is_clean(self):
        ran = []
        reg = [{"id": "202612020000-b", "summary": "b", "run": lambda e: ran.append("b") or True},
               {"id": "202612010000-a", "summary": "a", "run": lambda e: ran.append("a") or True}]
        mdir = os.path.join(self.home, ".local", "state", "omarchy-studio", "migrations")
        rc, d = self.in_process(["update", "--json"], reg)
        self.assertEqual([p["id"] for p in d["migrations"]["pending"]], ["202612010000-a", "202612020000-b"])
        rc, d = self.in_process(["--json", "install"], reg)
        self.assertEqual((rc, d["exit"]), (0, 0), d.get("output", "")[-2000:])
        self.assertEqual(d["migrations"], {"fresh_install": True, "marked_applied": ["202612010000-a", "202612020000-b"],
                                           "error": None})
        self.assertEqual(ran, [])   # recorded, never run
        self.assertEqual(sorted(os.listdir(mdir)), ["202612010000-a", "202612020000-b"])
        rc, d = self.in_process(["update", "--json"], reg)
        self.assertEqual((rc, d["migrations"]["applied"], d["migrations"]["pending"]),
                         (0, ["202612010000-a", "202612020000-b"], []))
        # a later install with a new migration is not fresh: the new one stays pending for update --apply
        reg.append({"id": "202612030000-c", "summary": "c", "run": lambda e: ran.append("c") or True})
        rc, d = self.in_process(["--json", "install"], reg)
        self.assertEqual((rc, d["migrations"]), (0, {"fresh_install": False, "marked_applied": [], "error": None}))
        rc, d = self.in_process(["update", "--json"], reg)
        self.assertEqual([p["id"] for p in d["migrations"]["pending"]], ["202612030000-c"])
        rc, d = self.in_process(["update", "--apply", "--json"], reg)
        self.assertEqual((rc, d["applied_now"], d["migrations"]["pending"], ran), (0, ["202612030000-c"], [], ["c"]))
        # undo keeps the data dir, so a reinstall after undo is not fresh either
        rc, d = self.in_process(["--json", "undo"], reg)
        self.assertEqual(rc, 0)
        reg.append({"id": "202612040000-d", "summary": "d", "run": lambda e: True})
        rc, d = self.in_process(["--json", "install"], reg)
        self.assertEqual((rc, d["migrations"]["fresh_install"]), (0, False))
        self.assertNotIn("202612040000-d", os.listdir(mdir))
        self.in_process(["--json", "undo"], reg)
        self.assertEqual(self.guard_calls(allow=("lsusb",)), [])

    def test_fresh_install_that_cannot_record_migrations_fails_and_says_so(self):
        write(os.path.join(self.home, ".local", "state", "omarchy-studio"), "a file where the state dir should be\n")
        reg = [{"id": "202612010000-a", "run": lambda e: True}]
        rc, d = self.in_process(["--json", "install"], reg)
        self.assertEqual((rc, d["exit"], d["migrations"]["fresh_install"], d["migrations"]["marked_applied"]), (1, 1, True, []))
        self.assertIn("could not record migration 202612010000-a", d["migrations"]["error"])
        rc, d = self.in_process(["update", "--json"], reg)
        self.assertEqual([p["id"] for p in d["migrations"]["pending"]], ["202612010000-a"])
        self.in_process(["--json", "undo"], reg)

    def test_first_install_that_exits_1_with_the_kit_placed_still_records_migrations(self):
        # install.sh exits 1 with the manifest written when a required tool is missing. The next run is not
        # fresh, so the bundled migrations are recorded now; the exit stays 1. No manifest: nothing recorded.
        kit = os.path.join(self.tmp, "kit")
        os.makedirs(kit)
        shutil.copy(CLI, os.path.join(kit, "omarchy-studio"))
        manifest = os.path.join(self.home, ".local", "share", "audio-doctor", "install-manifest")
        mdir = os.path.join(self.home, ".local", "state", "omarchy-studio", "migrations")
        script = os.path.join(kit, "install.sh")
        reg = [{"id": "202612010000-a", "summary": "a", "run": lambda e: True}]
        import contextlib
        import io
        from importlib.machinery import SourceFileLoader
        from unittest import mock

        def kit_main(argv):
            loader = SourceFileLoader("omarchy_studio_kit", os.path.join(kit, "omarchy-studio"))
            spec = importlib.util.spec_from_loader("omarchy_studio_kit", loader)
            m = importlib.util.module_from_spec(spec)
            loader.exec_module(m)
            m.MIGRATIONS = reg
            buf = io.StringIO()
            with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(buf):
                rc = m.main(argv)
            return rc, json.loads(buf.getvalue())

        write(script, "#!/bin/sh\necho 'required tools missing'\nexit 1\n")   # placed nothing
        os.chmod(script, 0o755)
        rc, d = kit_main(["--json", "install"])
        self.assertEqual((rc, d["exit"], d["migrations"]), (1, 1, {"fresh_install": True, "marked_applied": [], "error": None}))
        self.assertFalse(os.path.lexists(mdir))
        write(script, f"#!/bin/sh\nmkdir -p '{os.path.dirname(manifest)}'\nprintf 'd\\t/x\\t\\n' >'{manifest}'\n"
                      "echo 'Install INCOMPLETE: 1 failed'\nexit 1\n")   # placed the kit, a tool missing
        rc, d = kit_main(["--json", "install"])
        self.assertEqual((rc, d["exit"]), (1, 1))
        self.assertEqual(d["migrations"], {"fresh_install": True, "marked_applied": ["202612010000-a"], "error": None})
        self.assertEqual(os.listdir(mdir), ["202612010000-a"])
        rc, d = kit_main(["--json", "install"])   # the retry is not fresh and marks nothing new
        self.assertEqual(d["migrations"]["fresh_install"], False)

    def test_fresh_install_with_no_bundled_migrations_writes_no_state(self):
        rc, d = self.in_process(["--json", "install"], [])
        self.assertEqual((rc, d["migrations"]), (0, {"fresh_install": True, "marked_applied": [], "error": None}))
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".local", "state", "omarchy-studio")))
        rc, d = self.in_process(["update", "--json"], [])
        self.assertEqual((rc, d["migrations"]["registered"], d["migrations"]["pending"]), (0, 0, []))
        self.in_process(["--json", "undo"], [])
        self.assertEqual(tree(self.home), [])


class InstallDepsTests(Scratch):
    """install --install-deps on a restricted PATH: only python3 plus the tools a case puts there, and logging
    sudo / pacman stubs. The real sudo and pacman are never reachable."""

    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        py = os.path.realpath(shutil.which("python3") or "/usr/bin/python3")
        os.symlink(py, os.path.join(self.bin, "python3"))
        self.env["PATH"] = self.bin
        # a copy of the CLI next to a stub install.sh: a real install needs the whole system PATH
        self.kit = os.path.join(self.tmp, "kit")
        os.makedirs(self.kit)
        shutil.copy(CLI, os.path.join(self.kit, "omarchy-studio"))
        self.exe = os.path.join(self.kit, "omarchy-studio")
        self.log = os.path.join(self.tmp, "tools.log")
        open(self.log, "w").close()
        self.stub("install.sh", path=os.path.join(self.kit, "install.sh"))
        self.stub("pacman")

    def stub(self, name, code=0, path=None):
        path = path or os.path.join(self.bin, name)
        write(path, f'#!/bin/sh\necho "{name} $*" >>"{self.log}"\nexit {code}\n')
        os.chmod(path, 0o755)

    def calls(self):
        with open(self.log) as f:
            return f.read().splitlines()

    def have(self, *cmds):
        for c in cmds:
            self.stub(c)

    def test_req_table_matches_install_sh(self):
        import re
        with open(os.path.join(REPO, "install.sh")) as f:
            src = f.read()
        body = re.search(r"local req=\(([^)]*)\)", src).group(1)
        table = [tuple(x.split(":", 1)) for x in body.split()]
        self.assertEqual(load_cli().REQUIRED_DEPS, table)

    def test_dry_run_prints_one_pacman_command_and_runs_nothing(self):
        self.stub("sudo")
        self.have("lsusb", "pactl", "wpctl", "pw-cli")
        log0 = self.calls()
        for _ in range(2):
            r = self.cli("install", "--install-deps", "--dry-run", exe=self.exe)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            lines = r.stdout.splitlines()
            self.assertEqual(lines, ["Dependencies: missing pw-dump, pw-top, pw-metadata, pw-link, spa-json-dump, pw-cat, "
                                     "pw-play, pw-record, cyclictest",
                                     "sudo pacman -S --needed pipewire pipewire-audio rt-tests"])
            self.assertEqual([ln for ln in lines if ln.startswith("sudo ")], ["sudo pacman -S --needed pipewire pipewire-audio rt-tests"])
            r = self.cli("--json", "install", "--install-deps", "--dry-run", exe=self.exe)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            d = json.loads(r.stdout)
            self.assertEqual((d["exit"], d["deps"]["command"], d["deps"]["packages"], d["deps"]["ran"], d["deps"]["dry_run"]),
                             (0, "sudo pacman -S --needed pipewire pipewire-audio rt-tests",
                              ["pipewire", "pipewire-audio", "rt-tests"], False, True))
        self.assertEqual(self.calls(), log0)   # no sudo, no pacman, no install.sh
        self.assertEqual(tree(self.home), [])

    def test_install_deps_runs_one_sudo_pacman_then_install(self):
        self.stub("sudo", 0)
        self.have("lsusb", "pactl", "wpctl", "pw-cli", "pw-dump", "pw-top", "pw-metadata", "pw-link", "spa-json-dump")
        r = self.cli("install", "--install-deps", "--no-start", exe=self.exe)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("== sudo pacman -S --needed pipewire-audio rt-tests", r.stdout)
        self.assertEqual(self.calls(), ["sudo pacman -S --needed pipewire-audio rt-tests", "install.sh --no-start"])

    def test_failed_pacman_stops_before_install(self):
        self.stub("sudo", 1)
        r = self.cli("install", "--install-deps", "--no-start", exe=self.exe)
        self.assertEqual(r.returncode, 1)
        self.assertIn("pacman exit 1", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        sudo = [c for c in self.calls() if c.startswith("sudo ")]
        self.assertEqual(len(sudo), 1)
        self.assertTrue(sudo[0].startswith("sudo pacman -S --needed pipewire pipewire-audio wireplumber libpulse usbutils rt-tests"), sudo)
        self.assertNotIn("install.sh --no-start", self.calls())

    def test_nothing_missing_means_no_sudo(self):
        self.stub("sudo")
        self.have(*[c for c, _ in load_cli().REQUIRED_DEPS if c != "python3"])
        r = self.cli("install", "--install-deps", "--dry-run", exe=self.exe)
        self.assertEqual((r.returncode, r.stdout), (0, "Dependencies: nothing missing, no packages to install.\n"))
        r = self.cli("install", "--install-deps", "--no-start", exe=self.exe)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["install.sh --no-start"])

    def test_no_pacman_is_a_reported_failure_without_sudo(self):
        os.remove(os.path.join(self.bin, "pacman"))
        self.stub("sudo")
        r = self.cli("install", "--install-deps", "--no-start", exe=self.exe)
        self.assertEqual(r.returncode, 1)
        self.assertIn("pacman not found", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_plain_install_never_runs_sudo_or_pacman(self):
        self.stub("sudo")
        r = self.cli("install", "--no-start", exe=self.exe)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), ["install.sh --no-start"])


DELEGATED = {"session": "omarchy-studio-session", "rates": "omarchy-studio-rates",
             "freeze": "omarchy-studio-freeze",
             "runtime": "omarchy-studio-runtime", "stems": "omarchy-studio-stems",
             "plugins inventory": "plugin-inventory", "plugins compat": "plugin-compat-db"}


class DelegateStubTests(Scratch):
    """session, rates, freeze, runtime, stems and plugins against stub kit tools: the exact argv, stdin and exit code handed through."""

    def setUp(self):
        super().setUp()
        self.kit = os.path.join(self.tmp, "kit")
        os.makedirs(os.path.join(self.kit, "audit"))
        shutil.copy(CLI, os.path.join(self.kit, "omarchy-studio"))
        self.exe = os.path.join(self.kit, "omarchy-studio")
        self.log = os.path.join(self.tmp, "tools.log")
        for tool in DELEGATED.values():
            self.stub(os.path.join(self.kit, "audit", tool))
        self.env["STUB_RC"] = "0"

    def stub(self, path):
        # Logs its name and every argument as a JSON list, copies stdin to stdout, exits with $STUB_RC.
        write(path, '#!/usr/bin/env python3\nimport json, os, sys\n'
                    f'with open({self.log!r}, "a") as f:\n'
                    '    f.write(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]) + "\\n")\n'
                    'sys.stdout.write(sys.stdin.read())\n'
                    'sys.exit(int(os.environ.get("STUB_RC", "0")))\n')
        os.chmod(path, 0o755)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(ln) for ln in f.read().splitlines()]

    def run_cli(self, *args, stdin=""):
        return sp.run([self.exe, *args], env=self.env, capture_output=True, text=True, input=stdin, timeout=60)

    def test_each_subcommand_runs_its_tool_with_the_rest_of_the_line(self):
        cases = [
            (["session", "status"], ["omarchy-studio-session", "status"]),
            (["session", "unpause", "x.service", "--dry-run"], ["omarchy-studio-session", "unpause", "x.service", "--dry-run"]),
            (["session", "whitelist", "add", "y"], ["omarchy-studio-session", "whitelist", "add", "y"]),
            (["rates", "apply", "--dry-run"], ["omarchy-studio-rates", "apply", "--dry-run"]),
            (["rates", "render"], ["omarchy-studio-rates", "render"]),
            (["freeze", "status"], ["omarchy-studio-freeze", "status"]),
            (["freeze", "freeze", "--days", "14", "--dry-run"], ["omarchy-studio-freeze", "freeze", "--days", "14", "--dry-run"]),
            (["freeze", "bundle-diff", "--previous"], ["omarchy-studio-freeze", "bundle-diff", "--previous"]),
            (["runtime"], ["omarchy-studio-runtime"]),
            (["runtime", "--show-paths", "--orphan-age", "60"], ["omarchy-studio-runtime", "--show-paths", "--orphan-age", "60"]),
            (["stems", "/tmp/stems", "--rate", "48000", "--bits", "24"],
             ["omarchy-studio-stems", "/tmp/stems", "--rate", "48000", "--bits", "24"]),
            (["plugins"], ["plugin-inventory"]),
            (["plugins", "--no-yabridge", "--lv2-dir", "/x"], ["plugin-inventory", "--no-yabridge", "--lv2-dir", "/x"]),
            (["plugins", "inventory", "--vst3-dir", "d"], ["plugin-inventory", "--vst3-dir", "d"]),
            (["plugins", "compat", "--db", "p.db", "grade", "--runtime", "9"],
             ["plugin-compat-db", "--db", "p.db", "grade", "--runtime", "9"]),
            # values that look like omarchy-studio's own words or flags reach the tool untouched
            (["plugins", "compat", "record", "--note", "--json", "--plugin", "help"],
             ["plugin-compat-db", "record", "--note", "--json", "--plugin", "help"]),
            (["session", "whitelist", "add", "status"], ["omarchy-studio-session", "whitelist", "add", "status"]),
            (["rates", "--bogus"], ["omarchy-studio-rates", "--bogus"]),
            (["freeze", "--bogus"], ["omarchy-studio-freeze", "--bogus"]),
            (["runtime", "--bogus"], ["omarchy-studio-runtime", "--bogus"]),
            (["stems", "--bogus"], ["omarchy-studio-stems", "--bogus"]),
        ]
        for args, want in cases:
            open(self.log, "w").close()
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertEqual(self.calls(), [want], args)
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(), [])

    def test_json_and_help_before_or_after_the_subcommand_reach_the_tool(self):
        cases = [
            (["--json", "session", "status"], ["omarchy-studio-session", "--json", "status"]),
            (["session", "status", "--json"], ["omarchy-studio-session", "status", "--json"]),
            (["session", "--json", "status"], ["omarchy-studio-session", "--json", "status"]),
            (["--json", "rates", "render"], ["omarchy-studio-rates", "--json", "render"]),
            (["rates", "render", "--json"], ["omarchy-studio-rates", "render", "--json"]),
            (["--json", "freeze", "status"], ["omarchy-studio-freeze", "--json", "status"]),
            (["freeze", "status", "--json"], ["omarchy-studio-freeze", "status", "--json"]),
            (["freeze", "--json", "status"], ["omarchy-studio-freeze", "--json", "status"]),
            (["--json", "runtime"], ["omarchy-studio-runtime", "--json"]),
            (["runtime", "--json"], ["omarchy-studio-runtime", "--json"]),
            (["--json", "runtime", "--show-paths"], ["omarchy-studio-runtime", "--json", "--show-paths"]),
            (["--json", "stems", "/tmp/stems"], ["omarchy-studio-stems", "--json", "/tmp/stems"]),
            (["stems", "/tmp/stems", "--json"], ["omarchy-studio-stems", "/tmp/stems", "--json"]),
            (["stems", "--json", "/tmp/stems"], ["omarchy-studio-stems", "--json", "/tmp/stems"]),
            (["--json", "plugins"], ["plugin-inventory", "--json"]),
            (["plugins", "--json"], ["plugin-inventory", "--json"]),
            (["--json", "plugins", "inventory"], ["plugin-inventory", "--json"]),
            (["plugins", "inventory", "--json"], ["plugin-inventory", "--json"]),
            (["--json", "plugins", "compat", "grade"], ["plugin-compat-db", "--json", "grade"]),
            (["plugins", "compat", "grade", "--json"], ["plugin-compat-db", "grade", "--json"]),
            (["--help", "session"], ["omarchy-studio-session", "--help"]),
            (["session", "--help"], ["omarchy-studio-session", "--help"]),
            (["session", "-h"], ["omarchy-studio-session", "-h"]),
            (["-h", "rates"], ["omarchy-studio-rates", "--help"]),
            (["rates", "apply", "--help"], ["omarchy-studio-rates", "apply", "--help"]),
            (["--help", "freeze"], ["omarchy-studio-freeze", "--help"]),
            (["-h", "freeze"], ["omarchy-studio-freeze", "--help"]),
            (["freeze", "--help"], ["omarchy-studio-freeze", "--help"]),
            (["freeze", "-h"], ["omarchy-studio-freeze", "-h"]),
            (["--help", "runtime"], ["omarchy-studio-runtime", "--help"]),
            (["-h", "runtime"], ["omarchy-studio-runtime", "--help"]),
            (["runtime", "--help"], ["omarchy-studio-runtime", "--help"]),
            (["runtime", "-h"], ["omarchy-studio-runtime", "-h"]),
            (["--help", "stems"], ["omarchy-studio-stems", "--help"]),
            (["-h", "stems"], ["omarchy-studio-stems", "--help"]),
            (["stems", "--help"], ["omarchy-studio-stems", "--help"]),
            (["stems", "-h"], ["omarchy-studio-stems", "-h"]),
            (["plugins", "inventory", "--help"], ["plugin-inventory", "--help"]),
            (["--help", "plugins", "compat"], ["plugin-compat-db", "--help"]),
            (["plugins", "compat", "-h"], ["plugin-compat-db", "-h"]),
            (["--json", "--help", "session"], ["omarchy-studio-session", "--json", "--help"]),
        ]
        for args, want in cases:
            open(self.log, "w").close()
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertEqual(self.calls(), [want], args)
        self.assertEqual(self.guard_calls(), [])

    def test_exit_code_stdout_and_stdin_are_the_tools(self):
        for rc in ("0", "1", "2", "3"):
            self.env["STUB_RC"] = rc
            for args in (["session", "status"], ["rates", "render"], ["freeze", "status"],
                         ["runtime"], ["stems", "/tmp/stems"],
                         ["plugins"], ["plugins", "compat", "grade"]):
                r = self.run_cli(*args, stdin=f"in-{rc}\n")
                self.assertEqual(r.returncode, int(rc), args)
                self.assertEqual(r.stdout, f"in-{rc}\n", args)   # stdin reached the tool, its stdout is ours as is
        # a tool killed by a signal exits 128 + signal, the shell convention
        write(os.path.join(self.kit, "audit", "omarchy-studio-rates"), "#!/bin/sh\nkill -TERM $$\n")
        self.assertEqual(self.run_cli("rates", "status").returncode, 128 + 15)

    def test_unknown_plugins_subcommand_exits_2_and_runs_nothing(self):
        for args in (["plugins", "bogus"], ["plugins", "list"], ["--json", "plugins", "scan"], ["plugins", "Inventory"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertEqual(r.stdout, "", args)
            self.assertIn("unknown plugins subcommand", r.stderr, args)
            self.assertIn("usage:", r.stderr, args)
            self.assertNotIn("Traceback", r.stderr, args)
        # flags before the subcommand that omarchy-studio does not know, and a delegate word after another
        # command, are omarchy-studio's own usage errors
        for args in (["--dry-run", "session", "on"], ["--days", "7", "freeze", "freeze"],
                     ["--show-paths", "runtime"], ["--rate", "48000", "stems", "/x"],
                     ["--db", "x", "plugins", "compat"], ["status", "session"],
                     ["status", "freeze"], ["status", "runtime"], ["detect", "stems"],
                     ["detect", "plugins"], ["doctor", "rates"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertEqual(r.stdout, "", args)
            self.assertIn("usage: omarchy-studio", r.stderr, args)
        self.assertEqual(self.calls(), [])
        self.assertEqual(tree(self.home), [])

    def test_plugins_help_describes_both_tools(self):
        for args in (["plugins", "--help"], ["plugins", "-h"], ["--help", "plugins"], ["plugins", "--no-yabridge", "--help"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, args)
            for w in ("inventory", "compat", "plugin-inventory", "plugin-compat-db", "default"):
                self.assertIn(w, r.stdout, args)
        for args in (["--json", "plugins", "--help"], ["plugins", "--help", "--json"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, args)
            d = json.loads(r.stdout)
            self.assertEqual((d["command"], d["subcommands"], d["default"]), ("plugins", ["compat", "inventory"], "inventory"))
        self.assertEqual(self.calls(), [])

    def test_installed_tool_on_path_is_the_fallback(self):
        shutil.rmtree(os.path.join(self.kit, "audit"))
        bindir = os.path.join(self.tmp, "bin")
        for tool in DELEGATED.values():
            self.stub(os.path.join(bindir, tool))
        self.env["PATH"] = f"{bindir}:{self.env['PATH']}"
        for args, tool in ((["session", "status"], "omarchy-studio-session"), (["rates", "render"], "omarchy-studio-rates"),
                           (["freeze", "status"], "omarchy-studio-freeze"),
                           (["runtime"], "omarchy-studio-runtime"), (["stems", "/x"], "omarchy-studio-stems"),
                           (["plugins"], "plugin-inventory"), (["plugins", "compat", "grade"], "plugin-compat-db")):
            open(self.log, "w").close()
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertEqual(self.calls()[0][0], tool)
        # the checkout's own copy wins over the one on PATH
        os.makedirs(os.path.join(self.kit, "audit"))
        write(os.path.join(self.kit, "audit", "omarchy-studio-rates"), "#!/bin/sh\necho checkout\n")
        os.chmod(os.path.join(self.kit, "audit", "omarchy-studio-rates"), 0o755)
        open(self.log, "w").close()
        r = self.run_cli("rates", "render")
        self.assertEqual((r.returncode, r.stdout, self.calls()), (0, "checkout\n", []))

    def test_missing_tool_exits_1_and_says_which(self):
        shutil.rmtree(os.path.join(self.kit, "audit"))
        self.env["PATH"] = self.guard + ":/usr/bin:/bin"   # none of the kit tools on PATH
        for args, tool, command in ((["session", "status"], "omarchy-studio-session", "session"),
                                    (["rates", "render"], "omarchy-studio-rates", "rates"),
                                    (["freeze", "status"], "omarchy-studio-freeze", "freeze"),
                                    (["runtime"], "omarchy-studio-runtime", "runtime"),
                                    (["stems", "/x"], "omarchy-studio-stems", "stems"),
                                    (["plugins"], "plugin-inventory", "plugins inventory"),
                                    (["plugins", "compat", "grade"], "plugin-compat-db", "plugins compat")):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, args)
            self.assertEqual(r.stdout, "", args)
            self.assertIn(f"{tool} not found", r.stderr, args)
            self.assertNotIn("Traceback", r.stderr, args)
            for full in (["--json", *args], [*args, "--json"]):   # --json before or after the subcommand
                r = self.run_cli(*full)
                self.assertEqual(r.returncode, 1, full)
                d = json.loads(r.stdout)
                self.assertEqual((d["command"], d["tool"], d["exit"]), (command, tool, 1), full)
                self.assertIn("not found", d["error"], full)
        self.assertEqual(tree(self.home), [])

    def test_parse_args_hands_the_tail_over_untouched(self):
        m = load_cli()
        self.assertEqual(m.parse_args(["session", "status", "--json"]), ("session", ["status", "--json"], False, False))
        self.assertEqual(m.parse_args(["--json", "rates", "apply", "--dry-run"]), ("rates", ["apply", "--dry-run"], True, False))
        self.assertEqual(m.parse_args(["--json", "freeze", "freeze", "--days", "7", "--dry-run"]),
                         ("freeze", ["freeze", "--days", "7", "--dry-run"], True, False))
        self.assertEqual(m.parse_args(["--json", "runtime", "--show-paths"]),
                         ("runtime", ["--show-paths"], True, False))
        self.assertEqual(m.parse_args(["--json", "stems", "/tmp/stems", "--rate", "48000"]),
                         ("stems", ["/tmp/stems", "--rate", "48000"], True, False))
        self.assertEqual(m.parse_args(["-h", "plugins"]), ("plugins", [], False, True))
        self.assertEqual(m.parse_args(["plugins", "compat", "--help"]), ("plugins", ["compat", "--help"], False, False))
        with self.assertRaises(m.Usage):
            m.parse_args(["--bogus", "session"])


class DelegateRealToolTests(Scratch):
    """The real kit tools from this checkout, in their modes that touch nothing live: help, usage errors,
    rates render and apply --dry-run, session status with an empty park list, inventory over empty dirs,
    compat on a scratch database. A logging systemctl stub proves session never reached the user manager."""

    def setUp(self):
        super().setUp()
        p = os.path.join(self.guard, "systemctl")
        write(p, f'#!/bin/sh\necho "systemctl $*" >>"{self.called}"\nexit 1\n')
        os.chmod(p, 0o755)
        empty = os.path.join(self.tmp, "noplugins")
        os.makedirs(empty)
        for fmt in ("LV2", "CLAP", "VST3", "VST2"):
            self.env[f"PLUGIN_INVENTORY_{fmt}_DIRS"] = empty
        self.env["PLUGIN_INVENTORY_YABRIDGECTL"] = "none"

    def test_help_exits_0_with_each_tools_usage(self):
        cases = [(["session", "--help"], "usage: omarchy-studio-session"), (["--help", "session"], "usage: omarchy-studio-session"),
                 (["rates", "--help"], "usage: omarchy-studio-rates"), (["-h", "rates"], "usage: omarchy-studio-rates"),
                 (["freeze", "--help"], "usage: omarchy-studio-freeze"), (["--help", "freeze"], "usage: omarchy-studio-freeze"),
                 (["-h", "freeze"], "usage: omarchy-studio-freeze"),
                 (["runtime", "--help"], "usage: omarchy-studio-runtime"), (["--help", "runtime"], "usage: omarchy-studio-runtime"),
                 (["-h", "runtime"], "usage: omarchy-studio-runtime"),
                 (["stems", "--help"], "usage: omarchy-studio-stems"), (["--help", "stems"], "usage: omarchy-studio-stems"),
                 (["-h", "stems"], "usage: omarchy-studio-stems"),
                 (["plugins", "inventory", "--help"], "usage: plugin-inventory"),
                 (["plugins", "compat", "--help"], "usage: plugin-compat-db"),
                 (["--help", "plugins", "compat"], "usage: plugin-compat-db"),
                 (["plugins", "--help"], "plugins [inventory|compat]")]
        for args, want in cases:
            r = self.cli(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertIn(want, r.stdout, args)
        r = self.cli("--help")
        for w in ("session", "rates", "freeze", "runtime", "stems", "plugins [inventory|compat]"):
            self.assertIn(w, r.stdout)
        d = json.loads(self.cli("--json", "--help").stdout)
        self.assertTrue({"session", "rates", "freeze", "runtime", "stems", "plugins"} <= set(d["commands"]))
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(), [])

    def test_unknown_flags_and_subcommands_exit_2_without_side_effects(self):
        cases = [["session", "--bogus"], ["session", "bogus"], ["--json", "session", "bogus"], ["session", "status", "--bogus"],
                 ["session", "on", "--force"], ["session"], ["rates", "--bogus"], ["rates", "bogus"], ["rates"],
                 ["--json", "rates", "apply", "--bogus"], ["rates", "render", "extra"],
                 ["freeze"], ["freeze", "--bogus"], ["freeze", "bogus"], ["--json", "freeze", "bogus"],
                 ["freeze", "status", "--bogus"], ["freeze", "freeze", "--days", "0"],
                 ["runtime", "--bogus"], ["--json", "runtime", "--bogus"], ["runtime", "--orphan-age", "-1"],
                 ["stems"], ["stems", "--bogus"], ["stems", "--bits", "12", "/tmp"],
                 ["plugins", "bogus"], ["plugins", "--bogus"], ["plugins", "inventory", "--bogus"],
                 ["--json", "plugins", "inventory", "--bogus"], ["plugins", "compat"], ["plugins", "compat", "bogus"],
                 ["plugins", "compat", "--bogus"], ["plugins", "compat", "grade", "--bogus"], ["--json", "plugins", "compat", "nope"]]
        for args in cases:
            r = self.cli(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertEqual(r.stdout, "", args)
            self.assertNotIn("Traceback", r.stderr, args)
            self.assertTrue(r.stderr.strip(), args)
            self.assertEqual(tree(self.home), [], args)   # no state, config, backup or database written
        # stems emits structured JSON on stdout for usage errors when --json is given
        r = self.cli("--json", "stems", "--bogus")
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertEqual(r.stderr, "")
        d = json.loads(r.stdout)
        self.assertEqual(d["schema"], "omarchy-studio.stems.v1")
        self.assertIs(d["usage_error"], True)
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(), [])           # no systemctl, no pw-metadata, nothing audio

    def test_json_before_and_after_the_subcommand(self):
        import struct
        import wave

        db = os.path.join(self.tmp, "compat.db")
        pac_stub = os.path.join(self.tmp, "pacstub")
        os.makedirs(pac_stub)
        pac_p = os.path.join(pac_stub, "pacman")
        write(pac_p, '#!/bin/sh\nif [ "$1" = "-Q" ]; then\n  printf "linux 6.12.1-arch1-1\\npipewire 1:1.2.7-1\\n"\n  exit 0\nfi\nexit 1\n')
        os.chmod(pac_p, 0o755)
        self.env["PATH"] = f"{pac_stub}:{self.env['PATH']}"
        proc = os.path.join(self.tmp, "proc")
        os.makedirs(proc)
        self.env["OMARCHY_STUDIO_RUNTIME_WINE"] = "none"
        self.env["OMARCHY_STUDIO_RUNTIME_YABRIDGECTL"] = "none"
        self.env["OMARCHY_STUDIO_RUNTIME_PROC"] = proc
        stems_dir = os.path.join(self.tmp, "stems")
        os.makedirs(stems_dir)
        for name in ("kick.wav", "bass.wav"):
            with wave.open(os.path.join(stems_dir, name), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(48000)
                w.writeframes(struct.pack("<hh", 10000, -10000) * 480)
        cases = [(["session", "status"], "omarchy-studio.session.v1"),
                 (["rates", "render"], "omarchy-studio.rates.v1"),
                 (["rates", "apply", "--dry-run"], "omarchy-studio.rates.v1"),
                 (["freeze", "status"], "omarchy-studio.freeze.v1"),
                 (["freeze", "freeze", "--days", "7", "--dry-run"], "omarchy-studio.freeze.v1"),
                 (["freeze", "unfreeze", "--dry-run"], "omarchy-studio.freeze.v1"),
                 (["runtime"], "omarchy-studio.runtime.v1"),
                 (["stems", stems_dir], "omarchy-studio.stems.v1"),
                 (["plugins"], "omarchy-studio.plugin-inventory.v1"),
                 (["plugins", "inventory"], "omarchy-studio.plugin-inventory.v1"),
                 (["plugins", "compat", "--db", db, "grade"], "omarchy-studio.plugin-compat-db.v1")]
        for args, schema in cases:
            for full in (["--json", *args], [*args, "--json"]):
                r = self.cli(*full)
                self.assertEqual(r.returncode, 0, (full, r.stderr))
                d = json.loads(r.stdout)
                self.assertEqual(d["schema"], schema, full)
        self.assertFalse(os.path.exists(db))   # grade reads only
        self.assertEqual(tree(self.home), [])   # dry runs and reads wrote nothing
        self.assertEqual(self.guard_calls(), [])

    def test_inventory_pipes_into_compat(self):
        db = os.path.join(self.tmp, "compat.db")
        inv = sp.run([CLI, "plugins", "--json"], env=self.env, capture_output=True, text=True, stdin=sp.DEVNULL, timeout=60)
        self.assertEqual(inv.returncode, 0, inv.stderr)
        self.assertEqual(json.loads(inv.stdout)["totals"]["all"], 0)
        r = sp.run([CLI, "--json", "plugins", "compat", "--db", db, "import-inventory"], env=self.env, capture_output=True,
                   text=True, input=inv.stdout, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["command"], "import-inventory")
        g = json.loads(self.cli("plugins", "compat", "--db", db, "grade", "--json").stdout)
        self.assertTrue(g["database_present"])
        self.assertIsNotNone(g["inventory"])
        self.assertEqual(tree(self.home), [])
        self.assertEqual(self.guard_calls(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
