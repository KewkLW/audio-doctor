#!/usr/bin/env python3
"""Offline unit tests for audit/omarchy-studio-runtime.

Every run uses a scratch HOME / XDG dirs, a synthetic /proc root, logging stubs for
wine and yabridgectl (the only argv allowed is exactly '--version') and guard stubs
for everything that could start Wine, touch a package or play audio. Nothing here
reads the real HOME, the real /proc or the installed Wine.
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
SCRIPT = os.path.join(REPO, "audit", "omarchy-studio-runtime")
HZ = os.sysconf("SC_CLK_TCK")
UID = os.getuid()

# Sentinel names that must never appear in default output.
VENDOR_PREFIX = ".wine-zzvendoracme"
PLUGIN_NAME = "ZzSecretSynthPro"
VENDOR_DIR = "ZzAcmeAudioWorks"


def load_module():
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader = SourceFileLoader("omarchy_studio_runtime", SCRIPT)
        spec = importlib.util.spec_from_loader("omarchy_studio_runtime", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = keep


def strict_json_loads(text):
    def _reject(val):
        raise ValueError(f"Non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject)


def tree_digest(root):
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in sorted(os.walk(root)):
        dirnames.sort()
        for n in sorted(dirnames + filenames):
            p = os.path.join(dirpath, n)
            st = os.lstat(p)
            h.update(f"{os.path.relpath(p, root)} {st.st_mode} {st.st_size} {st.st_mtime_ns}\n".encode())
            if os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()


class StudioRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-studio-runtime-test-")
        self.home = os.path.join(self.tmp, "scratch_home_user")
        self.guard = os.path.join(self.tmp, "guard")
        self.stubbin = os.path.join(self.tmp, "stubbin")
        self.proc = os.path.join(self.tmp, "proc")
        for d in (self.home, self.guard, self.stubbin, self.proc):
            os.makedirs(d)
        self.called = os.path.join(self.tmp, "called")
        self.version_log = os.path.join(self.tmp, "version.log")
        open(self.called, "w").close()
        open(self.version_log, "w").close()
        for tool in ("wineserver", "wineboot", "winecfg", "winetricks", "wine64", "msiexec",
                     "sudo", "pacman", "pkill", "kill", "killall", "pw-play", "pw-cat",
                     "aplay", "pactl", "wpctl", "systemctl"):
            p = os.path.join(self.guard, tool)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 99\n')
            os.chmod(p, 0o755)
        self.uptime(10000)
        self.env = {
            "HOME": self.home,
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
            "PATH": f"{self.guard}:{self.stubbin}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "OMARCHY_STUDIO_RUNTIME_PROC": self.proc,
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ fixtures

    def stub_version(self, name, output, code=0):
        p = os.path.join(self.stubbin, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n"
                     f'echo "{name} $*" >>"{self.version_log}"\n'
                     f'[ "$#" = 1 ] && [ "$1" = "--version" ] || {{ echo "{name} $*" >>"{self.called}"; exit 98; }}\n'
                     f"printf '%s\\n' '{output}'\nexit {code}\n")
        os.chmod(p, 0o755)

    def stubs(self, wine="wine-11.22", yab="yabridgectl 5.1.1"):
        if wine is not None:
            self.stub_version("wine", wine)
        if yab is not None:
            self.stub_version("yabridgectl", yab)

    def make_prefix(self, rel, arch="win64", vst3=0, vst2=0, clap=0, complete=True):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.join(p, "drive_c"), exist_ok=True)
        if complete:
            with open(os.path.join(p, "system.reg"), "w", encoding="utf-8") as fh:
                fh.write("WINE REGISTRY Version 2\n;; All keys relative to REGISTRY\\\\Machine\n\n"
                         f"#arch={arch}\n")
        pf = os.path.join(p, "drive_c", "Program Files")
        v3 = os.path.join(pf, "Common Files", "VST3", VENDOR_DIR)
        v2 = os.path.join(pf, "Steinberg", "VstPlugins", VENDOR_DIR)
        cl = os.path.join(pf, "Common Files", "CLAP")
        for i in range(vst3):
            b = os.path.join(v3, f"{PLUGIN_NAME}{i}.vst3", "Contents", "x86_64-win")
            os.makedirs(b)
            open(os.path.join(b, f"{PLUGIN_NAME}{i}.vst3"), "w").close()
        if vst3:  # a helper dll inside the VST3 tree must not count as VST2
            open(os.path.join(v3, "helper.dll"), "w").close()
        for i in range(vst2):
            os.makedirs(v2, exist_ok=True)
            open(os.path.join(v2, f"{PLUGIN_NAME}{i}.dll"), "w").close()
        for i in range(clap):
            os.makedirs(cl, exist_ok=True)
            open(os.path.join(cl, f"{PLUGIN_NAME}{i}.clap"), "w").close()
        return p

    def yab_config(self, dirs, last_wine="wine-11.22"):
        d = os.path.join(self.home, ".config", "yabridgectl")
        os.makedirs(d, exist_ok=True)
        body = "plugin_dirs = [\n" + "".join(f"    '{x}',\n" for x in dirs) + "]\n"
        body += "vst2_location = 'centralized'\nno_verify = false\nblacklist = []\n"
        if last_wine is not None:
            body += f"\n[last_known_config]\nwine_version = '{last_wine}'\nyabridge_host_hash = 1\n"
        with open(os.path.join(d, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(body)

    def uptime(self, secs):
        with open(os.path.join(self.proc, "uptime"), "w") as fh:
            fh.write(f"{secs:.2f} 1234.00\n")

    def proc_entry(self, pid, comm, argv0, state="S", age=600, uid=UID, cwd=None, uptime=10000):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        start = int((uptime - age) * HZ)
        rest = [state, "1"] + ["0"] * 17 + [str(start)] + ["0"] * 10
        with open(os.path.join(d, "stat"), "w") as fh:
            fh.write(f"{pid} ({comm}) " + " ".join(rest) + "\n")
        with open(os.path.join(d, "status"), "w") as fh:
            fh.write(f"Name:\t{comm}\nState:\t{state}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
        with open(os.path.join(d, "cmdline"), "wb") as fh:
            fh.write(argv0.encode() + b"\0--secret-arg\0")
        if cwd:
            os.symlink(cwd, os.path.join(d, "cwd"))

    def server_dir_for(self, prefix):
        st = os.stat(prefix)
        return f"/tmp/.wine-{UID}/server-{st.st_dev:x}-{st.st_ino:x}"

    # ------------------------------------------------------------ runners

    def run_cli(self, *args, env=None):
        return sp.run([sys.executable, "-I", SCRIPT, *args], env=env or self.env,
                      capture_output=True, text=True, timeout=60)

    def run_json(self, *args):
        r = self.run_cli("--json", *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return strict_json_loads(r.stdout)

    def assert_safe(self):
        with open(self.called, encoding="utf-8") as fh:
            called = fh.read().strip()
        self.assertEqual(called, "", f"forbidden command(s) executed:\n{called}")
        with open(self.version_log, encoding="utf-8") as fh:
            for line in fh.read().splitlines():
                self.assertIn(line, ("wine --version", "yabridgectl --version"))

    def find(self, rep, check, sev=None):
        return [f for f in rep["findings"] if f["check"] == check and (sev is None or f["severity"] == sev)]

    # ------------------------------------------------------------ CLI contract

    def test_help_exit_0_runs_nothing(self):
        self.stubs()
        for flag in ("--help", "-h"):
            r = self.run_cli(flag)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("usage: omarchy-studio-runtime", r.stdout)
        with open(self.version_log) as fh:
            self.assertEqual(fh.read(), "", "--help must not run wine or yabridgectl")
        self.assert_safe()

    def test_unknown_flag_and_bad_values_exit_2(self):
        self.stubs()
        for args in (("--no-such-flag",), ("status",), ("--wine",), ("--yabridgectl",),
                     ("--prefix-dir",), ("--orphan-age",), ("--orphan-age", "-5"),
                     ("--orphan-age", "abc"), ("--wine", ""), ("--json", "--bogus")):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, f"{args}: {r.stdout}{r.stderr}")
            self.assertIn("omarchy-studio-runtime:", r.stderr)
            self.assertEqual(r.stdout, "")
        with open(self.version_log) as fh:
            self.assertEqual(fh.read(), "")
        self.assert_safe()

    def test_json_strict_and_shape(self):
        self.stubs()
        self.make_prefix(".wine", vst3=2)
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = strict_json_loads(r.stdout)
        self.assertEqual(d["schema"], "omarchy-studio.runtime.v1")
        self.assertEqual(d["command"], "omarchy-studio-runtime")
        self.assertTrue(d["read_only"])
        for k in ("versions", "yabridge_config", "prefixes", "wineservers", "findings", "summary", "verdict"):
            self.assertIn(k, d)
        self.assertEqual(set(d["summary"]), {"OK", "INFO", "WARN", "BREAK"})
        self.assertEqual(sum(d["summary"].values()), len(d["findings"]))
        self.assert_safe()

    def test_json_dump_rejects_nan(self):
        # the tool dumps with allow_nan=False: a NaN must raise, never print NaN
        with self.assertRaises(ValueError):
            json.dumps({"x": float("nan")}, allow_nan=False)
        with open(SCRIPT, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("allow_nan=False", src)

    def test_text_exit_1_on_break_json_exit_0(self):
        self.stubs("wine-9.22", "yabridgectl 5.1.1")
        r = self.run_cli()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BREAK click-offset-pair", r.stdout)
        self.assertIn("verdict BREAK", r.stdout)
        d = self.run_json()
        self.assertEqual(d["verdict"], "BREAK")
        self.assert_safe()

    def test_text_exit_0_when_no_break(self):
        self.stubs("wine-9.21", "yabridgectl 5.1.1")
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("BREAK", r.stdout.replace("0 BREAK", ""))
        self.assert_safe()

    # ------------------------------------------------------------ versions

    def verdict_for(self, wine, yab):
        self.stubs(wine, yab)
        d = self.run_json()
        self.assert_safe()
        pair = self.find(d, "click-offset-pair")
        self.assertEqual(len(pair), 1, d["findings"])
        return pair[0]["severity"]

    def test_broken_pair_boundaries(self):
        cases = [
            ("wine-9.21", "yabridgectl 5.1.1", "OK"),
            ("wine-9.22", "yabridgectl 5.1.1", "BREAK"),
            ("wine-9.22 (Staging)", "yabridgectl 5.1.1", "BREAK"),
            ("wine-10.0-rc1", "yabridgectl 5.1.1", "BREAK"),
            ("wine-11.22", "yabridgectl 5.1.1", "BREAK"),
            ("wine-9.0", "yabridgectl 5.1.1", "OK"),
            ("wine-8.21", "yabridgectl 5.0.0", "OK"),
            ("wine-11.22", "yabridgectl 5.1.0", "BREAK"),
            ("wine-11.22", "yabridgectl 4.0.2", "BREAK"),
            ("wine-11.22", "yabridgectl 5.1.2", "OK"),
            ("wine-11.22", "yabridgectl 5.2.0", "OK"),
            ("wine-11.22", "yabridgectl 6.0", "OK"),
        ]
        for wine, yab, want in cases:
            with self.subTest(wine=wine, yab=yab):
                self.assertEqual(self.verdict_for(wine, yab), want)

    def test_break_note_is_actionable(self):
        self.stubs("wine-11.22", "yabridgectl 5.1.1")
        d = self.run_json()
        f = self.find(d, "click-offset-pair", "BREAK")[0]
        self.assertIn("9.21", f["note"])
        self.assertIn("yabridgectl sync", f["note"])
        self.assertIn("click", f["message"] + f["note"])

    def test_version_stub_env_runs_nothing(self):
        self.stubs("wine-1.0", "yabridgectl 1.0.0")  # would give a different answer if run
        self.env["OMARCHY_STUDIO_RUNTIME_WINE_VERSION"] = "wine-9.22"
        self.env["OMARCHY_STUDIO_RUNTIME_YABRIDGE_VERSION"] = "yabridgectl 5.1.1"
        d = self.run_json()
        with open(self.version_log) as fh:
            self.assertEqual(fh.read(), "", "env stubs must skip executing the binaries")
        self.assertEqual(d["versions"]["wine"]["source"], "env")
        self.assertEqual(d["versions"]["wine"]["version"], "9.22")
        self.assertEqual(self.find(d, "click-offset-pair")[0]["severity"], "BREAK")
        self.assert_safe()

    def test_only_version_argv_reaches_binaries(self):
        self.stubs()
        self.run_json()
        with open(self.version_log) as fh:
            lines = sorted(fh.read().splitlines())
        self.assertEqual(lines, ["wine --version", "yabridgectl --version"])
        self.assert_safe()

    def test_both_absent_degrades_cleanly(self):
        # PATH without the real wine: only guard and stub dirs plus a shell
        self.env["PATH"] = f"{self.guard}:{self.stubbin}"
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("wine         not installed", r.stdout)
        self.assertIn("yabridgectl  not installed", r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        d = self.run_json()
        self.assertEqual(d["versions"]["wine"]["status"], "absent")
        self.assertEqual(d["versions"]["yabridgectl"]["status"], "absent")
        self.assertEqual(self.find(d, "click-offset-pair"), [])
        self.assertEqual(d["prefixes"]["layout"], "none")
        self.assertNotEqual(d["verdict"], "BREAK")
        self.assert_safe()

    def test_one_side_absent(self):
        self.env["PATH"] = f"{self.guard}:{self.stubbin}"
        self.stubs(wine="wine-11.22", yab=None)
        d = self.run_json()
        self.assertEqual(d["versions"]["yabridgectl"]["status"], "absent")
        self.assertEqual(self.find(d, "click-offset-pair"), [])
        self.assertEqual(len(self.find(d, "yabridge", "INFO")), 1)
        os.unlink(os.path.join(self.stubbin, "wine"))
        self.stubs(wine=None, yab="yabridgectl 5.1.1")
        d = self.run_json()
        self.assertEqual(d["versions"]["wine"]["status"], "absent")
        self.assertEqual(self.find(d, "click-offset-pair"), [])
        self.assert_safe()

    def test_override_none_disables(self):
        self.stubs()
        d = self.run_json("--wine", "none", "--yabridgectl", "none")
        self.assertEqual(d["versions"]["wine"]["status"], "absent")
        with open(self.version_log) as fh:
            self.assertEqual(fh.read(), "")

    def test_unparsable_and_failing_version(self):
        self.stub_version("wine", "something odd")
        self.stub_version("yabridgectl", "boom", code=3)
        d = self.run_json()
        self.assertEqual(d["versions"]["wine"]["status"], "unparsed")
        self.assertEqual(d["versions"]["yabridgectl"]["status"], "error")
        self.assertEqual(len(self.find(d, "wine", "WARN")), 1)
        self.assertEqual(len(self.find(d, "yabridge", "WARN")), 1)
        self.assertEqual(self.find(d, "click-offset-pair"), [])
        self.assert_safe()

    def test_version_parser(self):
        pv = self.mod.parse_version
        self.assertEqual(pv("wine-9.22 (Staging)"), (9, 22))
        self.assertEqual(pv("wine-10.0-rc1"), (10, 0))
        self.assertEqual(pv("yabridgectl 5.1.1"), (5, 1, 1))
        self.assertIsNone(pv("no digits"))

    # ------------------------------------------------------------ prefixes

    def test_no_prefix(self):
        self.stubs()
        d = self.run_json()
        self.assertEqual(d["prefixes"]["layout"], "none")
        self.assertEqual(d["prefixes"]["count"], 0)
        self.assertEqual(len(self.find(d, "prefix-layout", "INFO")), 1)

    def test_monolithic(self):
        self.stubs()
        self.make_prefix(".wine", vst3=3, vst2=2, clap=1)
        self.yab_config(["~/.wine/drive_c/Program Files/Common Files/VST3"])
        d = self.run_json()
        pr = d["prefixes"]
        self.assertEqual(pr["layout"], "monolithic")
        self.assertEqual(pr["plugin_hosting"], "monolithic")
        item = pr["items"][0]
        self.assertEqual(item["label"], "default")
        self.assertEqual(item["arch"], "win64")
        self.assertEqual(item["plugins"], {"vst3": 3, "vst2": 2, "clap": 1})
        self.assertEqual(len(self.find(d, "prefix-layout", "INFO")), 1)
        self.assert_safe()

    def test_multi_prefix_monolithic_hosting_without_yabridge_config(self):
        self.stubs()
        self.make_prefix(".wine", vst3=2)
        self.make_prefix(VENDOR_PREFIX)  # an app prefix with no plugins
        d = self.run_json()
        pr = d["prefixes"]
        self.assertEqual(pr["layout"], "multi-prefix")
        self.assertEqual(pr["plugin_hosting"], "monolithic")
        self.assertEqual([p["label"] for p in pr["items"]], ["default", "prefix-1"])
        self.assertEqual(pr["items"][1]["kind"], "dot-wine-named")

    def test_per_vendor(self):
        self.stubs()
        self.make_prefix(".wine")
        self.make_prefix(VENDOR_PREFIX, vst3=1)
        self.make_prefix(os.path.join(".local", "share", "wineprefixes", "zzother"), vst2=1)
        self.yab_config([
            f"~/{VENDOR_PREFIX}/drive_c/Program Files/Common Files/VST3",
            "~/.local/share/wineprefixes/zzother/drive_c/Program Files/Steinberg/VstPlugins",
        ])
        d = self.run_json()
        pr = d["prefixes"]
        self.assertEqual(pr["count"], 3)
        self.assertEqual(pr["plugin_hosting"], "per-vendor")
        self.assertEqual(sorted(pr["hosting_prefixes"]), ["prefix-1", "prefix-2"])
        self.assertEqual(self.find(d, "prefix-layout")[0]["severity"], "OK")
        kinds = sorted(p["kind"] for p in pr["items"])
        self.assertEqual(kinds, ["default", "dot-wine-named", "wineprefixes"])

    def test_stale_yabridge_dir_and_gone_prefix(self):
        self.stubs()
        self.make_prefix(".wine", vst3=1)
        self.yab_config([
            "~/.wine/drive_c/Program Files/Common Files/VST3",
            "~/.wine-zzgone/drive_c/Program Files/Common Files/VST3",
        ])
        d = self.run_json()
        y = d["yabridge_config"]
        self.assertEqual(y["plugin_dirs"], 2)
        self.assertEqual(y["plugin_dirs_missing"], 1)
        gone = [p for p in d["prefixes"]["items"] if not p["exists"]]
        self.assertEqual(len(gone), 1)
        self.assertEqual(gone[0]["kind"], "yabridge")
        self.assertEqual(len(self.find(d, "yabridge-dirs", "WARN")), 1)
        self.assertTrue(any("does not exist" in f["message"] for f in self.find(d, "prefix-health", "WARN")))
        # a gone prefix does not host plugins: still monolithic in ~/.wine
        self.assertEqual(d["prefixes"]["plugin_hosting"], "monolithic")
        self.assertEqual(d["prefixes"]["hosting_prefixes"], ["default"])
        self.assertEqual(self.find(d, "prefix-layout")[0]["severity"], "INFO")

    def test_yabridge_points_only_at_gone_prefix(self):
        self.stubs("wine-11.22", "yabridgectl 5.2.0")
        self.yab_config(["~/.wine/drive_c/Program Files/Common Files/VST3"], last_wine="wine-11.17")
        d = self.run_json()
        pr = d["prefixes"]
        self.assertEqual(pr["layout"], "none")
        self.assertEqual(pr["plugin_hosting"], "none")
        self.assertEqual(pr["hosting_prefixes"], [])
        self.assertEqual(pr["count"], 0)
        self.assertTrue(any("default: prefix referenced by yabridge does not exist" in f["message"]
                            for f in self.find(d, "prefix-health", "WARN")))
        self.assertEqual(len(self.find(d, "yabridge-dirs", "WARN")), 1)
        self.assertEqual(len(self.find(d, "yabridge-sync", "WARN")), 1)
        self.assertEqual(len(self.find(d, "prefix-layout", "INFO")), 1)
        self.assertEqual(d["verdict"], "WARN")

    def test_incomplete_and_win32_prefix(self):
        self.stubs()
        self.make_prefix(".wine", complete=False)
        self.make_prefix(VENDOR_PREFIX, arch="win32")
        d = self.run_json()
        items = {p["label"]: p for p in d["prefixes"]["items"]}
        self.assertFalse(items["default"]["complete"])
        self.assertEqual(items["prefix-1"]["arch"], "win32")
        msgs = [f["message"] for f in self.find(d, "prefix-health")]
        self.assertTrue(any("default: incomplete prefix" in m for m in msgs), msgs)
        self.assertTrue(any("prefix-1: 32 bit prefix" in m for m in msgs), msgs)

    def test_wine_changed_since_sync(self):
        self.stubs("wine-11.22", "yabridgectl 5.2.0")
        self.make_prefix(".wine")
        self.yab_config(["~/.wine/drive_c/Program Files/Common Files/VST3"], last_wine="wine-11.17")
        d = self.run_json()
        f = self.find(d, "yabridge-sync", "WARN")
        self.assertEqual(len(f), 1)
        self.assertIn("11.17 -> 11.22", f[0]["message"])
        self.yab_config(["~/.wine/drive_c/Program Files/Common Files/VST3"], last_wine="wine-11.22")
        self.assertEqual(self.find(self.run_json(), "yabridge-sync"), [])

    def test_bad_yabridge_config(self):
        self.stubs()
        d = os.path.join(self.home, ".config", "yabridgectl")
        os.makedirs(d)
        with open(os.path.join(d, "config.toml"), "w") as fh:
            fh.write("plugin_dirs = [ 'unterminated\n")
        r = self.run_json()
        self.assertEqual(r["yabridge_config"]["config"], "unreadable")

    def test_wineprefix_env_and_prefix_dir_flag(self):
        self.stubs()
        a = self.make_prefix("custom-a")
        b = self.make_prefix("custom-b")
        self.env["WINEPREFIX"] = a
        d = self.run_json("--prefix-dir", b)
        kinds = sorted(p["kind"] for p in d["prefixes"]["items"])
        self.assertEqual(kinds, ["WINEPREFIX", "extra"])

    # ------------------------------------------------------------ privacy

    def test_privacy_default_output(self):
        self.stubs()
        self.make_prefix(".wine", vst3=2)
        self.make_prefix(VENDOR_PREFIX, vst3=1, vst2=1)
        self.yab_config([f"~/{VENDOR_PREFIX}/drive_c/Program Files/Common Files/VST3",
                         "~/.wine/drive_c/Program Files/Common Files/VST3"])
        pfx = os.path.join(self.home, VENDOR_PREFIX)
        self.proc_entry(500, "wineserver", "/usr/bin/wineserver", cwd=self.server_dir_for(pfx))
        self.proc_entry(501, f"{PLUGIN_NAME}.exe", f"C:\\{VENDOR_DIR}\\{PLUGIN_NAME}.exe")
        for args in ((), ("--json",)):
            r = self.run_cli(*args)
            blob = r.stdout + r.stderr
            for secret in (self.home, self.tmp, VENDOR_PREFIX, "zzvendoracme", PLUGIN_NAME,
                           VENDOR_DIR, "--secret-arg"):
                self.assertNotIn(secret, blob, f"{secret!r} leaked with {args}")
        self.assert_safe()

    def test_show_paths_uses_tilde(self):
        self.stubs()
        self.make_prefix(".wine")
        self.make_prefix(VENDOR_PREFIX)
        r = self.run_cli("--show-paths")
        self.assertIn("~/.wine", r.stdout)
        self.assertIn(f"~/{VENDOR_PREFIX}", r.stdout)
        self.assertNotIn(self.home, r.stdout)
        d = self.run_json("--show-paths")
        self.assertEqual(sorted(p["path"] for p in d["prefixes"]["items"]),
                         sorted(["~/.wine", f"~/{VENDOR_PREFIX}"]))

    # ------------------------------------------------------------ wineservers

    def test_wineserver_with_client_is_ok(self):
        self.stubs()
        pfx = self.make_prefix(".wine")
        self.proc_entry(100, "wineserver", "/usr/bin/wineserver", cwd=self.server_dir_for(pfx))
        self.proc_entry(101, "yabridge-host.e", "/usr/bin/yabridge-host.exe")
        self.proc_entry(102, "services.exe", "C:\\windows\\system32\\services.exe")
        d = self.run_json()
        ws = d["wineservers"]
        self.assertEqual(len(ws["wineservers"]), 1)
        s = ws["wineservers"][0]
        self.assertEqual(s["verdict"], "ok")
        self.assertEqual(s["prefix"], "default")
        self.assertEqual(ws["yabridge_hosts"], 1)
        self.assertEqual(ws["your_wine_system_processes"], 1)
        self.assertEqual(self.find(d, "wineserver")[0]["severity"], "OK")

    def test_orphaned_wineserver(self):
        self.stubs()
        self.proc_entry(200, "wineserver", "/usr/bin/wineserver", age=3600)
        self.proc_entry(201, "explorer.exe", "C:\\windows\\explorer.exe")  # system only
        d = self.run_json()
        self.assertEqual(d["wineservers"]["wineservers"][0]["verdict"], "orphaned")
        f = self.find(d, "wineserver", "WARN")
        self.assertEqual(len(f), 1)
        self.assertIn("pid 200", f[0]["message"])
        self.assertIn("never does", f[0]["note"])
        self.assert_safe()

    def test_young_wineserver_not_orphaned_and_orphan_age_flag(self):
        self.stubs()
        self.proc_entry(300, "wineserver", "/usr/bin/wineserver", age=30)
        d = self.run_json()
        self.assertEqual(d["wineservers"]["wineservers"][0]["verdict"], "ok")
        d = self.run_json("--orphan-age", "10")
        self.assertEqual(d["wineservers"]["wineservers"][0]["verdict"], "orphaned")

    def test_zombie_is_stuck_d_state_is_not(self):
        self.stubs()
        self.proc_entry(400, "wineserver", "/usr/bin/wineserver", state="Z")
        self.proc_entry(401, "wineserver", "/usr/bin/wineserver", state="D")
        self.proc_entry(402, "zzapp.exe", "C:\\zz\\zzapp.exe")  # a live program: not orphaned
        d = self.run_json()
        v = {s["pid"]: s["verdict"] for s in d["wineservers"]["wineservers"]}
        self.assertEqual(v, {400: "stuck", 401: "ok"})
        self.assertTrue(any("stuck" in f["message"] for f in self.find(d, "wineserver", "WARN")))

    def test_other_users_wineserver_counted_not_judged(self):
        self.stubs()
        self.proc_entry(600, "wineserver", "/usr/bin/wineserver", uid=UID + 4242, age=9999)
        d = self.run_json()
        self.assertEqual(d["wineservers"]["wineservers"], [])
        self.assertEqual(d["wineservers"]["other_users_wineservers"], 1)
        self.assertEqual(self.find(d, "wineserver")[0]["severity"], "OK")

    def test_unreadable_proc_degrades(self):
        self.stubs()
        self.env["OMARCHY_STUDIO_RUNTIME_PROC"] = os.path.join(self.tmp, "no-such-proc")
        d = self.run_json()
        self.assertFalse(d["wineservers"]["proc_readable"])
        self.assertEqual(self.find(d, "wineserver")[0]["severity"], "INFO")

    # ------------------------------------------------------------ read-only

    def test_read_only_scratch_home_unchanged(self):
        self.stubs()
        self.make_prefix(".wine", vst3=2, vst2=1)
        self.make_prefix(VENDOR_PREFIX, arch="win32")
        self.yab_config(["~/.wine/drive_c/Program Files/Common Files/VST3"], last_wine="wine-11.17")
        self.proc_entry(700, "wineserver", "/usr/bin/wineserver", age=3600)
        before_home, before_proc = tree_digest(self.home), tree_digest(self.proc)
        for args in ((), ("--json",), ("--show-paths",), ("--help",), ("--bogus",)):
            self.run_cli(*args)
        self.assertEqual(tree_digest(self.home), before_home, "scratch HOME changed")
        self.assertEqual(tree_digest(self.proc), before_proc, "fake /proc changed")
        self.assert_safe()

    def test_source_never_kills_or_writes(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            src = fh.read()
        for bad in ("os.kill", "import signal", "os.remove", "os.unlink", "shutil.rmtree",
                    "os.rename", "os.replace", "os.makedirs", "os.mkdir", "os.chmod", "'w'", '"w"',
                    "'a'", '"a"', "os.system", "os.exec", "os.spawn", "Popen", "shell=True"):
            self.assertNotIn(bad, src, f"forbidden construct {bad!r} in the tool")
        # exactly one process launch in the tool, and it asks for --version only
        self.assertEqual(src.count("sp.run("), 1)
        self.assertIn('sp.run([cmd, "--version"]', src)


if __name__ == "__main__":
    unittest.main(verbosity=1)
