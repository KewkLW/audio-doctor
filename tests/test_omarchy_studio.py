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
            for c in ("install", "undo", "status", "detect", "doctor", "update", "--json"):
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
                 ["install", "--bindir", "/tmp"], ["undo", "extra"]]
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


class HardwareFixtureTests(unittest.TestCase):
    """detect_* against a fake /proc and /sys tree (serials in the fixture are made up)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="os-hw-")
        self.m = load_cli()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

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
        self.f("proc/asound/cards",
               " 0 [Pro00000000    ]: USB-Audio - ADI-2 Pro (00000000)\n"
               "                      RME ADI-2 Pro (00000000) at usb-0000:00:14.0-2, high speed\n"
               " 1 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
               "                      HDA Intel PCH at 0x6000000000 irq 200\n")
        self.f("proc/asound/card0/usbid", "2a39:3fd2\n")
        os.makedirs(os.path.join(self.root, "proc/asound/card1"))
        self.link(self.pci("0000:00:1f.3", "0x040300"), "sys/class/sound/card1/device")
        self.f("sys/devices/system/cpu/online", "0-1\n")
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
