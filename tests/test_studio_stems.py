#!/usr/bin/env python3
"""Offline unit tests for audit/omarchy-studio-stems.

Every WAV is synthesized in a temporary directory at test time (no binary fixtures in
the repo). The tool runs with a scratch HOME and logging guard stubs for every audio
playback / device tool first on PATH; the tests fail if any of them was called.
Never plays audio, never touches a device or PipeWire.
"""
import hashlib
import importlib.util
from importlib.machinery import SourceFileLoader
import json
import math
import os
import shutil
import struct
import subprocess as sp
import sys
import tempfile
import unittest
import wave

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPT = os.path.join(REPO, "audit", "omarchy-studio-stems")
GUARDED = ("pw-play", "pw-cat", "pw-record", "aplay", "paplay", "pw-metadata",
           "pactl", "wpctl", "systemctl", "sudo", "adi2", "ffmpeg", "sox")


def load_module():
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader = SourceFileLoader("omarchy_studio_stems", SCRIPT)
        spec = importlib.util.spec_from_loader("omarchy_studio_stems", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = keep


def strict_json_loads(text):
    def _reject_constant(val):
        raise ValueError(f"Non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject_constant)


def pack_samples(values, width):
    out = bytearray()
    for v in values:
        if width == 1:
            out.append((v + 128) & 0xFF)
        else:
            out += int(v).to_bytes(width, "little", signed=True)
    return bytes(out)


def write_pcm(path, frames, width=2, rate=48000, channels=1):
    """frames: list of per-frame tuples (or ints for mono) of signed sample values."""
    flat = []
    for fr in frames:
        flat.extend(fr if isinstance(fr, (tuple, list)) else (fr,))
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pack_samples(flat, width))


def write_raw_wav(path, fmt_body, data, declared_data_len=None):
    """Hand-build a RIFF/WAVE file with an arbitrary fmt chunk."""
    dlen = len(data) if declared_data_len is None else declared_data_len
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt_body)) + fmt_body
            + b"data" + struct.pack("<I", dlen) + data)
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


def fmt_basic(tag, channels, rate, bits):
    align = channels * ((bits + 7) // 8)
    return struct.pack("<HHIIHH", tag, channels, rate, rate * align, align, bits)


def fmt_extensible(sub_tag, channels, rate, bits):
    base = fmt_basic(0xFFFE, channels, rate, bits)
    guid_tail = b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
    return base + struct.pack("<HHI", 22, bits, 0) + struct.pack("<H", sub_tag) + guid_tail


def tone(n, amp, width, rate=48000, freq=441.0):
    full = (1 << (8 * width - 1)) - 1
    return [int(round(amp * full * math.sin(2 * math.pi * freq * i / rate))) for i in range(n)]


def snapshot(directory):
    out = {}
    for name in sorted(os.listdir(directory)):
        p = os.path.join(directory, name)
        st = os.stat(p)
        with open(p, "rb") as f:
            out[name] = (st.st_size, st.st_mtime_ns, st.st_mode, hashlib.sha256(f.read()).hexdigest())
    return out


class StudioStemsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-studio-stems-test-")
        self.home = os.path.join(self.tmp, "scratch_home_user")
        self.stems = os.path.join(self.home, "Delivery", "stems")
        self.guard = os.path.join(self.tmp, "guard")
        self.stubbin = os.path.join(self.tmp, "stubbin")
        for d in (self.stems, self.guard, self.stubbin):
            os.makedirs(d)
        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()
        for name in GUARDED:
            stub = os.path.join(self.stubbin, name)
            with open(stub, "w") as f:
                f.write(f"#!/bin/sh\necho {name} \"$@\" >> '{self.called}'\nexit 1\n")
            os.chmod(stub, 0o755)

    def tearDown(self):
        with open(self.called) as f:
            calls = f.read()
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(calls, "", f"guarded audio/device tool was called: {calls}")

    # helpers
    def path(self, name):
        return os.path.join(self.stems, name)

    def run_tool(self, *args, expect=None):
        env = {
            "HOME": self.home,
            "PATH": self.stubbin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "LC_ALL": "C",
        }
        r = sp.run([sys.executable, "-I", SCRIPT, *args], capture_output=True, text=True,
                   env=env, timeout=120)
        if expect is not None:
            self.assertEqual(r.returncode, expect, f"rc={r.returncode}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r

    def manifest(self, *args, expect=None):
        r = self.run_tool("--json", *args, expect=expect)
        return strict_json_loads(r.stdout), r

    def stem(self, m, name):
        for s in m["stems"]:
            if s["file"] == name:
                return s
        self.fail(f"{name} not in manifest: {[s['file'] for s in m['stems']]}")

    def issue_codes(self, m):
        return [i["code"] for i in m["issues"]]

    def clean_set(self, n=4800, width=3, rate=48000):
        write_pcm(self.path("drums.wav"), tone(n, 0.5, width, rate), width, rate)
        write_pcm(self.path("bass.wav"), tone(n, 0.25, width, rate), width, rate)
        stereo = [(v, -v) for v in tone(n, 0.5, width, rate)]
        write_pcm(self.path("pad.wav"), stereo, width, rate, channels=2)

    # CLI contract
    def test_help_exits_zero_and_reads_nothing(self):
        for flag in ("--help", "-h"):
            r = self.run_tool(flag, expect=0)
            self.assertIn("usage: omarchy-studio-stems", r.stdout)
            self.assertIn("--json", r.stdout)
            self.assertEqual(r.stderr, "")
        r = self.run_tool(self.stems, "--help", expect=0)
        self.assertIn("usage:", r.stdout)

    def test_unknown_flags_and_bad_values_exit_two(self):
        for args in (("--no-such-flag", self.stems), ("-x", self.stems), (),
                     ("--rate", "abc", self.stems), ("--rate", "0", self.stems),
                     ("--bits", "20", self.stems), ("--channels", "-1", self.stems),
                     ("--tolerance-ms", "nan", self.stems), ("--tolerance-ms", "-1", self.stems),
                     ("--tolerance-ms", "inf", self.stems), (self.stems, "--rate")):
            r = self.run_tool(*args, expect=2)
            self.assertEqual(r.stdout, "", args)
            self.assertIn("usage:", r.stderr)

    def test_unknown_flag_with_json_is_strict_json_exit_two(self):
        r = self.run_tool("--json", "--bogus", self.stems, expect=2)
        d = strict_json_loads(r.stdout)
        self.assertTrue(d["usage_error"])
        self.assertIn("--bogus", d["error"])

    def test_value_option_forms(self):
        self.clean_set()
        m, _ = self.manifest("--rate=48000", "--bits", "24", "--channels=1",
                             "--tolerance-ms=2.5", self.stems, expect=1)
        self.assertEqual(m["spec"], {"sample_rate": 48000, "bits": 24, "channels": 1})
        self.assertEqual(m["thresholds"]["length_tolerance_ms"], 2.5)
        # pad.wav is stereo: violates --channels 1 only.
        self.assertEqual(self.issue_codes(m), ["channel-count-mismatch", "spec-channels"])

    # clean delivery and measurements
    def test_clean_delivery_exit_zero(self):
        self.clean_set()
        m, _ = self.manifest(self.stems, expect=0)
        self.assertEqual(m["schema"], "omarchy-studio.stems.v1")
        self.assertTrue(m["read_only"])
        s = m["summary"]
        self.assertTrue(s["deliverable"])
        self.assertEqual((s["stems"], s["readable"], s["errors"]), (3, 3, 0))
        self.assertEqual(s["warnings"], 1)  # mixed mono / stereo
        self.assertEqual(s["sample_rate"], 48000)
        self.assertEqual(s["frames"], 4800)
        self.assertEqual(s["duration_s"], 0.1)
        self.assertEqual(s["bit_depths"], [24])
        self.assertEqual([st["file"] for st in m["stems"]], ["bass.wav", "drums.wav", "pad.wav"])
        drums = self.stem(m, "drums.wav")
        self.assertEqual(drums["status"], "ok")
        self.assertEqual(drums["format"], "PCM")
        self.assertAlmostEqual(drums["peak_dbfs"], -6.02, delta=0.02)
        self.assertAlmostEqual(drums["rms_dbfs"], -9.03, delta=0.03)  # sine: peak - 3.01 dB
        self.assertFalse(drums["clipping"])
        self.assertFalse(drums["silent"])
        bass = self.stem(m, "bass.wav")
        self.assertAlmostEqual(bass["peak_dbfs"], -12.04, delta=0.02)
        pad = self.stem(m, "pad.wav")
        self.assertEqual(pad["channels"], 2)
        self.assertEqual(len(pad["channel_peak_dbfs"]), 2)

        human = self.run_tool(self.stems, expect=0).stdout
        self.assertIn("DELIVERABLE: 0 error(s)", human)
        self.assertIn("drums.wav", human)
        self.assertIn("No file was modified, no audio was played.", human)

    def test_exact_levels_for_every_bit_depth(self):
        # Square wave at half scale: peak and RMS both exactly -6.02 dBFS.
        for width in (1, 2, 3, 4):
            half = 1 << (8 * width - 2)
            name = f"sq{width * 8}.wav"
            write_pcm(self.path(name), [half, -half] * 500, width)
            m, _ = self.manifest(self.path(name), expect=0)
            st = self.stem(m, name)
            self.assertEqual(st["bits"], width * 8)
            self.assertEqual(st["peak_dbfs"], -6.02, name)
            self.assertEqual(st["rms_dbfs"], -6.02, name)
            self.assertEqual(st["frames"], 1000)

    def test_decode_matches_reference_for_24_bit(self):
        mod = load_module()
        vals = [0, 1, -1, 8388607, -8388608, 12345, -54321]
        arr, full = mod.decode(pack_samples(vals, 3), 3)
        self.assertEqual(full, 1 << 31)
        self.assertEqual([v >> 8 for v in arr], vals)
        arr, full = mod.decode(pack_samples([-128, 0, 127], 1), 1)
        self.assertEqual((list(arr), full), ([-128, 0, 127], 128))

    def test_long_stem_spans_several_read_chunks(self):
        mod = load_module()
        n = mod.CHUNK_FRAMES * 2 + 123
        vals = [0] * n
        vals[n - 5] = 16384  # the only non-zero sample sits in the last chunk
        write_pcm(self.path("long.wav"), vals, 2)
        m, _ = self.manifest(self.stems, expect=0)
        st = self.stem(m, "long.wav")
        self.assertEqual(st["frames"], n)
        self.assertEqual(st["peak_dbfs"], -6.02)
        self.assertFalse(st["silent"])

    # clipping
    def test_clipping_threshold(self):
        write_pcm(self.path("hot.wav"), [0, 32394, -100], 2)     # -0.0995 dBFS
        write_pcm(self.path("safe.wav"), [0, 32300, -100], 2)    # -0.125 dBFS
        write_pcm(self.path("neg.wav"), [0, -32768, 100], 2)     # 0.00 dBFS
        m, _ = self.manifest(self.stems, expect=1)
        self.assertTrue(self.stem(m, "hot.wav")["clipping"])
        self.assertEqual(self.stem(m, "hot.wav")["status"], "error")
        self.assertFalse(self.stem(m, "safe.wav")["clipping"])
        self.assertEqual(self.stem(m, "safe.wav")["status"], "ok")
        neg = self.stem(m, "neg.wav")
        self.assertTrue(neg["clipping"])
        self.assertEqual(neg["peak_dbfs"], 0.0)
        self.assertEqual(m["summary"]["clipping"], ["hot.wav", "neg.wav"])
        self.assertFalse(m["summary"]["deliverable"])
        self.assertIn("clipping", [i["code"] for i in self.stem(m, "hot.wav")["issues"]])

    # silence
    def test_silent_stem_and_silent_channel_are_warnings(self):
        self.clean_set()
        write_pcm(self.path("mute.wav"), [0] * 4800, 3)
        write_pcm(self.path("half.wav"), [(v, 0) for v in tone(4800, 0.5, 3)], 3, channels=2)
        m, r = self.manifest(self.stems, expect=0)
        mute = self.stem(m, "mute.wav")
        self.assertTrue(mute["silent"])
        self.assertIsNone(mute["peak_dbfs"])
        self.assertIsNone(mute["rms_dbfs"])
        self.assertEqual(mute["status"], "warning")
        half = self.stem(m, "half.wav")
        self.assertFalse(half["silent"])
        self.assertEqual(half["channel_peak_dbfs"][1], None)
        self.assertEqual([i["code"] for i in half["issues"]], ["silent-channel"])
        self.assertEqual(m["summary"]["silent"], ["mute.wav"])
        self.assertNotIn("NaN", r.stdout)
        self.assertNotIn("Infinity", r.stdout)
        human = self.run_tool(self.stems, expect=0).stdout
        self.assertIn("-inf", human)
        self.assertIn("completely silent", human)

    # cross-stem consistency
    def test_sample_rate_mismatch_is_error(self):
        write_pcm(self.path("a.wav"), tone(4800, 0.5, 2), 2, 48000)
        write_pcm(self.path("b.wav"), tone(4410, 0.5, 2, 44100), 2, 44100)
        m, _ = self.manifest(self.stems, expect=1)
        self.assertIn("sample-rate-mismatch", self.issue_codes(m))
        self.assertIsNone(m["summary"]["sample_rate"])
        self.assertEqual(m["summary"]["sample_rates"], [44100, 48000])
        # Same duration (0.1 s each): no length error on top of the rate error.
        self.assertNotIn("length-mismatch", self.issue_codes(m))

    def test_length_mismatch_and_tolerance(self):
        write_pcm(self.path("a.wav"), tone(4800, 0.5, 2), 2)
        write_pcm(self.path("b.wav"), tone(4800, 0.5, 2), 2)
        write_pcm(self.path("c.wav"), tone(4752, 0.5, 2), 2)   # 48 frames = 1 ms short
        m, _ = self.manifest(self.stems, expect=1)
        lm = [i for i in m["issues"] if i["code"] == "length-mismatch"]
        self.assertEqual(len(lm), 1)
        self.assertEqual(lm[0]["files"], ["c.wav"])
        self.assertIn("48 short", lm[0]["message"])
        self.manifest("--tolerance-ms", "1", self.stems, expect=0)
        m, _ = self.manifest("--tolerance-ms", "0.5", self.stems, expect=1)
        self.assertIn("length-mismatch", self.issue_codes(m))

    def test_one_sample_off_is_caught(self):
        write_pcm(self.path("a.wav"), tone(4800, 0.5, 3), 3)
        write_pcm(self.path("b.wav"), tone(4801, 0.5, 3), 3)
        m, _ = self.manifest(self.stems, expect=1)
        self.assertEqual(self.issue_codes(m), ["length-mismatch"])

    def test_bit_depth_and_channel_mix_are_warnings(self):
        write_pcm(self.path("a.wav"), tone(4800, 0.5, 2), 2)
        write_pcm(self.path("b.wav"), [(v, v) for v in tone(4800, 0.5, 3)], 3, channels=2)
        m, _ = self.manifest(self.stems, expect=0)
        self.assertEqual(sorted(self.issue_codes(m)), ["bit-depth-mismatch", "channel-count-mismatch"])
        self.assertTrue(all(i["severity"] == "warning" for i in m["issues"]))

    def test_delivery_spec_errors(self):
        self.clean_set(width=2)
        m, _ = self.manifest("--rate", "96000", "--bits", "24", self.stems, expect=1)
        codes = self.issue_codes(m)
        self.assertIn("spec-sample-rate", codes)
        self.assertIn("spec-bits", codes)
        self.manifest("--rate", "48000", "--bits", "16", self.stems, expect=0)

    # broken files
    def test_empty_corrupt_truncated_and_non_pcm_files(self):
        write_pcm(self.path("good.wav"), tone(480, 0.5, 2), 2)
        open(self.path("empty.wav"), "wb").close()
        with open(self.path("junk.wav"), "wb") as f:
            f.write(b"this is not audio at all, just text pretending to be a wav")
        with open(self.path("header.wav"), "wb") as f:
            f.write(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        write_raw_wav(self.path("float.wav"), fmt_basic(3, 1, 48000, 32), struct.pack("<4f", .1, .2, .3, .4))
        write_raw_wav(self.path("alaw.wav"), fmt_basic(6, 1, 8000, 8), b"\xd5" * 16)
        write_raw_wav(self.path("extfloat.wav"), fmt_extensible(3, 2, 48000, 32), struct.pack("<4f", .1, .2, .3, .4))
        write_raw_wav(self.path("short.wav"), fmt_basic(1, 1, 48000, 16),
                      pack_samples([100] * 10, 2), declared_data_len=2 * 480)
        write_raw_wav(self.path("nodata.wav"), fmt_basic(1, 1, 48000, 16), b"")
        write_raw_wav(self.path("wide.wav"), fmt_basic(1, 1, 48000, 40), b"\x00" * 50)
        m, r = self.manifest(self.stems, expect=1)
        self.assertEqual(m["summary"]["stems"], 10)

        def codes(name):
            return [i["code"] for i in self.stem(m, name)["issues"]]

        self.assertEqual(self.stem(m, "good.wav")["status"], "ok")
        self.assertEqual(codes("empty.wav"), ["empty-file"])
        self.assertEqual(codes("junk.wav"), ["corrupt"])
        self.assertEqual(codes("header.wav"), ["corrupt"])
        self.assertEqual(codes("float.wav"), ["non-pcm"])
        self.assertIn("IEEE float", self.stem(m, "float.wav")["issues"][0]["message"])
        self.assertIsNone(self.stem(m, "float.wav")["peak_dbfs"])
        self.assertEqual(codes("alaw.wav"), ["non-pcm"])
        self.assertIn("A-law", self.stem(m, "alaw.wav")["issues"][0]["message"])
        self.assertEqual(codes("extfloat.wav"), ["non-pcm"])
        self.assertIn("EXTENSIBLE with IEEE float", self.stem(m, "extfloat.wav")["issues"][0]["message"])
        self.assertEqual(codes("short.wav"), ["truncated"])
        self.assertEqual(self.stem(m, "short.wav")["frames"], 10)
        self.assertIn("no-audio", codes("nodata.wav"))
        self.assertTrue(set(codes("wide.wav")) & {"unsupported-bit-depth", "corrupt"}, codes("wide.wav"))
        for st in m["stems"]:
            self.assertIn(st["status"], ("ok", "warning", "error"))
            if st["file"] != "good.wav":
                self.assertEqual(st["status"], "error", st["file"])
        self.assertEqual(r.stderr, "")
        human = self.run_tool(self.stems, expect=1)
        self.assertIn("NOT DELIVERABLE", human.stdout)
        self.assertNotIn("Traceback", human.stdout + human.stderr)

    def test_extensible_pcm_is_accepted(self):
        data = pack_samples([16384, -16384] * 100, 3)
        write_raw_wav(self.path("ext.wav"), fmt_extensible(1, 1, 48000, 24), data)
        m, _ = self.manifest(self.stems, expect=0)
        st = self.stem(m, "ext.wav")
        self.assertEqual((st["status"], st["bits"], st["frames"]), ("ok", 24, 200))

    def test_empty_directory_and_missing_path(self):
        m, _ = self.manifest(self.stems, expect=1)
        self.assertEqual(self.issue_codes(m), ["no-stems"])
        self.assertFalse(m["summary"]["deliverable"])
        m, _ = self.manifest(os.path.join(self.tmp, "nope"), expect=1)
        self.assertIn("missing-path", self.issue_codes(m))
        r = self.run_tool(os.path.join(self.tmp, "nope"), expect=1)
        self.assertIn("no such file or directory", r.stdout)

    def test_non_wav_files_ignored_and_files_accepted_directly(self):
        self.clean_set()
        with open(self.path("notes.txt"), "w") as f:
            f.write("mix notes\n")
        with open(self.path(".hidden.wav"), "wb") as f:
            f.write(b"x")
        os.makedirs(self.path("sub.wav"))
        m, _ = self.manifest(self.stems, expect=0)
        self.assertEqual(m["summary"]["stems"], 3)
        self.assertEqual(len(m["ignored"]), 2)
        m, _ = self.manifest(self.path("drums.wav"), self.path("bass.wav"), self.path("drums.wav"), expect=0)
        self.assertEqual(sorted(s["file"] for s in m["stems"]), ["bass.wav", "drums.wav"])

    # read-only and privacy
    def test_never_modifies_source_files(self):
        self.clean_set()
        write_pcm(self.path("hot.wav"), [32767] * 4800, 2)
        open(self.path("empty.wav"), "wb").close()
        write_raw_wav(self.path("float.wav"), fmt_basic(3, 1, 48000, 32), struct.pack("<4f", .1, .2, .3, .4))
        for p in os.listdir(self.stems):
            os.chmod(self.path(p), 0o444)
        os.chmod(self.stems, 0o555)
        try:
            before = snapshot(self.stems)
            home_before = sorted(os.walk(self.home))
            m, _ = self.manifest(self.stems, expect=1)
            self.run_tool(self.stems, expect=1)
            self.run_tool("--rate", "44100", self.stems, expect=1)
            self.assertEqual(snapshot(self.stems), before)
            self.assertEqual(sorted(os.walk(self.home)), home_before)
            for st in m["stems"]:
                self.assertEqual(st["sha256"], before[st["file"]][3])
                self.assertEqual(st["size_bytes"], before[st["file"]][0])
        finally:
            os.chmod(self.stems, 0o755)

    def test_home_paths_are_tilde_scrubbed(self):
        self.clean_set()
        m, r = self.manifest(self.stems, expect=0)
        self.assertNotIn(self.home, r.stdout)
        self.assertEqual(m["inputs"], ["~/Delivery/stems"])
        self.assertEqual(self.stem(m, "drums.wav")["path"], "~/Delivery/stems/drums.wav")
        human = self.run_tool(self.stems, expect=0)
        self.assertNotIn(self.home, human.stdout)

    def test_tool_is_stdlib_only_and_spawns_nothing(self):
        with open(SCRIPT) as f:
            src = f.read()
        for bad in ("import subprocess", "os.system", "os.popen", "os.remove", "os.unlink",
                    "os.rename", "shutil", '"wb"', "'wb'", '"w"', "'w'", '"a"', '"r+b"'):
            self.assertNotIn(bad, src, bad)
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_no_binary_audio_fixtures_committed(self):
        if not shutil.which("git") or not os.path.isdir(os.path.join(REPO, ".git")) and \
                not os.path.isfile(os.path.join(REPO, ".git")):
            self.skipTest("not a git checkout")
        r = sp.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("git ls-files failed")
        tracked = [p for p in r.stdout.splitlines()
                   if p.lower().endswith((".wav", ".wave", ".aif", ".aiff", ".flac"))]
        self.assertEqual(tracked, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
