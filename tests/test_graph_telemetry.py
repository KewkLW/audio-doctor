#!/usr/bin/env python3
"""Offline tests for the read-only graph telemetry (G47): the pw-err-watch "driver" object and the
omarchy-studio status "graph" object.

No audio, no device, no PipeWire: the parsers get synthetic pw-top / pw-metadata text, and the end to end
runs put logging stubs first on PATH (a pw-top that replays a fixture, a pw-metadata that prints one, every
other audio or device tool a stub that exits 1), in a scratch HOME. Node names are made up.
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
WATCH = os.path.join(REPO, "audit", "pw-err-watch")
GUARDED = ("pw-play", "pw-cat", "pw-record", "pw-metadata", "pw-dump", "pw-top", "pw-link", "pw-cli",
           "pactl", "wpctl", "adi2", "sudo", "stress-ng", "lsusb")
DRIVER_KEYS = {"name", "id", "quantum", "rate", "latency_ms", "dsp_load", "busy_over_quantum", "xruns"}
GRAPH_KEYS = {"quantum", "rate", "force_quantum", "force_rate", "allowed_rates", "latency_ms", "dsp_load"}

HDR = "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME "


def row(state, nid, quant, rate, wq, bq, err, fmt, name, follower=False):
    wait = busy = "---" if wq == "---" else "10.0us"
    return (f"{state} {nid:>4} {quant:>6} {rate:>6} {wait:>7} {busy:>7} {wq:>5} {bq:>5} {err:>4} "
            f"{fmt:<16} {'+ ' if follower else ''}{name}")


# Frame 1 is unmeasured (pw-top's first frame); frame 2 has two drivers: the one with more followers wins.
FIRST = [row("C", 30, 0, 0, "---", "---", 0, "", "Dummy-Driver"),
         row("C", 40, 0, 0, "---", "---", 0, "", "studio_out"),
         row("C", 50, 0, 0, "---", "---", 0, "", "desk_out")]
SECOND = [row("I", 30, 0, 0, "???", "???", 0, "", "Dummy-Driver"),
          row("R", 40, 128, 48000, "0.05", "0.31", 3, "S32LE 2 48000", "studio_out"),
          row("R", 41, 128, 48000, "0.04", "0.20", 0, "F32LE 2 48000", "synth", follower=True),
          row("R", 42, 128, 48000, "0.02", "0.10", 1, "F32LE 2 48000", "player", follower=True),
          row("R", 50, 1024, 44100, "0.01", "0.02", 0, "S16LE 2 44100", "desk_out"),
          row("R", 51, 1024, 44100, "0.01", "0.01", 0, "F32LE 2 44100", "browser", follower=True)]
TWO_DRIVERS = "\n".join([HDR, *FIRST, HDR, *SECOND]) + "\n"

SETTINGS = """Found "settings" metadata 35
update: id:0 key:'log.level' value:'2' type:''
update: id:0 key:'clock.rate' value:'48000' type:''
update: id:0 key:'clock.allowed-rates' value:'[ 44100, 48000, 88200, 96000, 176400, 192000 ]' type:''
update: id:0 key:'clock.quantum' value:'1024' type:''
update: id:0 key:'clock.min-quantum' value:'32' type:''
update: id:0 key:'clock.max-quantum' value:'2048' type:''
update: id:0 key:'clock.force-quantum' value:'128' type:''
update: id:0 key:'clock.force-rate' value:'0' type:''
"""


def load(path, name):
    loader = SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def strict(text):
    """json.loads that refuses NaN / Infinity (RFC 8259)."""
    def bad(tok):
        raise ValueError(f"non-RFC 8259 constant {tok}")
    return json.loads(text, parse_constant=bad)


class DriverParseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = load(WATCH, "g47_pw_err_watch")

    def test_driver_with_most_followers_from_last_frame(self):
        d = self.w.parse_driver(TWO_DRIVERS)
        self.assertEqual(set(d), DRIVER_KEYS)
        self.assertEqual(d, {"name": "studio_out", "id": 40, "quantum": 128, "rate": 48000, "latency_ms": 2.67,
                             "dsp_load": 0.31, "busy_over_quantum": 0.31, "xruns": 3})

    def test_unmeasured_rows_are_skipped(self):
        # Only '???' / '---' rows (pw-top's first frame, an idle driver): no driver at all.
        self.assertIsNone(self.w.parse_driver("\n".join([HDR, *FIRST, HDR, SECOND[0]])))
        self.assertIsNone(self.w.parse_driver("\n".join([HDR, *FIRST])))
        # A '???' driver with the higher QUANT is not picked; its followers count for nobody.
        out = "\n".join([HDR, row("R", 60, 2048, 48000, "???", "???", 9, "S32LE 2 48000", "idle_out"),
                         row("R", 61, 2048, 48000, "0.01", "0.01", 0, "F32LE 2 48000", "a", follower=True),
                         row("R", 62, 2048, 48000, "0.01", "0.01", 0, "F32LE 2 48000", "b", follower=True),
                         SECOND[4], SECOND[5]])
        d = self.w.parse_driver(out)
        self.assertEqual((d["name"], d["quantum"], d["rate"], d["latency_ms"]), ("desk_out", 1024, 44100, 23.22))

    def test_tie_keeps_first_and_zero_rate_is_not_a_driver(self):
        out = "\n".join([HDR, row("R", 70, 0, 0, "0.00", "0.00", 0, "", "zero_out"),
                         row("R", 71, 0, 0, "0.00", "0.00", 0, "", "x", follower=True),
                         SECOND[4], SECOND[1]])
        self.assertEqual(self.w.parse_driver(out)["name"], "desk_out")
        self.assertIsNone(self.w.parse_driver("\n".join([HDR, row("R", 70, 0, 0, "0.00", "0.00", 0, "", "z")])))

    def test_rme_driver_hidden_unless_rme(self):
        out = "\n".join([HDR, row("R", 80, 64, 96000, "0.10", "0.50", 2, "S32LE 2 96000", "rme_phones"),
                         row("R", 81, 64, 96000, "0.01", "0.01", 0, "F32LE 2 96000", "daw", follower=True),
                         SECOND[4]])
        self.assertEqual(self.w.parse_driver(out)["name"], "desk_out")
        d = self.w.parse_driver(out, rme=True)
        self.assertEqual((d["name"], d["latency_ms"], d["dsp_load"]), ("rme_phones", 0.67, 0.5))

    def test_non_finite_load_becomes_null(self):
        d = self.w.parse_driver("\n".join([HDR, row("R", 90, 256, 48000, "inf", "nan", 0, "S32LE 2 48000", "o")]))
        self.assertIsNone(d["dsp_load"])
        strict(json.dumps(d, allow_nan=False))

    def test_garbage_and_empty(self):
        for out in ("", None, "pw-top: no such server\n", HDR + "\nnot a row at all, really not one\n"):
            self.assertIsNone(self.w.parse_driver(out))

    def test_err_parse_unchanged(self):
        self.assertEqual(self.w.parse_pw_top(TWO_DRIVERS),
                         {"studio_out#40": 3, "synth#41": 0, "player#42": 1, "desk_out#50": 0, "browser#51": 0})


class Stubbed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="g47-test-")
        self.home = os.path.join(self.tmp, "home")
        self.guard = os.path.join(self.tmp, "guard")
        os.makedirs(self.home)
        self.called = os.path.join(self.tmp, "called")
        open(self.called, "w").close()
        for tool in GUARDED:
            write(os.path.join(self.guard, tool), f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 1\n', 0o755)
        self.env = {**os.environ, "HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"),
                    "PATH": f"{self.guard}:{os.environ.get('PATH', '')}"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def replay(self, tool, text):
        fx = os.path.join(self.tmp, f"{tool}.fixture")
        write(fx, text)
        write(os.path.join(self.guard, tool), f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\ncat "{fx}"\n', 0o755)

    def calls(self):
        with open(self.called) as f:
            return [ln for ln in f.read().splitlines() if ln.split()[0] != "lsusb"]

    def run_cmd(self, *args):
        return sp.run(list(args), env=self.env, capture_output=True, text=True, stdin=sp.DEVNULL, timeout=60)


class PwErrWatchDriverJsonTests(Stubbed):
    def test_counted_and_streaming_json_carry_driver(self):
        self.replay("pw-top", TWO_DRIVERS)
        r = self.run_cmd(WATCH, "--count", "2", "--interval", "0.05", "--json")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        rep = strict(r.stdout)
        self.assertEqual(set(rep["driver"]), DRIVER_KEYS)
        self.assertEqual(rep["driver"]["name"], "studio_out")
        self.assertEqual([s["driver"]["quantum"] for s in rep["samples"]], [128, 128])
        self.assertEqual(rep["nodes"]["studio_out#40"], 3)
        self.assertEqual(self.calls(), ["pw-top -b -n 2"] * 2)

    def test_streaming_lines_and_no_driver(self):
        self.replay("pw-top", "\n".join([HDR, *FIRST, HDR, SECOND[0]]) + "\n")
        p = sp.Popen([WATCH, "--json", "--interval", "0.05"], env=self.env, stdout=sp.PIPE, stderr=sp.PIPE,
                     stdin=sp.DEVNULL, text=True)
        with p:
            try:
                lines = [p.stdout.readline() for _ in range(2)]
            finally:
                p.kill()
        for ln in lines:
            ev = strict(ln)
            self.assertNotIn("driver", ev)   # no measured driver row: the key is absent
            self.assertEqual(ev["delta_total"], 0)
        r = self.run_cmd(WATCH, "--once", "--json")
        self.assertNotIn("driver", strict(r.stdout))

    def test_streaming_lines_carry_driver(self):
        self.replay("pw-top", TWO_DRIVERS)
        p = sp.Popen([WATCH, "--json", "--interval", "0.05"], env=self.env, stdout=sp.PIPE, stderr=sp.PIPE,
                     stdin=sp.DEVNULL, text=True)
        with p:
            try:
                lines = [p.stdout.readline() for _ in range(3)]
            finally:
                p.kill()
        evs = [strict(ln) for ln in lines]
        self.assertEqual([ev["poll"] for ev in evs], [1, 2, 3])
        for ev in evs:
            self.assertEqual(set(ev["driver"]), DRIVER_KEYS)
            self.assertEqual((ev["driver"]["name"], ev["driver"]["xruns"]), ("studio_out", 3))

    def test_text_mode_shows_driver(self):
        self.replay("pw-top", TWO_DRIVERS)
        r = self.run_cmd(WATCH, "--once")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("driver studio_out: quantum 128 @ 48000 Hz (2.67 ms), DSP load 0.31, xruns 3", r.stdout)

    def test_help_runs_no_pw_top(self):
        r = self.run_cmd(WATCH, "--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn('"driver"', r.stdout)
        self.assertEqual(self.calls(), [])


class StatusGraphTests(Stubbed):
    @classmethod
    def setUpClass(cls):
        cls.m = load(CLI, "g47_omarchy_studio")

    def test_graph_from_settings_and_driver(self):
        meta = self.m.parse_settings_metadata(SETTINGS)
        g = self.m.graph_from(meta, {"dsp_load": 0.31})
        self.assertEqual(g, {"quantum": 128, "rate": 48000, "force_quantum": 128, "force_rate": 0,
                             "allowed_rates": [44100, 48000, 88200, 96000, 176400, 192000], "latency_ms": 2.67,
                             "dsp_load": 0.31})
        meta["clock.force-rate"] = "96000"
        self.assertEqual((self.m.graph_from(meta)["rate"], self.m.graph_from(meta)["latency_ms"]), (96000, 1.33))

    def test_graph_degrades_to_nulls(self):
        for meta, drv in (({}, None), (None, None), ({"clock.rate": "junk"}, {"dsp_load": float("nan")}),
                          ({"clock.rate": "0", "clock.quantum": "0"}, {"dsp_load": float("inf")})):
            g = self.m.graph_from(meta, drv)
            self.assertEqual(set(g), GRAPH_KEYS)
            self.assertIsNone(g["latency_ms"])
            self.assertIsNone(g["dsp_load"])
            strict(json.dumps(g, allow_nan=False))
        self.assertEqual(self.m.graph_from({}), dict.fromkeys(GRAPH_KEYS))

    def test_plain_status_and_no_audio_run_no_pipewire_tool(self):
        for args in (["--json", "status"], ["status", "--json", "--no-audio"], ["status", "--graph", "--no-audio", "--json"]):
            r = self.run_cmd(CLI, *args)
            self.assertEqual((r.returncode, r.stderr), (0, ""), args)
            self.assertEqual(strict(r.stdout)["graph"], dict.fromkeys(GRAPH_KEYS), args)
        r = self.run_cmd(CLI, "status")
        self.assertIn("Graph: not read", r.stdout)
        self.assertEqual(self.calls(), [])

    def test_status_graph_reads_passively(self):
        self.replay("pw-metadata", SETTINGS)
        self.replay("pw-top", TWO_DRIVERS)
        r = self.run_cmd(CLI, "--json", "status", "--graph")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        d = strict(r.stdout)
        self.assertEqual(d["command"], "status")
        self.assertEqual(d["graph"]["quantum"], 128)
        self.assertEqual(d["graph"]["dsp_load"], 0.31)
        self.assertEqual(d["graph"]["allowed_rates"][-1], 192000)
        # exactly the two passive reads: pw-metadata with no key or value (sets nothing), one pw-top run
        self.assertEqual(self.calls(), ["pw-metadata -n settings 0", "pw-top -b -n 2"])
        r = self.run_cmd(CLI, "status", "--graph")
        self.assertIn("Graph: quantum 128 @ 48000 Hz (2.67 ms), force quantum 128, force rate 0", r.stdout)
        self.assertIn("DSP load 0.31", r.stdout)

    def test_status_graph_without_pipewire(self):
        # pw-metadata and pw-top stubs exit 1 with no output: PipeWire absent. Graph is all nulls, exit 0.
        r = self.run_cmd(CLI, "--json", "status", "--graph")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(strict(r.stdout)["graph"], dict.fromkeys(GRAPH_KEYS))
        self.assertIn("Graph: PipeWire settings not readable", self.run_cmd(CLI, "status", "--graph").stdout)
        # and with the tools missing from PATH entirely
        os.remove(os.path.join(self.guard, "pw-metadata"))
        os.remove(os.path.join(self.guard, "pw-top"))
        self.env["PATH"] = self.guard
        py = shutil.which("python3", path=os.environ.get("PATH"))
        r = sp.run([py, CLI, "--json", "status", "--graph"], env=self.env, capture_output=True, text=True,
                   stdin=sp.DEVNULL, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(strict(r.stdout)["graph"], dict.fromkeys(GRAPH_KEYS))

    def test_linked_install_finds_the_parser_and_writes_no_bytecode(self):
        # install.sh always links omarchy-studio into the checkout; status --graph loads the checkout's
        # audit/pw-err-watch through the link and leaves no __pycache__ behind.
        kit = os.path.join(self.tmp, "kit")
        os.makedirs(os.path.join(kit, "audit"))
        shutil.copy2(CLI, os.path.join(kit, "omarchy-studio"))
        shutil.copy2(WATCH, os.path.join(kit, "audit", "pw-err-watch"))
        link = os.path.join(self.tmp, "bin", "omarchy-studio")
        os.makedirs(os.path.dirname(link))
        os.symlink(os.path.join(kit, "omarchy-studio"), link)
        self.replay("pw-metadata", SETTINGS)
        self.replay("pw-top", TWO_DRIVERS)
        r = self.run_cmd(link, "--json", "status", "--graph")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(strict(r.stdout)["graph"]["dsp_load"], 0.31)
        self.assertEqual(sorted(os.listdir(kit)), ["audit", "omarchy-studio"])
        self.assertEqual(os.listdir(os.path.join(kit, "audit")), ["pw-err-watch"])

    def test_usage(self):
        self.assertEqual(self.m.parse_args(["status", "--graph"])[:2], ("status", {"--graph"}))
        r = self.run_cmd(CLI, "status", "--graphs")
        self.assertEqual(r.returncode, 2)
        self.assertIn("status [--graph] [--no-audio]", self.run_cmd(CLI, "--help").stdout)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
