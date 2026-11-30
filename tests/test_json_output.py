#!/usr/bin/env python3
"""Offline tests for consistent --json output, --help, and unknown-flag safety
across config-audit, whatis, audit/footprint, omarchy-audio-audit, and
omarchy-audio-watch.

Runs with no audio, no RME device (stubbed lsusb), no sudo, and no writes to
the real HOME.
"""
import json
import os
import shutil
import subprocess as sp
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


class ConsistentJsonOutputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-json-test-")
        self.home = os.path.join(self.tmp, "home")
        self.guard = os.path.join(self.tmp, "guard")
        self.nousb = os.path.join(self.tmp, "nousb")
        os.makedirs(self.home)
        os.makedirs(self.guard)
        os.makedirs(self.nousb)
        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()

        # RME absent stub
        lsusb = os.path.join(self.nousb, "lsusb")
        with open(lsusb, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(lsusb, 0o755)

        # Guard stubs: nothing in these tests may play audio, touch RME, or run sudo/stress
        for tool in ("pw-play", "pw-cat", "pw-record", "pw-metadata", "adi2", "sudo", "stress-ng"):
            p = os.path.join(self.guard, tool)
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 1\n')
            os.chmod(p, 0o755)

        self.state_home = os.path.join(self.home, ".local", "state")
        self.env = os.environ.copy()
        self.env.update({
            "HOME": self.home,
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
            "XDG_STATE_HOME": self.state_home,
            "PATH": f"{self.guard}:{self.nousb}:{os.environ.get('PATH', '')}",
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cmd(self, relpath, *args):
        return sp.run(
            [os.path.join(REPO, relpath), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def assert_guard_unused(self):
        with open(self.called) as f:
            called = f.read().strip()
        self.assertEqual(called, "", f"Guard stubs were executed:\n{called}")

    def parse_json(self, proc, label):
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            self.fail(f"{label} did not emit valid JSON: {e}\nstdout={proc.stdout!r}\nstderr={proc.stderr!r}")

    # ------------------------------------------------------------------ help & unknown flags
    def test_all_five_commands_help_and_unknown_flags(self):
        help_cases = [
            ("config-audit", "usage: config-audit"),
            ("whatis", "whatis"),
            ("audit/footprint", "usage: footprint"),
            ("omarchy-audio-audit", "usage: omarchy-audio-audit"),
            ("omarchy-audio-watch", "omarchy-audio-watch"),
        ]
        for script, expected in help_cases:
            for args in (("-h",), ("--help",), ("--help", "--json")):
                with self.subTest(script=script, args=args):
                    r = self.run_cmd(script, *args)
                    self.assertEqual(r.returncode, 0, f"{script} {args} stderr={r.stderr}")
                    self.assertIn(expected, r.stdout)
                    self.assertEqual(r.stderr, "")

        bad_cases = [
            ("config-audit", ("--no-such-flag",)),
            ("config-audit", ("--json", "--no-such-flag")),
            ("whatis", ("--no-such-flag",)),
            ("whatis", ("--json", "--no-such-flag")),
            ("audit/footprint", ("--no-such-flag",)),
            ("audit/footprint", ("--json", "--no-such-flag")),
            ("audit/footprint", ("compare", "onlyone", "--json")),
            ("audit/footprint", ("bad/name", "--json")),
            ("audit/footprint", ("list", "extra", "--json")),
            ("omarchy-audio-audit", ("--no-such-flag",)),
            ("omarchy-audio-audit", ("status", "--no-such-flag")),
            ("omarchy-audio-audit", ("report", "--no-such-flag")),
            ("omarchy-audio-audit", ("report", "../escape", "--json")),
            ("omarchy-audio-audit", ("--loads",)),
            ("omarchy-audio-audit", ("--sudo", "bogus")),
            ("omarchy-audio-watch", ("--no-such-flag",)),
            ("omarchy-audio-watch", ("status", "--no-such-flag")),
            ("omarchy-audio-watch", ("report",)),
            ("omarchy-audio-watch", ("report", "--no-such-flag")),
            ("omarchy-audio-watch", ("report", "--since")),
            ("omarchy-audio-watch", ("run", "--json")),
        ]
        for script, args in bad_cases:
            with self.subTest(script=script, args=args):
                r = self.run_cmd(script, *args)
                self.assertEqual(r.returncode, 2, f"{script} {args}: rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
                self.assertEqual(r.stdout, "")
                self.assertTrue(r.stderr.strip())

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(self.state_home))

    # ------------------------------------------------------------------ config-audit
    def test_config_audit_json(self):
        r = self.run_cmd("config-audit", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = self.parse_json(r, "config-audit --json")
        self.assertEqual(data["command"], "config-audit")
        self.assertEqual(data["rme_module"], "off")
        self.assertIsInstance(data["ok"], bool)
        self.assertIsInstance(data["files"], list)
        self.assertIsInstance(data["findings"], list)
        self.assertEqual(data["summary"]["files"], len(data["files"]))
        for f in data["findings"]:
            self.assertNotIn(self.home, f.get("file", ""))
        self.assert_guard_unused()

    # ------------------------------------------------------------------ whatis
    def test_whatis_json(self):
        # Bare --json defaults to audio mode
        r_bare = self.run_cmd("whatis", "--json")
        self.assertEqual(r_bare.returncode, 0, r_bare.stderr)
        d_bare = self.parse_json(r_bare, "whatis --json")
        self.assertEqual(d_bare["command"], "whatis")
        self.assertEqual(d_bare["mode"], "audio")
        self.assertEqual(d_bare["count"], len(d_bare["apps"]))

        # Explicit --audio --json and own PID --json
        r_pid = self.run_cmd("whatis", str(os.getpid()), "--json")
        self.assertEqual(r_pid.returncode, 0, r_pid.stderr)
        d_pid = self.parse_json(r_pid, "whatis PID --json")
        self.assertEqual(d_pid["command"], "whatis")
        self.assertEqual(d_pid["mode"], "pid")
        self.assertEqual(d_pid["query"], os.getpid())
        self.assertEqual(d_pid["count"], 1)
        self.assertTrue(d_pid["apps"][0]["alive"])

        # Missing PID still returns valid JSON
        r_miss = self.run_cmd("whatis", "99999999", "--json")
        self.assertEqual(r_miss.returncode, 0, r_miss.stderr)
        d_miss = self.parse_json(r_miss, "whatis 99999999 --json")
        self.assertEqual(d_miss["count"], 1)
        self.assertFalse(d_miss["apps"][0]["alive"])
        self.assert_guard_unused()

    # ------------------------------------------------------------------ audit/footprint
    def test_footprint_json_list_and_compare(self):
        # Empty state dir: bare --json and list --json
        for args in (("--json",), ("list", "--json"), ("status", "--json")):
            r = self.run_cmd("audit/footprint", *args)
            self.assertEqual(r.returncode, 0, r.stderr)
            d = self.parse_json(r, f"footprint {args}")
            self.assertEqual(d["command"], "footprint")
            self.assertEqual(d["mode"], "list")
            self.assertEqual(d["rme_module"], "off")
            self.assertEqual(d["count"], 0)
            self.assertEqual(d["snapshots"], [])

        # Populate two synthetic snapshots and test list + compare --json
        fp_dir = os.path.join(self.state_home, "omarchy-studio", "footprint")
        os.makedirs(fp_dir, exist_ok=True)
        snap_a = {
            "name": "idle", "time": "2026-11-29 10:00:00", "secs": 30,
            "cpu_busy_pct": 4.5, "top_cpu_pct_of_one_core": [["pipewire", 1.2]],
            "memory": {"total_gb": 32.0, "used_gb": 8.0, "available_gb": 24.0, "swap_used_gb": 0.0},
            "processes": 200, "threads": 900, "loadavg": ["0.40", "0.35", "0.30"],
            "pkg_temp_c": {"min": 40.0, "avg": 42.0, "max": 45.0}, "avg_core_mhz": 2400,
            "rme_module": "off", "pipewire_running_nodes": {}, "pipewire_settings": {},
            "daw_running": False, "bitwig_running": False,
        }
        snap_b = {
            "name": "daw", "time": "2026-11-29 10:05:00", "secs": 30,
            "cpu_busy_pct": 18.0, "top_cpu_pct_of_one_core": [["pipewire", 2.0], ["reaper", 45.0]],
            "memory": {"total_gb": 32.0, "used_gb": 11.5, "available_gb": 20.5, "swap_used_gb": 0.0},
            "processes": 210, "threads": 1050, "loadavg": ["1.80", "1.20", "0.80"],
            "pkg_temp_c": {"min": 50.0, "avg": 54.0, "max": 58.0}, "avg_core_mhz": 3800,
            "rme_module": "off", "pipewire_running_nodes": {}, "pipewire_settings": {},
            "daw_running": True, "bitwig_running": False,
        }
        with open(os.path.join(fp_dir, "idle.json"), "w") as f:
            json.dump(snap_a, f)
        with open(os.path.join(fp_dir, "daw.json"), "w") as f:
            json.dump(snap_b, f)

        r_list = self.run_cmd("audit/footprint", "--json")
        self.assertEqual(r_list.returncode, 0, r_list.stderr)
        d_list = self.parse_json(r_list, "footprint --json (populated)")
        self.assertEqual(d_list["count"], 2)
        self.assertEqual({s["name"] for s in d_list["snapshots"]}, {"idle", "daw"})

        r_cmp = self.run_cmd("audit/footprint", "compare", "idle", "daw", "--json")
        self.assertEqual(r_cmp.returncode, 0, r_cmp.stderr)
        d_cmp = self.parse_json(r_cmp, "footprint compare --json")
        self.assertEqual(d_cmp["command"], "footprint")
        self.assertEqual(d_cmp["mode"], "compare")
        self.assertEqual(d_cmp["metrics"]["cpu_busy_pct"]["delta"], 13.5)
        self.assertEqual(d_cmp["metrics"]["memory_used_gb"]["delta"], 3.5)
        self.assertEqual(d_cmp["new_top_cpu_in_b"], [["reaper", 45.0]])

        r_miss = self.run_cmd("audit/footprint", "compare", "idle", "nope", "--json")
        self.assertEqual(r_miss.returncode, 1)
        self.assertIn("not found", r_miss.stderr)
        self.assert_guard_unused()

    # ------------------------------------------------------------------ omarchy-audio-audit
    def test_audio_audit_json_status_and_report(self):
        # Empty state dir: bare --json, status --json, report --json
        for args in (("--json",), ("status", "--json"), ("--status", "--json")):
            r = self.run_cmd("omarchy-audio-audit", *args)
            self.assertEqual(r.returncode, 0, r.stderr)
            d = self.parse_json(r, f"omarchy-audio-audit {args}")
            self.assertEqual(d["command"], "omarchy-audio-audit")
            self.assertEqual(d["mode"], "status")
            self.assertEqual(d["rme_module"], "off")
            self.assertEqual(d["run_count"], 0)
            self.assertIsNone(d["latest_id"])
            self.assertIsInstance(d["tools"], dict)

        r_empty_rep = self.run_cmd("omarchy-audio-audit", "report", "--json")
        self.assertEqual(r_empty_rep.returncode, 0, r_empty_rep.stderr)
        d_empty_rep = self.parse_json(r_empty_rep, "omarchy-audio-audit report --json (empty)")
        self.assertEqual(d_empty_rep["command"], "omarchy-audio-audit")
        self.assertEqual(d_empty_rep["mode"], "report")
        self.assertFalse(d_empty_rep["found"])
        self.assertIsNone(d_empty_rep["report"])

        # Populate a synthetic saved audit and verify status + report --json
        run_id = "20261129-1000-quick"
        run_dir = os.path.join(self.state_home, "omarchy-studio", "audit", run_id)
        os.makedirs(run_dir, exist_ok=True)
        sample_rep = {
            "id": run_id,
            "took_min": 3.5,
            "args": ["--quick", "--no-root"],
            "phases": {"idle": {"sweep": [{"quantum": 128, "valid": True, "xruns": 0}]}},
            "watch_seed": {"per_load": {"idle": {"smallest_clean_quantum": 128, "sched_worst_us": None}}},
            "notes": ["Root latency probes skipped (--no-root)."],
        }
        with open(os.path.join(run_dir, "audit.json"), "w") as f:
            json.dump(sample_rep, f)

        r_st = self.run_cmd("omarchy-audio-audit", "status", "--json")
        self.assertEqual(r_st.returncode, 0, r_st.stderr)
        d_st = self.parse_json(r_st, "omarchy-audio-audit status --json (populated)")
        self.assertEqual(d_st["run_count"], 1)
        self.assertEqual(d_st["latest_id"], run_id)

        r_rep = self.run_cmd("omarchy-audio-audit", "report", "--json")
        self.assertEqual(r_rep.returncode, 0, r_rep.stderr)
        d_rep = self.parse_json(r_rep, "omarchy-audio-audit report --json (populated)")
        self.assertTrue(d_rep["found"])
        self.assertEqual(d_rep["id"], run_id)
        self.assertEqual(d_rep["report"]["took_min"], 3.5)

        r_miss = self.run_cmd("omarchy-audio-audit", "report", "no-such-run", "--json")
        self.assertEqual(r_miss.returncode, 1)
        d_miss = self.parse_json(r_miss, "omarchy-audio-audit report no-such-run --json")
        self.assertFalse(d_miss["found"])
        self.assertEqual(d_miss["error"], "audit not found")
        self.assert_guard_unused()

    # ------------------------------------------------------------------ omarchy-audio-watch
    def test_audio_watch_json_status_report_and_event(self):
        # Empty state dir
        for args in (("--json",), ("status", "--json")):
            r = self.run_cmd("omarchy-audio-watch", *args)
            self.assertEqual(r.returncode, 0, r.stderr)
            d = self.parse_json(r, f"omarchy-audio-watch {args}")
            self.assertEqual(d["command"], "omarchy-audio-watch")
            self.assertEqual(d["mode"], "status")
            self.assertEqual(d["rme_module"], "off")
            self.assertEqual(d["sample_count"], 0)
            self.assertIsNone(d["latest"])

        r_empty_rep = self.run_cmd("omarchy-audio-watch", "report", "--json")
        self.assertEqual(r_empty_rep.returncode, 0, r_empty_rep.stderr)
        d_empty_rep = self.parse_json(r_empty_rep, "omarchy-audio-watch report --json (empty)")
        self.assertEqual(d_empty_rep["command"], "omarchy-audio-watch")
        self.assertEqual(d_empty_rep["mode"], "report")
        self.assertEqual(d_empty_rep["sample_count"], 0)
        self.assertEqual(d_empty_rep["periods"], [])

        # Populate synthetic samples (including a fake NVMe serial + xrun_rme_nodes)
        wdir = os.path.join(self.state_home, "omarchy-studio", "watch")
        os.makedirs(wdir, exist_ok=True)
        samples = [
            {
                "ts": "2026-11-29T10:00:00", "activity": "idle", "gpu": None,
                "cpu": {"temp": 44.0, "busy_pct": 4.0, "throttle_ms": 0, "avg_mhz": 3000},
                "nvme": {"FAKE-SERIAL-001": {"ctrl": "nvme0", "model": "Generic NVMe", "temp": 38.0, "pm_qos_us": "2000"}},
                "xruns": 0, "xrun_rme_nodes": 0, "xid": [], "self_cpu_s": 0.01,
            },
            {
                "ts": "2026-11-29T10:00:30", "activity": "daw", "gpu": None,
                "cpu": {"temp": 52.0, "busy_pct": 22.0, "throttle_ms": 0, "avg_mhz": 4000},
                "nvme": {"FAKE-SERIAL-001": {"ctrl": "nvme0", "model": "Generic NVMe", "temp": 39.0, "pm_qos_us": "2000"}},
                "xruns": 1, "xrun_rme_nodes": 0, "xid": [], "self_cpu_s": 0.02,
            },
        ]
        with open(os.path.join(wdir, "2026-11-29.jsonl"), "w") as f:
            for s in samples:
                f.write(json.dumps(s) + "\n")

        # Event --json
        r_ev = self.run_cmd("omarchy-audio-watch", "event", "session start", "--json")
        self.assertEqual(r_ev.returncode, 0, r_ev.stderr)
        d_ev = self.parse_json(r_ev, "omarchy-audio-watch event --json")
        self.assertEqual(d_ev["mode"], "event")
        self.assertEqual(d_ev["event"], "session start")

        # Status --json: verify NVMe serial not exposed and RME field omitted when RME off
        r_st = self.run_cmd("omarchy-audio-watch", "status", "--json")
        self.assertEqual(r_st.returncode, 0, r_st.stderr)
        self.assertNotIn("FAKE-SERIAL-001", r_st.stdout)
        d_st = self.parse_json(r_st, "omarchy-audio-watch status --json (populated)")
        self.assertEqual(d_st["sample_count"], 2)
        self.assertEqual(d_st["event_count"], 1)
        self.assertIn("nvme0", d_st["latest"]["nvme"])
        self.assertNotIn("xrun_rme_nodes", d_st["latest"])

        # Report --json without HTML path
        r_rep = self.run_cmd("omarchy-audio-watch", "report", "--json")
        self.assertEqual(r_rep.returncode, 0, r_rep.stderr)
        self.assertNotIn("FAKE-SERIAL-001", r_rep.stdout)
        d_rep = self.parse_json(r_rep, "omarchy-audio-watch report --json (populated)")
        self.assertEqual(d_rep["sample_count"], 2)
        self.assertEqual(len(d_rep["periods"]), 2)
        self.assertIsNone(d_rep["html_path"])

        # Report OUT.html --json writes HTML and emits JSON
        html_out = os.path.join(self.tmp, "watch-report.html")
        r_rep_html = self.run_cmd("omarchy-audio-watch", "report", html_out, "--json")
        self.assertEqual(r_rep_html.returncode, 0, r_rep_html.stderr)
        d_rep_html = self.parse_json(r_rep_html, "omarchy-audio-watch report OUT.html --json")
        self.assertTrue(os.path.isfile(html_out))
        self.assertEqual(d_rep_html["html_path"], html_out)
        self.assert_guard_unused()


if __name__ == "__main__":
    unittest.main()
