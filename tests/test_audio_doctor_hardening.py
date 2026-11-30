#!/usr/bin/env python3
"""Offline hardening tests for audio-doctor (G24 dead capture, --json) and audit/pw-err-watch.

Runs with zero audio played, no device access, no sudo, and no writes to the real HOME.
"""
from array import array
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import math
import os
import shutil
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


def make_f32_pcm(frames, channels=2, value=0.0):
    buf = array("f", [value] * (frames * channels))
    return buf.tobytes()


class DeadCaptureG24Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ad = load_script("audio-doctor", "test_ad_hardening_mod")

    def test_zero_bytes_is_dead_capture_not_silent(self):
        res = self.ad.classify_capture(b"", ch=2, secs=1.0, bytes_mid=0)
        self.assertEqual(res["status"], "dead_capture")
        self.assertIsNone(res["level"])
        self.assertEqual(res["frames"], 0)
        self.assertIn("0 bytes", res["reason"])
        self.assertIn("capture pointer", res["reason"])

    def test_stalled_capture_pointer_mid_equals_end_is_dead_capture(self):
        data = make_f32_pcm(12000, channels=2, value=0.0)
        res = self.ad.classify_capture(data, ch=2, secs=1.0, bytes_mid=len(data))
        self.assertEqual(res["status"], "dead_capture")
        self.assertIsNone(res["level"])
        self.assertIn("stalled", res["reason"])

    def test_severe_frame_shortfall_pcm_restarting_is_dead_capture(self):
        # 1.0s at 48 kHz expects ~48000 frames; 500 frames (<10%) indicates PCM restarting
        data = make_f32_pcm(500, channels=2, value=0.0)
        res = self.ad.classify_capture(data, ch=2, secs=1.0, bytes_mid=100)
        self.assertEqual(res["status"], "dead_capture")
        self.assertIsNone(res["level"])
        self.assertIn("restarting", res["reason"])

    def test_early_exit_with_error_is_dead_capture(self):
        data = make_f32_pcm(48000, channels=2, value=0.0)
        res = self.ad.classify_capture(
            data, ch=2, secs=1.0, bytes_mid=len(data) // 2,
            exited_early=True, returncode=1, stderr="pw-record: stream error: broken pipe\n",
        )
        self.assertEqual(res["status"], "dead_capture")
        self.assertIn("exited early", res["reason"])
        self.assertIn("broken pipe", res["reason"])

    def test_advancing_zero_samples_is_plain_silent(self):
        data = make_f32_pcm(48000, channels=2, value=0.0)
        res = self.ad.classify_capture(data, ch=2, secs=1.0, bytes_mid=len(data) // 2)
        self.assertEqual(res["status"], "silent")
        self.assertEqual(res["level"], float("-inf"))
        self.assertEqual(res["frames"], 48000)

    def test_advancing_nonzero_samples_is_ok_with_db(self):
        data = make_f32_pcm(48000, channels=2, value=0.25)
        res = self.ad.classify_capture(data, ch=2, secs=1.0, bytes_mid=len(data) // 2)
        self.assertEqual(res["status"], "ok")
        self.assertAlmostEqual(res["level"], round(20 * math.log10(0.25), 1), places=1)

    def test_fmt_db_distinguishes_dead_capture_from_silent(self):
        self.assertEqual(self.ad.fmt_db(None, "dead_capture"), "DEAD (capture stalled)")
        self.assertEqual(self.ad.fmt_db(float("-inf"), "silent"), "SILENT")
        self.assertEqual(self.ad.fmt_db(-12.0, "ok"), "-12.0 dBFS")


class AudioDoctorJsonAndEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ad = load_script("audio-doctor", "test_ad_json_mod")

    def _run_main(self, argv, *, meter_res, sinks, sink_inputs, nodes, links=None, rme_on=False):
        ad = self.ad
        fake_ctx = mock.MagicMock()
        fake_ctx.since = 0
        fake_ctx.owner.return_value = {"pid": 4242, "name": "player", "label": "Player", "runtime": "native"}
        fake_hw = {"alsa_cards": [{"index": 0, "id": "USB", "desc": "Generic USB Audio"}],
                   "usb_audio": ["Generic USB Audio"], "bt_connected": []}
        fake_svc = {u: {"state": "active", "since_mono_us": 100}
                    for u in ("pipewire", "pipewire-pulse", "wireplumber")}

        def fake_pactl_json(what):
            if what == "sinks":
                return sinks
            if what == "sink-inputs":
                return sink_inputs
            if what == "cards":
                return []
            return []

        def fake_run(cmd, timeout=6):
            if cmd[:2] == ["pactl", "get-default-sink"]:
                return sinks[0]["name"] if sinks else ""
            return ""

        buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["audio-doctor", *argv]), \
             mock.patch.object(ad.confaudit, "rme_present", return_value=rme_on), \
             mock.patch.object(ad.confaudit, "audit", return_value=([], [])), \
             mock.patch.object(ad, "services", return_value=fake_svc), \
             mock.patch.object(ad, "hardware", return_value=fake_hw), \
             mock.patch.object(ad, "graph", return_value=(dict(nodes), list(links or []), [])), \
             mock.patch.object(ad.whatis, "Context", return_value=fake_ctx), \
             mock.patch.object(ad.whatis, "survey_audio", return_value=[]), \
             mock.patch.object(ad, "pactl_json", side_effect=fake_pactl_json), \
             mock.patch.object(ad, "run", side_effect=fake_run), \
             mock.patch.object(ad, "meter", return_value=meter_res), \
             mock.patch.object(ad, "rme_check", return_value=None), \
             mock.patch("sys.stdout", buf):
            ad.main()
        return buf.getvalue()

    def test_dead_capture_sink_emits_break_and_valid_json(self):
        sink_name = "alsa_output.usb-Generic_USB-00.analog-stereo"
        sinks = [{
            "index": 1, "name": sink_name, "description": "Generic USB Stereo",
            "state": "RUNNING", "mute": False,
            "volume": {"front-left": {"value_percent": "80%"}},
            "channel_map": "front-left,front-right",
        }]
        nodes = {10: {"id": 10, "props": {"node.name": sink_name, "media.class": "Audio/Sink"}, "state": "running"}}
        meter_res = {
            f"sink:{sink_name}": {
                "level": None, "status": "dead_capture", "bytes": 0,
                "frames": 0, "expected_frames": 48000,
                "reason": "0 bytes captured (capture pointer did not advance / PCM dead or restarting)",
            }
        }
        out = self._run_main(["--json"], meter_res=meter_res, sinks=sinks, sink_inputs=[], nodes=nodes)
        self.assertNotIn("-Infinity", out)
        self.assertNotIn("NaN", out)
        data = json.loads(out)
        for key in ("verdict", "issues", "services", "hardware", "sinks", "streams"):
            self.assertIn(key, data)
        self.assertFalse(data["ok"])
        self.assertTrue(data["verdict"].startswith("BROKEN at capture:"), data["verdict"])
        breaks = [i for i in data["issues"] if i["severity"] == "BREAK" and i["hop"] == "capture"]
        self.assertEqual(len(breaks), 1, data["issues"])
        self.assertIn("dead capture stream", breaks[0]["message"])
        self.assertEqual(data["sinks"][sink_name]["capture_status"], "dead_capture")

    def test_silent_sink_json_sanitizes_neg_inf_and_has_no_break(self):
        sink_name = "alsa_output.usb-Generic_USB-00.analog-stereo"
        sinks = [{
            "index": 1, "name": sink_name, "description": "Generic USB Stereo",
            "state": "RUNNING", "mute": False,
            "volume": {"front-left": {"value_percent": "80%"}},
            "channel_map": "front-left,front-right",
        }]
        nodes = {10: {"id": 10, "props": {"node.name": sink_name, "media.class": "Audio/Sink"}, "state": "running"}}
        meter_res = {
            f"sink:{sink_name}": {
                "level": float("-inf"), "status": "silent", "bytes": 384000,
                "frames": 48000, "expected_frames": 48000, "reason": "",
            }
        }
        out = self._run_main(["--json"], meter_res=meter_res, sinks=sinks, sink_inputs=[], nodes=nodes)
        self.assertNotIn("-Infinity", out)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["verdict"], "no break found in the chain")
        self.assertIsNone(data["sinks"][sink_name]["level"])
        self.assertEqual(data["sinks"][sink_name]["capture_status"], "silent")

    def test_corked_stream_with_zero_bytes_is_info_not_dead_capture_break(self):
        sink_name = "alsa_output.usb-Generic_USB-00.analog-stereo"
        sinks = [{
            "index": 1, "name": sink_name, "description": "Generic USB Stereo",
            "state": "RUNNING", "mute": False,
            "volume": {"front-left": {"value_percent": "80%"}},
            "channel_map": "front-left,front-right",
        }]
        sink_inputs = [{
            "sink": 1, "mute": False, "corked": True,
            "volume": {"front-left": {"value_percent": "100%"}},
            "channel_map": "front-left,front-right",
            "properties": {
                "object.id": "20", "application.name": "Player",
                "media.name": "Track 1", "application.process.id": "4242",
            },
        }]
        nodes = {
            10: {"id": 10, "props": {"node.name": sink_name, "media.class": "Audio/Sink"}, "state": "running"},
            20: {"id": 20, "props": {"node.name": "Player", "media.class": "Stream/Output/Audio"}, "state": "running"},
        }
        links = [{"out_node": 20, "in_node": 10, "state": "active"}]
        meter_res = {
            f"sink:{sink_name}": {"level": float("-inf"), "status": "silent", "bytes": 384000,
                                  "frames": 48000, "expected_frames": 48000, "reason": ""},
            "stream:20": {"level": None, "status": "dead_capture", "bytes": 0,
                          "frames": 0, "expected_frames": 48000, "reason": "0 bytes captured"},
        }
        out = self._run_main(["--json"], meter_res=meter_res, sinks=sinks, sink_inputs=sink_inputs,
                             nodes=nodes, links=links)
        data = json.loads(out)
        self.assertTrue(data["ok"], data["issues"])
        self.assertFalse(any(i["severity"] == "BREAK" for i in data["issues"]))
        self.assertTrue(any(i["severity"] == "INFO" and "corked" in i["message"] for i in data["issues"]))

    def test_error_state_capture_node_emits_break_and_gates_rme(self):
        sink_name = "alsa_output.usb-Generic_USB-00.analog-stereo"
        sinks = [{
            "index": 1, "name": sink_name, "description": "Generic USB Stereo",
            "state": "RUNNING", "mute": False,
            "volume": {"front-left": {"value_percent": "80%"}},
            "channel_map": "front-left,front-right",
        }]
        nodes = {
            10: {"id": 10, "props": {"node.name": sink_name, "media.class": "Audio/Sink"}, "state": "running"},
            30: {"id": 30, "props": {"node.name": "alsa_input.usb-Generic_Mic-00.mono", "media.class": "Audio/Source"}, "state": "error"},
            31: {"id": 31, "props": {"node.name": "rme_in", "media.class": "Audio/Source"}, "state": "error"},
        }
        meter_res = {
            f"sink:{sink_name}": {"level": float("-inf"), "status": "silent", "bytes": 384000,
                                  "frames": 48000, "expected_frames": 48000, "reason": ""},
        }
        out = self._run_main(["--json"], meter_res=meter_res, sinks=sinks, sink_inputs=[], nodes=nodes, rme_on=False)
        data = json.loads(out)
        breaks = [i for i in data["issues"] if i["severity"] == "BREAK" and i["hop"] == "capture"]
        self.assertEqual(len(breaks), 1)
        self.assertIn("alsa_input.usb-Generic_Mic-00.mono", breaks[0]["message"])
        self.assertNotIn("rme_in", out)

    def test_linked_uncorked_dead_capture_stream_reports_break_and_dead_text(self):
        sink_name = "alsa_output.usb-Generic_USB-00.analog-stereo"
        sinks = [{
            "index": 1, "name": sink_name, "description": "Generic USB Stereo",
            "state": "RUNNING", "mute": False,
            "volume": {"front-left": {"value_percent": "80%"}},
            "channel_map": "front-left,front-right",
        }]
        sink_inputs = [{
            "sink": 1, "mute": False, "corked": False,
            "volume": {"front-left": {"value_percent": "100%"}},
            "channel_map": "front-left,front-right",
            "properties": {
                "object.id": "20", "application.name": "Player",
                "media.name": "Track 1", "application.process.id": "4242",
            },
        }]
        nodes = {
            10: {"id": 10, "props": {"node.name": sink_name, "media.class": "Audio/Sink"}, "state": "running"},
            20: {"id": 20, "props": {"node.name": "Player", "media.class": "Stream/Output/Audio"}, "state": "running"},
        }
        links = [{"out_node": 20, "in_node": 10, "state": "active"}]
        meter_res = {
            f"sink:{sink_name}": {"level": float("-inf"), "status": "silent", "bytes": 384000,
                                  "frames": 48000, "expected_frames": 48000, "reason": ""},
            "stream:20": {"level": None, "status": "dead_capture", "bytes": 0,
                          "frames": 0, "expected_frames": 48000,
                          "reason": "0 bytes captured (capture pointer did not advance / PCM dead or restarting)"},
        }
        txt = self._run_main([], meter_res=meter_res, sinks=sinks, sink_inputs=sink_inputs,
                             nodes=nodes, links=links)
        self.assertIn("VERDICT: BROKEN at capture:", txt)
        self.assertIn("DEAD (capture stalled)", txt)
        self.assertIn("dead capture stream", txt)


class PwErrWatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.watch = load_script("audit/pw-err-watch", "test_pw_err_watch_mod")

    def test_parse_pw_top_skips_question_marks_and_gates_rme(self):
        sample = "\n".join([
            "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME",
            "R   40    128  48000  10.0us   5.0us  ???   0.00    0    S32LE 2 48000 alsa_output.usb-Focusrite-00.pro-output-0",
            "R   40    128  48000  10.0us   5.0us  0.01  0.01    4    S32LE 2 48000 alsa_output.usb-Focusrite-00.pro-output-0",
            "R   41    128  48000  10.0us   5.0us  ???   0.00    0    F32LE 2 48000  + REAPER",
            "R   42    128  48000  10.0us   5.0us  0.02  0.01    7    S32LE 2 48000 alsa_output.usb-RME_ADI-2_Pro-00.pro-output-0",
            "R   43    128  48000  10.0us   5.0us  0.01  0.01    2    F32LE 2 48000  + rme_phones",
        ])
        off = self.watch.parse_pw_top(sample, rme=False)
        self.assertEqual(off, {"alsa_output.usb-Focusrite-00.pro-output-0#40": 4})
        self.assertNotIn("REAPER#41", off)
        self.assertNotIn("rme_phones#43", off)

        on = self.watch.parse_pw_top(sample, rme=True)
        self.assertEqual(on["alsa_output.usb-RME_ADI-2_Pro-00.pro-output-0#42"], 7)
        self.assertEqual(on["rme_phones#43"], 2)
        self.assertNotIn("REAPER#41", on)

    def test_tracker_rebaselines_vanished_nodes_without_false_resets(self):
        tr = self.watch.ErrTracker()
        e1 = tr.update({"alsa_output.usb-Focusrite#40": 5, "REAPER#41": 1}, ts="2026-11-29T10:00:00")
        self.assertEqual(e1["delta_total"], 0)
        self.assertEqual(e1["vanished"], [])

        # ERR increases by 3 on #40
        e2 = tr.update({"alsa_output.usb-Focusrite#40": 8, "REAPER#41": 1}, ts="2026-11-29T10:00:02")
        self.assertEqual(e2["deltas"], {"alsa_output.usb-Focusrite#40": 3})
        self.assertEqual(e2["delta_total"], 3)
        self.assertEqual(e2["total_errors"], 3)

        # #40 vanishes (unplugged or unmeasured W/Q == ???)
        e3 = tr.update({"REAPER#41": 1}, ts="2026-11-29T10:00:04")
        self.assertEqual(e3["vanished"], ["alsa_output.usb-Focusrite#40"])
        self.assertEqual(e3["delta_total"], 0)
        self.assertNotIn("alsa_output.usb-Focusrite#40", tr.baseline)

        # #40 reappears with a lower counter (2) -> cleanly re-baselined, no false reset spike
        e4 = tr.update({"alsa_output.usb-Focusrite#40": 2, "REAPER#41": 1}, ts="2026-11-29T10:00:06")
        self.assertEqual(e4["added"], ["alsa_output.usb-Focusrite#40"])
        self.assertEqual(e4["deltas"], {})
        self.assertEqual(e4["delta_total"], 0)
        self.assertEqual(e4["total_errors"], 3)

        # Subsequent increase from 2 -> 4 records +2
        e5 = tr.update({"alsa_output.usb-Focusrite#40": 4, "REAPER#41": 1}, ts="2026-11-29T10:00:08")
        self.assertEqual(e5["deltas"], {"alsa_output.usb-Focusrite#40": 2})
        self.assertEqual(e5["total_errors"], 5)

    def test_cli_help_unknown_flags_and_json_poll(self):
        tmp = tempfile.mkdtemp(prefix="ad-pw-err-test-")
        try:
            bin_dir = os.path.join(tmp, "bin")
            home_dir = os.path.join(tmp, "home")
            os.makedirs(bin_dir)
            os.makedirs(home_dir)
            state_file = os.path.join(tmp, "poll_count")
            called_file = os.path.join(tmp, "called")
            open(called_file, "w").close()

            # Stub lsusb -> absent RME
            lsusb = os.path.join(bin_dir, "lsusb")
            with open(lsusb, "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(lsusb, 0o755)

            # Stub pw-top that emits W/Q == ??? on frame 1 and increments ERR on poll 2
            pw_top = os.path.join(bin_dir, "pw-top")
            with open(pw_top, "w") as f:
                f.write(f"""#!/bin/sh
echo "pw-top $*" >>"{called_file}"
n=0
[ -f "{state_file}" ] && n=$(cat "{state_file}")
n=$((n + 1))
echo "$n" >"{state_file}"
err=$((n * 2))
cat <<EOF
S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME
R   40    128  48000  10.0us   5.0us  ???   0.00    0    S32LE 2 48000 alsa_output.usb-Generic-00.pro-output-0
R   40    128  48000  10.0us   5.0us  0.01  0.01    $err    S32LE 2 48000 alsa_output.usb-Generic-00.pro-output-0
R   42    128  48000  10.0us   5.0us  0.01  0.01    9    S32LE 2 48000 alsa_output.usb-RME_ADI-2_Pro-00.pro-output-0
EOF
""")
            os.chmod(pw_top, 0o755)

            env = os.environ.copy()
            env.update({
                "HOME": home_dir,
                "XDG_CONFIG_HOME": os.path.join(home_dir, ".config"),
                "XDG_DATA_HOME": os.path.join(home_dir, ".local", "share"),
                "XDG_STATE_HOME": os.path.join(home_dir, ".local", "state"),
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
            })
            script = os.path.join(REPO, "audit", "pw-err-watch")

            # --help must exit 0 without calling pw-top
            r = sp.run([script, "--help"], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("usage: pw-err-watch", r.stdout)
            with open(called_file) as fh:
                self.assertEqual(fh.read().strip(), "")

            # unknown flag must exit 2 without calling pw-top
            r = sp.run([script, "--no-such-flag"], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(r.stdout, "")
            self.assertTrue(r.stderr.strip())
            with open(called_file) as fh:
                self.assertEqual(fh.read().strip(), "")

            # --count 2 --interval 0.01 --json runs pw-top -b -n 2 twice and returns valid JSON
            r = sp.run([script, "--count", "2", "--interval", "0.01", "--json"],
                       env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["polls"], 2)
            self.assertEqual(data["rme_module"], "off")
            self.assertEqual(data["total_errors"], 2)
            self.assertEqual(data["nodes"], {"alsa_output.usb-Generic-00.pro-output-0#40": 4})
            self.assertNotIn("RME_ADI", r.stdout)
            with open(called_file) as fh:
                calls = fh.read().strip().splitlines()
            self.assertEqual(calls, ["pw-top -b -n 2", "pw-top -b -n 2"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
