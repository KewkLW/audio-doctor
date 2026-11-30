#!/usr/bin/env python3
"""Offline unit tests for audit/omarchy-studio-freeze.

Runs exclusively in a scratch HOME / XDG_STATE_HOME with logging stubs for pacman
and uname, and guard stubs for sudo, snapper, systemctl and audio tools. Every
pacman call must be a read-only query ('-Q'); nothing may touch /etc/pacman.conf.
"""
import datetime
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
SCRIPT = os.path.join(REPO, "audit", "omarchy-studio-freeze")

PKGS_V1 = {
    "bash": "5.3.3-1",
    "linux": "7.3.6.arch1-1",
    "linux-headers": "7.3.6.arch1-1",
    "linux-firmware": "20261101-1",
    "linux-api-headers": "6.17-1",
    "linux-omarchy": "7.3.6-1",
    "pipewire": "1:1.6.11-2",
    "pipewire-pulse": "1:1.6.11-2",
    "lib32-pipewire": "1:1.6.11-1",
    "libpipewire": "1:1.6.11-2",
    "wireplumber": "0.5.19-1",
    "libwireplumber": "0.5.19-1",
    "wine": "11.22-1",
    "winetricks": "20250102-1",
    "yabridge": "5.1.1-10",
    "yabridgectl": "5.1.1-10",
    "nvidia-open-dkms": "620.73.04-1",
    "nvidia-utils": "620.73.04-1",
    "lib32-nvidia-utils": "620.73.04-1",
    "linux-firmware-nvidia": "20261101-1",
    "zstd": "1.5.7-2",
}
HELD_V1 = sorted([
    "linux", "linux-headers", "linux-omarchy",
    "pipewire", "pipewire-pulse", "lib32-pipewire", "libpipewire",
    "wireplumber", "libwireplumber", "wine", "yabridge", "yabridgectl",
    "nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils",
])


def load_module():
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader = SourceFileLoader("omarchy_studio_freeze", SCRIPT)
        spec = importlib.util.spec_from_loader("omarchy_studio_freeze", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = keep


def strict_json_loads(text):
    def _reject_constant(val):
        raise ValueError(f"Non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject_constant)


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class StudioFreezeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-studio-freeze-test-")
        self.home = os.path.join(self.tmp, "scratch_home_user")
        self.xdg_state = os.path.join(self.home, ".local", "state")
        self.guard = os.path.join(self.tmp, "guard")
        self.stubbin = os.path.join(self.tmp, "stubbin")
        for d in (self.home, self.guard, self.stubbin):
            os.makedirs(d)
        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()
        self.pacman_log = os.path.join(self.tmp, "pacman.log")
        self.uname_log = os.path.join(self.tmp, "uname.log")
        open(self.pacman_log, "w").close()
        open(self.uname_log, "w").close()
        for tool in ("sudo", "snapper", "systemctl", "pkill", "killall", "pw-play",
                     "pw-cat", "pw-record", "pactl", "wpctl", "aplay", "adi2",
                     "yay", "paru", "makepkg", "limine-snapper-sync"):
            p = os.path.join(self.guard, tool)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 99\n')
            os.chmod(p, 0o755)
        self.set_packages(PKGS_V1)
        self.set_kernel("7.3.6-1-omarchy")
        self.env = {
            "HOME": self.home,
            "XDG_STATE_HOME": self.xdg_state,
            "PATH": f"{self.guard}:{self.stubbin}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
        }
        self.state_path = os.path.join(self.xdg_state, "omarchy-studio", "freeze.state.json")
        self.snap_dir = os.path.join(self.xdg_state, "omarchy-studio", "version-snapshots")
        self.pacman_conf_hash = (
            sha256_file("/etc/pacman.conf") if os.path.isfile("/etc/pacman.conf") else None
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers

    def set_packages(self, pkgs, exit_code=0):
        out = os.path.join(self.tmp, "pacman.out")
        with open(out, "w", encoding="utf-8") as fh:
            for n in sorted(pkgs):
                fh.write(f"{n} {pkgs[n]}\n")
        p = os.path.join(self.stubbin, "pacman")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n"
                     f'echo "$*" >>"{self.pacman_log}"\n'
                     f'case "$1" in -Q) ;; *) echo "pacman $*" >>"{self.called}"; exit 98;; esac\n'
                     + (f'echo "error: database locked" >&2\nexit {exit_code}\n' if exit_code
                        else f'cat "{out}"\n'))
        os.chmod(p, 0o755)

    def remove_pacman(self):
        os.unlink(os.path.join(self.stubbin, "pacman"))
        # Hide any real pacman: PATH without /usr/bin, but keep a usable sh + python.
        self.env["PATH"] = f"{self.guard}:{self.stubbin}"

    def set_kernel(self, release):
        p = os.path.join(self.stubbin, "uname")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n"
                     f'echo "$*" >>"{self.uname_log}"\n'
                     f'[ "$1" = "-r" ] || {{ echo "uname $*" >>"{self.called}"; exit 97; }}\n'
                     f'echo "{release}"\n')
        os.chmod(p, 0o755)

    def run_cli(self, *args):
        return sp.run([sys.executable, "-I", SCRIPT, *args], env=self.env,
                      capture_output=True, text=True, timeout=60)

    def run_json(self, *args, rc=0):
        r = self.run_cli("--json", *args)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return strict_json_loads(r.stdout)

    def assert_safe(self):
        with open(self.called, encoding="utf-8") as fh:
            called = fh.read().strip()
        self.assertEqual(called, "", f"forbidden command(s) executed:\n{called}")
        with open(self.pacman_log, encoding="utf-8") as fh:
            for line in fh.read().splitlines():
                self.assertEqual(line.strip(), "-Q", f"non-query pacman call: {line!r}")
        with open(self.uname_log, encoding="utf-8") as fh:
            for line in fh.read().splitlines():
                self.assertEqual(line.strip(), "-r", f"uname called with {line!r}")
        if self.pacman_conf_hash is not None:
            self.assertEqual(sha256_file("/etc/pacman.conf"), self.pacman_conf_hash)

    def write_state(self, **over):
        st = {
            "schema": "omarchy-studio.freeze-state.v1",
            "created_at": "2026-11-01T00:00:00Z",
            "expires_at": "2026-11-08T00:00:00Z",
            "days": 7,
            "held": ["pipewire", "wireplumber"],
            "baseline": {"pipewire": "1:1.6.10-1", "wireplumber": "0.5.19-1"},
            "advisory": True,
        }
        st.update(over)
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        return st

    # ------------------------------------------------------------ CLI surface

    def test_help_exits_zero_everywhere(self):
        for args in (("--help",), ("-h",), ("status", "--help"), ("freeze", "-h", "--days", "3"),
                     ("--json", "--help")):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, args)
            self.assertIn("usage: omarchy-studio-freeze", r.stdout)
            for word in ("status", "freeze", "unfreeze", "snapshot-versions", "bundle-diff"):
                self.assertIn(word, r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.xdg_state, "omarchy-studio")))
        self.assert_safe()

    def test_bad_usage_exits_two_and_runs_nothing(self):
        cases = [
            (), ("--no-such-flag",), ("bogus",), ("status", "--dry-run"),
            ("status", "--days", "3"), ("unfreeze", "--days", "3"), ("freeze", "--days"),
            ("freeze", "--days", "0"), ("freeze", "--days", "-1"), ("freeze", "--days", "abc"),
            ("freeze", "--days", "1.5"), ("freeze", "--days=366"), ("freeze", "--days", "nan"),
            ("freeze", "--days", "2", "--days", "3"), ("freeze", "extra"),
            ("snapshot-versions", "--dry-run"), ("bundle-diff", "--prev"),
            ("status", "freeze"),
        ]
        for args in cases:
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, f"{args}: {r.stdout}{r.stderr}")
            self.assertIn("omarchy-studio-freeze:", r.stderr)
        with open(self.pacman_log, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "", "pacman ran on a usage error")
        self.assertFalse(os.path.exists(os.path.join(self.xdg_state, "omarchy-studio")))
        self.assert_safe()

    def test_days_equals_form_and_parse_unit(self):
        cmd, opts, js, hp = self.mod.parse_args(["freeze", "--days=14", "--dry-run", "--json"])
        self.assertEqual((cmd, opts["--days"], opts["--dry-run"], js, hp), ("freeze", 14, True, True, False))
        cmd, opts, _, _ = self.mod.parse_args(["--json", "freeze"])
        self.assertNotIn("--days", opts)

    # ------------------------------------------------------------ status

    def test_status_no_freeze_lists_stack(self):
        d = self.run_json("status")
        self.assertTrue(d["ok"])
        self.assertEqual(d["freeze"], {"present": False, "active": False, "expired": False})
        self.assertEqual(d["kernel_running"], "7.3.6-1-omarchy")
        st = d["audio_stack"]
        self.assertEqual(set(st), {"kernel", "pipewire", "wireplumber", "wine", "yabridge", "nvidia"})
        self.assertEqual(sorted(st["kernel"]), ["linux", "linux-headers", "linux-omarchy"])
        self.assertEqual(st["pipewire"]["pipewire"], "1:1.6.11-2")
        self.assertIn("lib32-pipewire", st["pipewire"])
        self.assertEqual(sorted(st["wine"]), ["wine"])  # not winetricks
        self.assertEqual(sorted(st["yabridge"]), ["yabridge", "yabridgectl"])
        self.assertEqual(sorted(st["nvidia"]), ["lib32-nvidia-utils", "nvidia-open-dkms", "nvidia-utils"])
        self.assertEqual(d["state_file"], "~/.local/state/omarchy-studio/freeze.state.json")
        self.assertNotIn(self.home, json.dumps(d))
        self.assertFalse(os.path.exists(os.path.join(self.xdg_state, "omarchy-studio")))
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0)
        self.assertIn("freeze: none", r.stdout)
        self.assertIn("pipewire 1:1.6.11-2", r.stdout)
        self.assertIn("advisory", r.stdout)
        self.assert_safe()

    def test_status_active_freeze_flags_drift_and_writes_nothing(self):
        future = (datetime.datetime.now(datetime.timezone.utc)
                  + datetime.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.write_state(expires_at=future)
        before = sha256_file(self.state_path)
        d = self.run_json("status")
        fz = d["freeze"]
        self.assertTrue(fz["active"])
        self.assertFalse(fz["expired"])
        self.assertTrue(fz["advisory"])
        self.assertEqual(fz["expires_at"], future)
        self.assertEqual(fz["held"], ["pipewire", "wireplumber"])
        self.assertGreater(fz["seconds_remaining"], 86400)
        self.assertEqual(d["drift_since_freeze"], [{
            "name": "pipewire", "family": "pipewire", "from": "1:1.6.10-1",
            "to": "1:1.6.11-2", "change": "changed"}])
        r = self.run_cli("status")
        self.assertIn("freeze: ACTIVE (advisory)", r.stdout)
        self.assertIn("DRIFT since freeze (1)", r.stdout)
        self.assertEqual(sha256_file(self.state_path), before)
        self.assert_safe()

    def test_status_expired_freeze(self):
        self.write_state(baseline={"pipewire": "1:1.6.11-2", "wireplumber": "0.5.19-1"})
        d = self.run_json("status")
        self.assertFalse(d["freeze"]["active"])
        self.assertTrue(d["freeze"]["expired"])
        self.assertEqual(d["freeze"]["seconds_remaining"], 0)
        self.assertEqual(d["drift_since_freeze"], [])
        self.assertIn("EXPIRED", self.run_cli("status").stdout)
        self.assert_safe()

    def test_status_expiry_with_patched_clock(self):
        st = {"expires_at": "2026-11-08T00:00:00Z", "created_at": "2026-11-01T00:00:00Z",
              "held": ["wine"], "days": 7}
        utc = datetime.timezone.utc
        v = self.mod.freeze_view(st, datetime.datetime(2026, 11, 7, 23, 59, 59, tzinfo=utc))
        self.assertTrue(v["active"])
        self.assertEqual(v["seconds_remaining"], 1)
        v = self.mod.freeze_view(st, datetime.datetime(2026, 11, 8, 0, 0, 0, tzinfo=utc))
        self.assertFalse(v["active"])
        self.assertTrue(v["expired"])

    def test_status_without_pacman_degrades(self):
        self.remove_pacman()
        d = self.run_json("status")
        self.assertTrue(d["ok"])
        self.assertIn("pacman not found", d["pacman_error"])
        self.assertTrue(all(v == {} for v in d["audio_stack"].values()))
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assert_safe()

    def test_corrupt_or_foreign_state_exits_one_untouched(self):
        os.makedirs(os.path.dirname(self.state_path))
        for content in ("{not json", json.dumps({"schema": "something-else"}),
                        json.dumps({"schema": "omarchy-studio.freeze-state.v1",
                                    "created_at": "yesterday", "expires_at": "x",
                                    "held": [], "baseline": {}})):
            with open(self.state_path, "w", encoding="utf-8") as fh:
                fh.write(content)
            before = sha256_file(self.state_path)
            for args in (("status",), ("freeze",), ("unfreeze",)):
                d = self.run_json(*args, rc=1)
                self.assertFalse(d["ok"])
                self.assertIn("~/.local/state/omarchy-studio/freeze.state.json", d["error"])
                self.assertNotIn(self.home, d["error"])
                r = self.run_cli(*args)
                self.assertEqual(r.returncode, 1)
                self.assertNotIn("Traceback", r.stderr)
            self.assertEqual(sha256_file(self.state_path), before)
        self.assert_safe()

    # ------------------------------------------------------------ freeze / unfreeze

    def test_freeze_dry_run_writes_nothing(self):
        d = self.run_json("freeze", "--days", "3", "--dry-run")
        self.assertTrue(d["dry_run"])
        self.assertFalse(d["written"])
        self.assertEqual(d["state"]["held"], HELD_V1)
        self.assertEqual(d["state"]["days"], 3)
        self.assertFalse(os.path.exists(os.path.join(self.xdg_state, "omarchy-studio")))
        self.assert_safe()

    def test_freeze_writes_state_and_renders_commands(self):
        d = self.run_json("freeze", "--days", "10")
        self.assertTrue(d["written"])
        self.assertFalse(d["extended"])
        with open(self.state_path, encoding="utf-8") as fh:
            st = strict_json_loads(fh.read())
        self.assertEqual(st["schema"], "omarchy-studio.freeze-state.v1")
        self.assertEqual(st["held"], HELD_V1)
        self.assertEqual(st["baseline"]["pipewire"], "1:1.6.11-2")
        self.assertNotIn("linux-firmware", st["held"])
        self.assertNotIn("linux-api-headers", st["held"])
        self.assertNotIn("linux-firmware-nvidia", st["held"])
        created = datetime.datetime.strptime(st["created_at"], "%Y-%m-%dT%H:%M:%SZ")
        expires = datetime.datetime.strptime(st["expires_at"], "%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(expires - created, datetime.timedelta(days=10))
        c = d["commands"]
        self.assertEqual(c["pacman_conf_line"], "IgnorePkg = " + " ".join(HELD_V1))
        self.assertEqual(c["update"], "sudo pacman -Syu --ignore " + ",".join(HELD_V1))
        self.assertTrue(c["snapper_pre"].startswith("sudo snapper -c root create --type pre"))
        self.assertIn("--type post --pre-number <N>", c["snapper_post"])
        r = self.run_cli("status")
        self.assertIn("freeze: ACTIVE (advisory)", r.stdout)
        self.assertIn("no drift since freeze", r.stdout)
        self.assert_safe()

    def test_default_days_is_seven(self):
        d = self.run_json("freeze")
        self.assertEqual(d["state"]["days"], 7)
        self.assert_safe()

    def test_refreeze_extends_and_keeps_baseline(self):
        self.run_json("freeze", "--days", "2")
        with open(self.state_path, encoding="utf-8") as fh:
            first = json.load(fh)
        v2 = dict(PKGS_V1, pipewire="1:1.6.12-1", **{"wine-mono": "10.3.0-1"})
        self.set_packages(v2)
        d = self.run_json("freeze", "--days", "30")
        self.assertTrue(d["extended"])
        st = d["state"]
        self.assertEqual(st["created_at"], first["created_at"])
        self.assertEqual(st["baseline"]["pipewire"], "1:1.6.11-2")  # original baseline kept
        self.assertIn("wine-mono", st["held"])
        self.assertEqual(st["days"], 30)
        drift = self.run_json("status")["drift_since_freeze"]
        self.assertEqual([x["name"] for x in drift], ["pipewire"])
        self.assert_safe()

    def test_refreeze_never_shortens(self):
        self.run_json("freeze", "--days", "30")
        with open(self.state_path, encoding="utf-8") as fh:
            first = json.load(fh)
        d = self.run_json("freeze", "--days", "2")
        self.assertFalse(d["extended"])
        self.assertTrue(d["kept_longer_expiry"])
        self.assertEqual(d["previous_expires_at"], first["expires_at"])
        self.assertEqual(d["state"]["expires_at"], first["expires_at"])
        self.assertEqual(d["state"]["days"], 30)
        with open(self.state_path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["expires_at"], first["expires_at"])
        r = self.run_cli("freeze", "--days", "2")
        self.assertEqual(r.returncode, 0)
        self.assertIn("kept freeze: already runs until " + first["expires_at"], r.stdout)
        self.assert_safe()

    def test_malformed_but_schema_valid_state_exits_one_and_is_kept(self):
        future = (datetime.datetime.now(datetime.timezone.utc)
                  + datetime.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        os.makedirs(os.path.dirname(self.state_path))
        good = {"schema": "omarchy-studio.freeze-state.v1", "created_at": "2026-11-01T00:00:00Z",
                "expires_at": future, "days": 7, "held": ["pipewire"],
                "baseline": {"pipewire": "1:1.6.11-2"}, "advisory": True}
        bad_variants = [
            json.dumps(good).replace('"days": 7', '"days": NaN'),
            json.dumps(good).replace('"days": 7', '"days": Infinity'),
            json.dumps(dict(good, days=0)),
            json.dumps(dict(good, days=True)),
            json.dumps(dict(good, held=["pipewire; rm -rf ~"])),
            json.dumps(dict(good, held=["-Syu"])),
            json.dumps(dict(good, baseline={"pipewire": "1.0 && true"})),
        ]
        for content in bad_variants:
            with open(self.state_path, "w", encoding="utf-8") as fh:
                fh.write(content)
            before = sha256_file(self.state_path)
            for args in (("status",), ("freeze",), ("unfreeze",)):
                d = self.run_json(*args, rc=1)
                self.assertFalse(d["ok"], content)
                r = self.run_cli(*args)
                self.assertEqual(r.returncode, 1, content)
                self.assertNotIn("Traceback", r.stderr + r.stdout)
            self.assertEqual(sha256_file(self.state_path), before, content)
        self.assert_safe()

    def test_freeze_replaces_expired(self):
        self.write_state()
        d = self.run_json("freeze", "--days", "1")
        self.assertFalse(d["extended"])
        self.assertTrue(d["replaced_expired"])
        self.assertEqual(d["state"]["baseline"]["pipewire"], "1:1.6.11-2")
        self.assert_safe()

    def test_freeze_fails_cleanly_without_pacman(self):
        self.remove_pacman()
        d = self.run_json("freeze", rc=1)
        self.assertIn("nothing written", d["error"])
        self.assertFalse(os.path.exists(self.state_path))
        self.assert_safe()

    def test_freeze_fails_when_pacman_errors(self):
        self.set_packages(PKGS_V1, exit_code=1)
        d = self.run_json("freeze", rc=1)
        self.assertIn("pacman -Q exited 1", d["error"])
        self.assertFalse(os.path.exists(self.state_path))
        self.assert_safe()

    def test_freeze_nothing_to_hold(self):
        self.set_packages({"bash": "5.3.3-1", "zstd": "1.5.7-2"})
        d = self.run_json("freeze", rc=1)
        self.assertIn("nothing to hold", d["error"])
        self.assertFalse(os.path.exists(self.state_path))

    def test_unfreeze_dry_run_then_real(self):
        self.run_json("freeze")
        before = sha256_file(self.state_path)
        d = self.run_json("unfreeze", "--dry-run")
        self.assertTrue(d["was_frozen"])
        self.assertFalse(d["removed"])
        self.assertEqual(sha256_file(self.state_path), before)
        self.assertEqual(d["commands"]["pacman_conf_line_to_remove"], "IgnorePkg = " + " ".join(HELD_V1))
        self.assertEqual(d["commands"]["update"], "sudo pacman -Syu")
        d = self.run_json("unfreeze")
        self.assertTrue(d["removed"])
        self.assertFalse(os.path.exists(self.state_path))
        d = self.run_json("unfreeze")
        self.assertFalse(d["was_frozen"])
        self.assertFalse(d["removed"])
        self.assertIn("nothing to undo", self.run_cli("unfreeze").stdout)
        self.assertEqual(self.run_json("status")["freeze"]["present"], False)
        self.assert_safe()

    # ------------------------------------------------------------ snapshots / diff

    def test_bundle_diff_without_snapshot_exits_one(self):
        d = self.run_json("bundle-diff", rc=1)
        self.assertIn("snapshot-versions", d["error"])
        self.run_json("snapshot-versions")
        d = self.run_json("bundle-diff", "--previous", rc=1)
        self.assertIn("need 2", d["error"])
        self.assert_safe()

    def test_snapshot_then_diff_flags_audio_drift(self):
        d = self.run_json("snapshot-versions")
        self.assertEqual(d["package_count"], len(PKGS_V1))
        self.assertTrue(d["snapshot_file"].startswith("~/.local/state/omarchy-studio/version-snapshots/"))
        d = self.run_json("bundle-diff")
        self.assertFalse(d["audio_stack_drift"])
        self.assertEqual(d["audio_stack_changes"], [])
        self.assertEqual(d["other_change_count"], 0)

        v2 = dict(PKGS_V1)
        v2["pipewire"] = "1:1.6.12-1"
        v2["zstd"] = "1.5.8-1"
        del v2["yabridgectl"]
        v2["wine-staging"] = "11.23-1"
        self.set_packages(v2)
        self.set_kernel("7.4.0-1-omarchy")
        d = self.run_json("bundle-diff")
        self.assertTrue(d["audio_stack_drift"])
        self.assertTrue(d["running_kernel_changed"])
        self.assertEqual(d["to"]["kernel_running"], "7.4.0-1-omarchy")
        by = {c["name"]: c for c in d["audio_stack_changes"]}
        self.assertEqual(set(by), {"pipewire", "yabridgectl", "wine-staging"})
        self.assertEqual(by["pipewire"]["change"], "changed")
        self.assertEqual(by["pipewire"]["from"], "1:1.6.11-2")
        self.assertEqual(by["yabridgectl"]["change"], "removed")
        self.assertEqual(by["wine-staging"]["change"], "added")
        self.assertEqual(by["wine-staging"]["family"], "wine")
        self.assertEqual(d["other_change_count"], 1)
        self.assertEqual(d["other_changes"][0]["name"], "zstd")
        r = self.run_cli("bundle-diff")
        self.assertIn("AUDIO-STACK DRIFT (3)", r.stdout)
        self.assertIn("running kernel: 7.3.6-1-omarchy -> 7.4.0-1-omarchy", r.stdout)

        self.run_json("snapshot-versions")
        d = self.run_json("bundle-diff", "--previous")
        self.assertEqual(d["to"]["source"], "snapshot")
        self.assertEqual({c["name"] for c in d["audio_stack_changes"]},
                         {"pipewire", "yabridgectl", "wine-staging"})
        self.assertEqual(len(os.listdir(self.snap_dir)), 2)
        self.assert_safe()

    def test_snapshot_same_second_does_not_overwrite_and_prunes(self):
        utc = datetime.timezone.utc
        now = datetime.datetime(2026, 11, 30, 12, 0, 0, tzinfo=utc)
        env = dict(self.env)
        old_path = os.environ.get("PATH")
        os.environ["PATH"] = env["PATH"]
        try:
            with open(os.devnull, "w") as dn:
                saved = sys.stdout
                sys.stdout = dn
                try:
                    self.assertEqual(self.mod.cmd_snapshot(True, env=env, now=now), 0)
                    self.assertEqual(self.mod.cmd_snapshot(True, env=env, now=now), 0)
                    for i in range(self.mod.SNAPSHOT_KEEP + 3):
                        t = now + datetime.timedelta(minutes=i + 1)
                        self.assertEqual(self.mod.cmd_snapshot(True, env=env, now=t), 0)
                finally:
                    sys.stdout = saved
        finally:
            os.environ["PATH"] = old_path
        names = sorted(os.listdir(self.snap_dir))
        self.assertEqual(len(names), self.mod.SNAPSHOT_KEEP)
        self.assertNotIn("20261130T120000Z.json", names)
        self.assertNotIn("20261130T120000Z-1.json", names)
        self.assert_safe()

    def test_corrupt_snapshot_exits_one(self):
        os.makedirs(self.snap_dir)
        with open(os.path.join(self.snap_dir, "20261130T120000Z.json"), "w") as fh:
            fh.write("{broken")
        d = self.run_json("bundle-diff", rc=1)
        self.assertIn("cannot read snapshot", d["error"])
        self.assertNotIn(self.home, d["error"])
        good = {"schema": "omarchy-studio.version-snapshot.v1", "taken_at": "2026-11-30T12:00:00Z",
                "kernel_running": "7.3.6-1-omarchy", "packages": {"pipewire": "1:1.6.11-2"}}
        for snap in ({k: v for k, v in good.items() if k != "taken_at"},
                     dict(good, kernel_running=5), dict(good, packages=["pipewire"]),
                     dict(good, schema="other")):
            with open(os.path.join(self.snap_dir, "20261130T120000Z.json"), "w") as fh:
                json.dump(snap, fh)
            for args in (("bundle-diff",),):
                d = self.run_json(*args, rc=1)
                self.assertFalse(d["ok"])
                r = self.run_cli(*args)
                self.assertEqual(r.returncode, 1)
                self.assertNotIn("Traceback", r.stderr + r.stdout)
        with open(os.path.join(self.snap_dir, "20261130T120000Z.json"), "w") as fh:
            fh.write(json.dumps(good).replace('"7.3.6-1-omarchy"', "NaN"))
        self.assertIn("non-RFC-8259", self.run_json("bundle-diff", rc=1)["error"])
        self.assert_safe()

    # ------------------------------------------------------------ family matching

    def test_family_matching(self):
        f = self.mod.family_of
        for name, fam in [("linux", "kernel"), ("linux-zen-headers", "kernel"), ("linux-rt", "kernel"),
                          ("linux-firmware", None), ("linux-api-headers", None),
                          ("linux-firmware-nvidia", None), ("pipewire-jack", "pipewire"),
                          ("gst-plugin-pipewire", "pipewire"), ("lib32-libpipewire", "pipewire"),
                          ("libwireplumber", "wireplumber"), ("wine-staging", "wine"),
                          ("winetricks", None), ("yabridgectl", "yabridge"),
                          ("opencl-nvidia", "nvidia"), ("nvidia-dkms", "nvidia"),
                          ("bash", None)]:
            self.assertEqual(f(name), fam, name)

    def test_json_is_strict(self):
        self.run_json("freeze")
        self.run_json("snapshot-versions")
        for args in (("status",), ("freeze", "--dry-run"), ("unfreeze", "--dry-run"),
                     ("snapshot-versions",), ("bundle-diff",)):
            r = self.run_cli("--json", *args)
            self.assertEqual(r.returncode, 0, args)
            for bad in ("NaN", "Infinity"):
                self.assertNotIn(bad, r.stdout)
            d = strict_json_loads(r.stdout)
            self.assertEqual(d["schema"], "omarchy-studio.freeze.v1")
        self.assert_safe()


if __name__ == "__main__":
    unittest.main(verbosity=2)
