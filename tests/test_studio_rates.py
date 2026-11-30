#!/usr/bin/env python3
"""Offline unit tests for audit/omarchy-studio-rates.

Runs exclusively in a scratch HOME / XDG_CONFIG_HOME / XDG_STATE_HOME with
guard stubs for systemctl, pkill, audio playback, and device tools.
NEVER touches live ~/.config/pipewire/ and NEVER restarts PipeWire.
"""
import hashlib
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
SCRIPT = os.path.join(REPO, "audit", "omarchy-studio-rates")


def load_module():
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader = SourceFileLoader("omarchy_studio_rates", SCRIPT)
        spec = importlib.util.spec_from_loader("omarchy_studio_rates", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = keep


def strict_json_loads(text):
    def _reject_constant(val):
        raise ValueError(f"Non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject_constant)


class StudioRatesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-studio-rates-test-")
        self.home = os.path.join(self.tmp, "scratch_home_user")
        self.xdg_config = os.path.join(self.home, ".config")
        self.xdg_state = os.path.join(self.home, ".local", "state")
        self.guard = os.path.join(self.tmp, "guard")
        self.stubbin = os.path.join(self.tmp, "stubbin")
        os.makedirs(self.home)
        os.makedirs(self.guard)
        os.makedirs(self.stubbin)

        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()

        self.pw_meta_log = os.path.join(self.tmp, "pw-metadata.log")
        open(self.pw_meta_log, "w").close()

        # Guard stubs: PipeWire restarts, audio playback, device access, and sudo
        # must NEVER be executed by omarchy-studio-rates.
        for tool in (
            "systemctl",
            "pkill",
            "killall",
            "pw-play",
            "pw-cat",
            "pw-record",
            "pactl",
            "wpctl",
            "adi2",
            "sudo",
            "stress-ng",
        ):
            p = os.path.join(self.guard, tool)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 99\n')
            os.chmod(p, 0o755)

        self.base_env = {
            "HOME": self.home,
            "XDG_CONFIG_HOME": self.xdg_config,
            "XDG_STATE_HOME": self.xdg_state,
            "PATH": f"{self.guard}:{self.stubbin}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
        }

        self.dropin_path = os.path.join(
            self.xdg_config, "pipewire", "pipewire.conf.d", "10-studio-rates.conf"
        )
        self.manifest_path = os.path.join(
            self.xdg_state, "omarchy-studio", "rates-manifest.json"
        )
        self.backup_path = os.path.join(
            self.xdg_state, "omarchy-studio", "rates-backup-10-studio-rates.conf"
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def assert_guard_unused(self):
        with open(self.called, encoding="utf-8") as fh:
            called = fh.read().strip()
        self.assertEqual(called, "", f"Forbidden guard stub(s) executed:\n{called}")

    def _install_pw_metadata_stub(self, stdout_text="", exit_code=0, stderr_text=""):
        p = os.path.join(self.stubbin, "pw-metadata")
        out_file = os.path.join(self.tmp, "pw-meta.out")
        err_file = os.path.join(self.tmp, "pw-meta.err")
        with open(out_file, "w", encoding="utf-8") as fh:
            fh.write(stdout_text)
        with open(err_file, "w", encoding="utf-8") as fh:
            fh.write(stderr_text)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(
                "#!/bin/sh\n"
                f'echo "$*" >>"{self.pw_meta_log}"\n'
                f'cat "{out_file}"\n'
                f'cat "{err_file}" >&2\n'
                f"exit {exit_code}\n"
            )
        os.chmod(p, 0o755)
        return p

    def run_tool(self, *args, env_extra=None):
        env = dict(self.base_env)
        if env_extra:
            env.update(env_extra)
        return sp.run(
            [sys.executable, "-I", SCRIPT, *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    # ------------------------------------------------------------------ CLI & help

    def test_help_flags_exit_0_without_side_effects(self):
        for argv in (
            ("-h",),
            ("--help",),
            ("status", "--help"),
            ("render", "-h"),
            ("apply", "--help"),
            ("undo", "--help"),
        ):
            with self.subTest(argv=argv):
                r = self.run_tool(*argv)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("usage: omarchy-studio-rates", r.stdout)
                self.assertEqual(r.stderr, "")
        self.assert_guard_unused()
        self.assertFalse(os.path.exists(self.xdg_config))
        self.assertFalse(os.path.exists(self.xdg_state))

    def test_unknown_flags_and_bad_usage_exit_2(self):
        cases = (
            (),
            ("--json",),
            ("--no-such-flag",),
            ("no-such-cmd",),
            ("status", "--dry-run"),
            ("render", "--dry-run"),
            ("apply", "--bogus"),
            ("undo", "--bogus"),
        )
        for argv in cases:
            with self.subTest(argv=argv):
                r = self.run_tool(*argv)
                self.assertEqual(r.returncode, 2, f"argv={argv} out={r.stdout} err={r.stderr}")
                self.assertEqual(r.stdout, "")
                self.assertTrue(r.stderr.strip())
        self.assert_guard_unused()
        self.assertFalse(os.path.exists(self.xdg_config))
        self.assertFalse(os.path.exists(self.xdg_state))

    # ------------------------------------------------------------------ render

    def test_render_text_and_json_generic_no_force_rate(self):
        r = self.run_tool("render")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("context.properties = {", r.stdout)
        self.assertIn("default.clock.rate          = 48000", r.stdout)
        self.assertIn("default.clock.allowed-rates = [ 44100 48000 88200 96000 176400 192000 ]", r.stdout)
        self.assertIn("default.clock.min-quantum   = 32", r.stdout)
        self.assertIn("default.clock.max-quantum   = 2048", r.stdout)
        # Ensure no active force-rate property is set in non-comment lines.
        active_lines = [ln for ln in r.stdout.splitlines() if not ln.lstrip().startswith("#")]
        for ln in active_lines:
            self.assertNotIn("force-rate", ln)
            self.assertNotIn("RME", ln)
            self.assertNotIn("ADI-2", ln)
        self.assertNotIn(self.home, r.stdout)

        rj = self.run_tool("render", "--json")
        self.assertEqual(rj.returncode, 0, rj.stderr)
        data = strict_json_loads(rj.stdout)
        self.assertEqual(data["command"], "render")
        self.assertEqual(data["filename"], "10-studio-rates.conf")
        self.assertEqual(data["allowed_rates"], [44100, 48000, 88200, 96000, 176400, 192000])
        self.assertIsNone(data["force_rate"])
        self.assertEqual(data["content"], r.stdout)
        self.assertTrue(data["target_path"].startswith("~/"))
        self.assertNotIn(self.home, rj.stdout)

        # If spa-json-dump is installed, verify PipeWire's own parser accepts the rendered drop-in.
        spa = shutil.which("spa-json-dump")
        if spa:
            conf_file = os.path.join(self.tmp, "rendered.conf")
            with open(conf_file, "w", encoding="utf-8") as fh:
                fh.write(r.stdout)
            chk = sp.run([spa, conf_file], capture_output=True, text=True, timeout=10)
            self.assertEqual(chk.returncode, 0, chk.stderr)
            parsed = strict_json_loads(chk.stdout)
            props = parsed["context.properties"]
            self.assertEqual(props["default.clock.rate"], 48000)
            self.assertEqual(
                props["default.clock.allowed-rates"],
                [44100, 48000, 88200, 96000, 176400, 192000],
            )
            self.assertNotIn("default.clock.force-rate", props)

        self.assert_guard_unused()
        self.assertFalse(os.path.exists(self.dropin_path))

    # ------------------------------------------------------------------ status

    def test_status_passive_read_not_forced(self):
        self._install_pw_metadata_stub(
            stdout_text=(
                'Found "settings" metadata 35\n'
                "update: id:0 key:'clock.rate' value:'48000' type:''\n"
                "update: id:0 key:'clock.allowed-rates' value:'[ 44100, 48000 ]' type:''\n"
                "update: id:0 key:'clock.quantum' value:'1024' type:''\n"
                "update: id:0 key:'clock.min-quantum' value:'32' type:''\n"
                "update: id:0 key:'clock.max-quantum' value:'2048' type:''\n"
                "update: id:0 key:'clock.force-quantum' value:'0' type:''\n"
                "update: id:0 key:'clock.force-rate' value:'0' type:''\n"
            )
        )
        r = self.run_tool("status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = strict_json_loads(r.stdout)
        self.assertTrue(data["pipewire_available"])
        self.assertIsNone(data["pipewire_error"])
        self.assertFalse(data["forced_resampling"])
        self.assertEqual(data["clock"]["rate"], 48000)
        self.assertEqual(data["clock"]["force_rate"], 0)
        self.assertEqual(data["clock"]["allowed_rates"], [44100, 48000])
        self.assertEqual(data["missing_studio_rates"], [88200, 96000, 176400, 192000])
        self.assertTrue(any("missing studio rates" in w for w in data["warnings"]))
        self.assertFalse(data["dropin"]["exists"])
        self.assertNotIn(self.home, r.stdout)

        # Verify pw-metadata was called strictly read-only (-n settings 0).
        with open(self.pw_meta_log, encoding="utf-8") as fh:
            calls = [ln.strip() for ln in fh if ln.strip()]
        self.assertEqual(calls, ["-n settings 0"])
        self.assert_guard_unused()

    def test_status_flags_forced_resampling(self):
        self._install_pw_metadata_stub(
            stdout_text=(
                'Found "settings" metadata 35\n'
                "update: id:0 key:'clock.rate' value:'48000' type:''\n"
                "update: id:0 key:'clock.allowed-rates' value:'[ 44100, 48000, 88200, 96000, 176400, 192000 ]' type:''\n"
                "update: id:0 key:'clock.force-rate' value:'48000' type:''\n"
            )
        )
        rj = self.run_tool("--json", "status")
        self.assertEqual(rj.returncode, 0, rj.stderr)
        data = strict_json_loads(rj.stdout)
        self.assertTrue(data["pipewire_available"])
        self.assertTrue(data["forced_resampling"])
        self.assertEqual(data["clock"]["force_rate"], 48000)
        self.assertEqual(data["missing_studio_rates"], [])
        self.assertTrue(any("forcing resampling" in w for w in data["warnings"]))

        rt = self.run_tool("status")
        self.assertEqual(rt.returncode, 0, rt.stderr)
        self.assertIn("WARN: forced resampling active", rt.stdout)
        self.assertNotIn(self.home, rt.stdout)
        self.assert_guard_unused()

    def test_status_degrades_cleanly_when_pipewire_absent(self):
        # Empty PATH without pw-metadata (only guard dir).
        r = self.run_tool("status", "--json", env_extra={"PATH": self.guard})
        self.assertEqual(r.returncode, 0, r.stderr)
        data = strict_json_loads(r.stdout)
        self.assertFalse(data["pipewire_available"])
        self.assertIn("not found", data["pipewire_error"])
        self.assertIsNone(data["forced_resampling"])
        self.assertIsNone(data["missing_studio_rates"])
        for val in data["clock"].values():
            self.assertIsNone(val)
        self.assertTrue(data["warnings"])
        self.assertNotIn(self.home, r.stdout)

        # Also test pw-metadata returning non-zero (daemon absent).
        self._install_pw_metadata_stub(exit_code=1, stderr_text="can't connect: Host is down\n")
        r2 = self.run_tool("status", "--json")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = strict_json_loads(r2.stdout)
        self.assertFalse(d2["pipewire_available"])
        self.assertIsNone(d2["forced_resampling"])
        for val in d2["clock"].values():
            self.assertIsNone(val)
        self.assert_guard_unused()

    # ------------------------------------------------------------------ apply / undo (fresh)

    def test_apply_and_undo_fresh_cycle_with_dry_run(self):
        # 1. apply --dry-run writes nothing
        rd = self.run_tool("apply", "--dry-run", "--json")
        self.assertEqual(rd.returncode, 0, rd.stderr)
        d = strict_json_loads(rd.stdout)
        self.assertTrue(d["ok"])
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["action"], "create")
        self.assertFalse(d["changed"])
        self.assertFalse(d["restarted_pipewire"])
        self.assertFalse(os.path.exists(self.dropin_path))
        self.assertFalse(os.path.exists(self.manifest_path))
        self.assertNotIn(self.home, rd.stdout)

        # 2. apply creates drop-in + manifest
        ra = self.run_tool("apply", "--json")
        self.assertEqual(ra.returncode, 0, ra.stderr)
        da = strict_json_loads(ra.stdout)
        self.assertTrue(da["ok"])
        self.assertFalse(da["dry_run"])
        self.assertEqual(da["action"], "create")
        self.assertTrue(da["changed"])
        self.assertFalse(da["backed_up"])
        self.assertFalse(da["restarted_pipewire"])
        self.assertTrue(os.path.isfile(self.dropin_path))
        self.assertTrue(os.path.isfile(self.manifest_path))
        self.assertNotIn(self.home, ra.stdout)

        mod = load_module()
        with open(self.dropin_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), mod.render_dropin())

        with open(self.manifest_path, encoding="utf-8") as fh:
            manifest_raw = fh.read()
        self.assertNotIn(self.home, manifest_raw)
        manifest = strict_json_loads(manifest_raw)
        self.assertFalse(manifest["existed_before"])
        self.assertIsNone(manifest["backup_file"])

        # 3. second apply is idempotent
        ra2 = self.run_tool("apply", "--json")
        self.assertEqual(ra2.returncode, 0, ra2.stderr)
        da2 = strict_json_loads(ra2.stdout)
        self.assertEqual(da2["action"], "unchanged")
        self.assertFalse(da2["changed"])

        # 4. status reports drop-in installed & matching template
        rs = self.run_tool("status", "--json", env_extra={"PATH": self.guard})
        self.assertEqual(rs.returncode, 0, rs.stderr)
        ds = strict_json_loads(rs.stdout)
        self.assertTrue(ds["dropin"]["exists"])
        self.assertTrue(ds["dropin"]["matches_template"])
        self.assertTrue(ds["manifest"]["exists"])

        # 5. undo --dry-run changes nothing
        rud = self.run_tool("undo", "--dry-run", "--json")
        self.assertEqual(rud.returncode, 0, rud.stderr)
        dud = strict_json_loads(rud.stdout)
        self.assertTrue(dud["ok"])
        self.assertTrue(dud["dry_run"])
        self.assertEqual(dud["action"], "remove")
        self.assertFalse(dud["changed"])
        self.assertTrue(os.path.isfile(self.dropin_path))
        self.assertTrue(os.path.isfile(self.manifest_path))

        # 6. undo removes drop-in and manifest
        ru = self.run_tool("undo", "--json")
        self.assertEqual(ru.returncode, 0, ru.stderr)
        du = strict_json_loads(ru.stdout)
        self.assertTrue(du["ok"])
        self.assertEqual(du["action"], "remove")
        self.assertTrue(du["changed"])
        self.assertFalse(du["restarted_pipewire"])
        self.assertFalse(os.path.exists(self.dropin_path))
        self.assertFalse(os.path.exists(self.manifest_path))

        # 7. second undo is a clean noop
        ru2 = self.run_tool("undo", "--json")
        self.assertEqual(ru2.returncode, 0, ru2.stderr)
        du2 = strict_json_loads(ru2.stdout)
        self.assertEqual(du2["action"], "noop")
        self.assertFalse(du2["changed"])

        self.assert_guard_unused()

    # ------------------------------------------------------------------ apply / undo (backup & restore)

    def test_apply_and_undo_preserves_and_restores_existing_dropin(self):
        original = b"# user custom rates\ncontext.properties = {\n    default.clock.rate = 96000\n}\n"
        os.makedirs(os.path.dirname(self.dropin_path), exist_ok=True)
        with open(self.dropin_path, "wb") as fh:
            fh.write(original)

        # dry-run reports overwrite + backup without touching disk
        rd = self.run_tool("apply", "--dry-run", "--json")
        self.assertEqual(rd.returncode, 0, rd.stderr)
        d = strict_json_loads(rd.stdout)
        self.assertEqual(d["action"], "overwrite")
        self.assertTrue(d["would_backup"])
        with open(self.dropin_path, "rb") as fh:
            self.assertEqual(fh.read(), original)
        self.assertFalse(os.path.exists(self.manifest_path))

        # apply backs up original and writes template
        ra = self.run_tool("apply", "--json")
        self.assertEqual(ra.returncode, 0, ra.stderr)
        da = strict_json_loads(ra.stdout)
        self.assertEqual(da["action"], "overwrite")
        self.assertTrue(da["backed_up"])
        self.assertTrue(os.path.isfile(self.backup_path))
        with open(self.backup_path, "rb") as fh:
            self.assertEqual(fh.read(), original)

        # second apply must NOT overwrite the original backup
        ra2 = self.run_tool("apply", "--json")
        self.assertEqual(ra2.returncode, 0, ra2.stderr)
        with open(self.backup_path, "rb") as fh:
            self.assertEqual(fh.read(), original)

        # undo --dry-run reports restore without touching disk
        rud = self.run_tool("undo", "--dry-run", "--json")
        self.assertEqual(rud.returncode, 0, rud.stderr)
        dud = strict_json_loads(rud.stdout)
        self.assertEqual(dud["action"], "restore")
        self.assertFalse(dud["changed"])
        self.assertTrue(os.path.isfile(self.backup_path))

        # undo restores original bytes and cleans up backup + manifest
        ru = self.run_tool("undo", "--json")
        self.assertEqual(ru.returncode, 0, ru.stderr)
        du = strict_json_loads(ru.stdout)
        self.assertTrue(du["ok"])
        self.assertEqual(du["action"], "restore")
        self.assertTrue(du["changed"])
        self.assertFalse(du["restarted_pipewire"])
        with open(self.dropin_path, "rb") as fh:
            self.assertEqual(fh.read(), original)
        self.assertFalse(os.path.exists(self.backup_path))
        self.assertFalse(os.path.exists(self.manifest_path))

        self.assert_guard_unused()

    # ------------------------------------------------------------------ failure safety

    def test_undo_keeps_manifest_on_backup_checksum_mismatch_or_missing_backup(self):
        original = b"# original\n"
        os.makedirs(os.path.dirname(self.dropin_path), exist_ok=True)
        with open(self.dropin_path, "wb") as fh:
            fh.write(original)

        ra = self.run_tool("apply", "--json")
        self.assertEqual(ra.returncode, 0, ra.stderr)

        # Corrupt backup file
        with open(self.backup_path, "wb") as fh:
            fh.write(b"# tampered\n")

        ru_bad = self.run_tool("undo", "--json")
        self.assertEqual(ru_bad.returncode, 1)
        dbad = strict_json_loads(ru_bad.stdout)
        self.assertFalse(dbad["ok"])
        self.assertIn("checksum mismatch", dbad["error"])
        # Manifest and drop-in must remain intact for inspection/retry.
        self.assertTrue(os.path.isfile(self.manifest_path))
        self.assertTrue(os.path.isfile(self.dropin_path))

        # Missing backup file
        os.unlink(self.backup_path)
        ru_miss = self.run_tool("undo", "--json")
        self.assertEqual(ru_miss.returncode, 1)
        dmiss = strict_json_loads(ru_miss.stdout)
        self.assertFalse(dmiss["ok"])
        self.assertIn("backup file missing", dmiss["error"])
        self.assertTrue(os.path.isfile(self.manifest_path))

        self.assert_guard_unused()

    def test_undo_keeps_corrupt_manifest(self):
        os.makedirs(os.path.dirname(self.manifest_path), exist_ok=True)
        with open(self.manifest_path, "w", encoding="utf-8") as fh:
            fh.write("{not valid json")
        r = self.run_tool("undo")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.strip())
        self.assertTrue(os.path.isfile(self.manifest_path))
        self.assert_guard_unused()


if __name__ == "__main__":
    unittest.main()
