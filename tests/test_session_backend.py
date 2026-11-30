#!/usr/bin/env python3
"""Offline tests for audit/omarchy-studio-session (Paused Background Apps backend).

Every test runs in a scratch HOME with scratch XDG dirs. No real systemd unit is
ever frozen, thawed or stopped: in-process tests inject a FakeRunner, and
subprocess tests point OMARCHY_STUDIO_SESSION_SYSTEMCTL at a fake systemctl
that edits a JSON file, with a guard `systemctl` first on PATH that records
any call and fails, so a forgotten override cannot reach the real user manager.
/proc and the cgroup tree are synthetic too (OMARCHY_STUDIO_SESSION_PROC,
OMARCHY_STUDIO_SESSION_CGROUP_ROOT).
"""
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPT = os.path.join(REPO, "audit", "omarchy-studio-session")
UBASE = "/user.slice/user-1000.slice/user@1000.service"


def load_module():
    loader = SourceFileLoader("omarchy_studio_session", SCRIPT)
    spec = importlib.util.spec_from_loader("omarchy_studio_session", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


MOD = load_module()


def strict_json_loads(text):
    def _reject_constant(val):
        raise ValueError(f"Non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject_constant)


def unit(active="active", freezer="running", cg=None, desc="", load="loaded"):
    return {"LoadState": load, "ActiveState": active, "FreezerState": freezer,
            "ControlGroup": cg or "", "Description": desc}


class FakeRunner:
    """In-memory systemd user manager. Records every call."""

    def __init__(self, units, fail_freeze=(), fail_thaw=()):
        self.units = units
        self.calls = []
        self.fail_freeze = set(fail_freeze)
        self.fail_thaw = set(fail_thaw)

    def run(self, args):
        self.calls.append(list(args))
        verb = args[0]
        name = args[-1]
        u = self.units.get(name)
        if verb == "show":
            if u is None:
                return 0, "LoadState=not-found\nActiveState=inactive\nFreezerState=running\nControlGroup=\nDescription=\n", ""
            return 0, "".join(f"{k}={v}\n" for k, v in u.items()), ""
        if verb == "freeze":
            if name in self.fail_freeze or u is None:
                return 1, "", "Failed to freeze unit: synthetic failure"
            u["FreezerState"] = "frozen"
            return 0, "", ""
        if verb == "thaw":
            if name in self.fail_thaw or u is None:
                return 1, "", "Failed to thaw unit: synthetic failure"
            u["FreezerState"] = "running"
            return 0, "", ""
        return 1, "", f"unexpected verb {verb}"

    def verbs(self, verb):
        return [c[-1] for c in self.calls if c[0] == verb]


FAKE_SYSTEMCTL = r'''#!{python}
import json, os, sys
db = os.environ["FAKE_SYSTEMCTL_DB"]
with open(os.environ["FAKE_SYSTEMCTL_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
args = sys.argv[1:]
if not args or args[0] != "--user":
    print("fake systemctl: refusing a non --user call", file=sys.stderr); sys.exit(97)
args = args[1:]
data = json.load(open(db))
verb, name = args[0], args[-1]
u = data["units"].get(name)
if verb == "show":
    if u is None:
        print("LoadState=not-found\nActiveState=inactive\nFreezerState=running\nControlGroup=\nDescription=")
    else:
        for k, v in u.items(): print(f"{k}={v}")
    sys.exit(0)
if verb in ("freeze", "thaw"):
    if u is None or name in data.get("fail_" + verb, []):
        print(f"Failed to {verb} unit {name}: synthetic", file=sys.stderr); sys.exit(1)
    u["FreezerState"] = "frozen" if verb == "freeze" else "running"
    json.dump(data, open(db, "w"))
    sys.exit(0)
print("fake systemctl: unexpected verb " + verb, file=sys.stderr); sys.exit(98)
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-session-test-")
        self.home = os.path.join(self.tmp, "home")
        self.guard = os.path.join(self.tmp, "guard")
        self.proc = os.path.join(self.tmp, "proc")
        self.cgroot = os.path.join(self.tmp, "cgroup")
        for d in (self.home, self.guard, self.proc, self.cgroot):
            os.makedirs(d)
        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()
        # Guard stubs: the real systemctl and anything audio or privileged must never run.
        for tool in ("systemctl", "pw-play", "pw-cat", "pw-record", "pw-metadata", "wpctl", "pactl",
                     "kill", "pkill", "taskset", "chrt", "adi2", "sudo", "stress-ng"):
            p = os.path.join(self.guard, tool)
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 99\n')
            os.chmod(p, 0o755)
        self.cfg = os.path.join(self.home, ".config")
        self.state_home = os.path.join(self.home, ".local", "state")
        self.env = {
            "HOME": self.home,
            "XDG_CONFIG_HOME": self.cfg,
            "XDG_STATE_HOME": self.state_home,
            "OMARCHY_STUDIO_SESSION_PROC": self.proc,
            "OMARCHY_STUDIO_SESSION_CGROUP_ROOT": self.cgroot,
            "PATH": f"{self.guard}:{os.path.dirname(sys.executable)}:/usr/bin:/bin",
        }
        self.state_path = os.path.join(self.state_home, "omarchy-studio", "session.state.json")
        self.wl_path = os.path.join(self.cfg, "omarchy-studio", "session-whitelist.json")
        self.park_path = os.path.join(self.cfg, "omarchy-studio", "session-park.list")
        self.set_self_cgroup(UBASE + "/app.slice/test-runner.service")
        self.set_boot("boot-a")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # synthetic /proc and cgroup tree
    def set_self_cgroup(self, cg):
        os.makedirs(os.path.join(self.proc, "self"), exist_ok=True)
        with open(os.path.join(self.proc, "self", "cgroup"), "w") as f:
            f.write(f"0::{cg}\n")

    def set_boot(self, boot):
        d = os.path.join(self.proc, "sys", "kernel", "random")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "boot_id"), "w") as f:
            f.write(boot + "\n")

    def add_proc(self, cg, pid, comm, argv0=None):
        d = os.path.join(self.cgroot, cg.lstrip("/"))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "cgroup.procs"), "a") as f:
            f.write(f"{pid}\n")
        pd = os.path.join(self.proc, str(pid))
        os.makedirs(pd, exist_ok=True)
        with open(os.path.join(pd, "comm"), "w") as f:
            f.write(comm + "\n")
        with open(os.path.join(pd, "cmdline"), "wb") as f:
            f.write((argv0 or f"/usr/bin/{comm}").encode() + b"\0--flag\0")

    def write_park(self, *units):
        os.makedirs(os.path.dirname(self.park_path), exist_ok=True)
        with open(self.park_path, "w") as f:
            f.write("# opt-in list\n" + "".join(u + "\n" for u in units))

    def files(self):
        out = []
        for root, _d, fs in os.walk(self.home):
            out.extend(os.path.relpath(os.path.join(root, x), self.home) for x in fs)
        return sorted(out)

    def state(self):
        with open(self.state_path) as f:
            return strict_json_loads(f.read())

    def run_mod(self, runner, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = MOD.main(list(argv), runner=runner, env=dict(self.env), out=out, err=err)
        return rc, out.getvalue(), err.getvalue()

    def run_json(self, runner, *argv):
        rc, out, err = self.run_mod(runner, "--json", *argv)
        return rc, strict_json_loads(out), err

    def assert_guard_unused(self):
        with open(self.called) as f:
            self.assertEqual(f.read().strip(), "", "a guarded tool (real systemctl, audio, sudo) was called")


def standard_units():
    return {
        "sync-a.service": unit(cg=UBASE + "/app.slice/sync-a.service", desc="Synthetic sync A"),
        "indexer-b.service": unit(cg=UBASE + "/app.slice/indexer-b.service"),
        "app-chat-c.scope": unit(cg=UBASE + "/app.slice/app-chat-c.scope"),
        "pipewire.service": unit(cg=UBASE + "/session.slice/pipewire.service"),
        "wireplumber.service": unit(cg=UBASE + "/session.slice/wireplumber.service"),
        "pipewire-pulse.service": unit(cg=UBASE + "/session.slice/pipewire-pulse.service"),
        "omarchy-audio-watch.service": unit(cg=UBASE + "/app.slice/omarchy-audio-watch.service"),
        "pw-err-watch.service": unit(cg=UBASE + "/app.slice/pw-err-watch.service"),
        "agent-relay.service": unit(cg=UBASE + "/app.slice/agent-relay.service"),
        "test-runner.service": unit(cg=UBASE + "/app.slice/test-runner.service"),
        "app-term-d.scope": unit(cg=UBASE + "/app.slice/app-term-d.scope"),
        "stopped-e.service": unit(active="inactive", cg=UBASE + "/app.slice/stopped-e.service"),
    }


class CliUsageTests(Base):
    def test_help_exit0_no_files_no_systemctl(self):
        for argv in (["--help"], ["-h"], ["on", "--help"], ["whitelist", "add", "x", "-h"], ["--json", "--help"]):
            r = FakeRunner(standard_units())
            rc, out, err = self.run_mod(r, *argv)
            self.assertEqual(rc, 0, argv)
            self.assertIn("usage: omarchy-studio-session", out)
            self.assertIn("whitelist add <id>", out)
            self.assertEqual(r.calls, [], argv)
        self.assertEqual(self.files(), [])

    def test_unknown_flags_and_bad_usage_exit2_change_nothing(self):
        self.write_park("sync-a.service")
        cases = (["--no-such-flag"], ["status", "--bogus"], ["on", "--force"], ["frobnicate"], [],
                 ["unpause"], ["unpause", "a", "b"], ["whitelist"], ["whitelist", "nuke"],
                 ["whitelist", "add"], ["whitelist", "list", "extra"], ["status", "extra"],
                 ["on", "extra"], ["unpause", "bad/name"], ["unpause", "x.slice"],
                 ["whitelist", "add", "bad name"], ["unpause", "--", "-x.service"])
        for argv in cases:
            r = FakeRunner(standard_units())
            rc, out, err = self.run_mod(r, *argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn("usage:", err, argv)
            self.assertNotIn("freeze", [c[0] for c in r.calls], argv)
            self.assertNotIn("thaw", [c[0] for c in r.calls], argv)
        self.assertEqual(self.files(), [".config/omarchy-studio/session-park.list"])

    def test_json_before_or_after_subcommand_and_strict(self):
        self.write_park("sync-a.service")
        for argv in (["--json", "status"], ["status", "--json"]):
            rc, out, _ = self.run_mod(FakeRunner(standard_units()), *argv)
            self.assertEqual(rc, 0)
            data = strict_json_loads(out)
            self.assertEqual(data["schema"], "omarchy-studio.session.v1")
            self.assertEqual(data["command"], "status")
            for key in ("state", "paused", "whitelisted", "candidates"):
                self.assertIn(key, data)
            self.assertNotIn("NaN", out)
            self.assertNotIn("Infinity", out)

    def test_every_json_dumps_is_strict(self):
        with open(SCRIPT) as f:
            src = f.read()
        dumps = re.findall(r"json\.dumps?\([^\n]*", src)
        self.assertGreaterEqual(len(dumps), 3)
        for line in dumps:
            self.assertIn("allow_nan=False", line, line)

    def test_id_without_suffix_means_service(self):
        self.assertEqual(MOD.normalize_id("sync-a"), "sync-a.service")
        self.assertEqual(MOD.normalize_id("app-x.scope"), "app-x.scope")
        for bad in ("-x", "", "a b", "../x", "x.target", "x.socket"):
            with self.assertRaises(MOD.UsageError):
                MOD.normalize_id(bad)


class StatusTests(Base):
    def test_status_lists_paused_whitelisted_candidates(self):
        self.write_park("sync-a.service", "indexer-b", "pipewire.service", "stopped-e.service", "missing-f.service")
        r = FakeRunner(standard_units())
        self.assertEqual(self.run_json(r, "whitelist", "add", "indexer-b.service")[0], 0)
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertEqual(res["paused"], ["sync-a.service"])
        rc, st, _ = self.run_json(r, "status")
        self.assertEqual(rc, 0)
        self.assertEqual(st["state"], "on")
        self.assertEqual([p["id"] for p in st["paused"]], ["sync-a.service"])
        self.assertEqual(st["paused"][0]["freezer_state"], "frozen")
        self.assertEqual(st["paused"][0]["label"], "Synthetic sync A")
        self.assertEqual([w["id"] for w in st["whitelisted"]], ["indexer-b.service"])
        reasons = {c["id"]: (c["eligible"], c["reason"]) for c in st["candidates"]}
        self.assertEqual(reasons["sync-a.service"], (False, "already paused"))
        self.assertEqual(reasons["indexer-b.service"], (False, "whitelisted"))
        self.assertFalse(reasons["pipewire.service"][0])
        self.assertIn("protected", reasons["pipewire.service"][1])
        self.assertIn("not running", reasons["stopped-e.service"][1])
        self.assertEqual(reasons["missing-f.service"], (False, "unit not found"))
        # text form names the same three sections
        rc, out, _ = self.run_mod(r, "status")
        self.assertEqual(rc, 0)
        self.assertIn("paused (1):", out)
        self.assertIn("whitelisted, never paused (1):", out)
        self.assertIn("candidates (5):", out)

    def test_status_off_without_files_writes_nothing(self):
        r = FakeRunner(standard_units())
        rc, st, _ = self.run_json(r, "status")
        self.assertEqual((rc, st["state"], st["paused"], st["candidates"]), (0, "off", [], []))
        self.assertEqual(self.files(), [])


class PauseResumeTests(Base):
    def test_on_freezes_only_eligible_and_records_state(self):
        self.write_park("sync-a.service", "app-chat-c.scope", "stopped-e.service")
        r = FakeRunner(standard_units())
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertTrue(res["ok"])
        self.assertEqual(sorted(res["paused"]), ["app-chat-c.scope", "sync-a.service"])
        self.assertEqual(sorted(r.verbs("freeze")), ["app-chat-c.scope", "sync-a.service"])
        self.assertEqual(r.units["sync-a.service"]["FreezerState"], "frozen")
        self.assertEqual(r.units["stopped-e.service"]["FreezerState"], "running")
        st = self.state()
        self.assertEqual(st["schema"], "omarchy-studio.session-state.v1")
        self.assertEqual(st["boot_id"], "boot-a")
        self.assertEqual(sorted(e["id"] for e in st["paused"]), ["app-chat-c.scope", "sync-a.service"])
        self.assertTrue(all(e["method"] == "freeze" for e in st["paused"]))

    def test_on_dry_run_changes_nothing(self):
        self.write_park("sync-a.service")
        r = FakeRunner(standard_units())
        rc, res, _ = self.run_json(r, "on", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["paused"], ["sync-a.service"])
        self.assertEqual(r.verbs("freeze"), [])
        self.assertEqual(r.units["sync-a.service"]["FreezerState"], "running")
        self.assertFalse(os.path.exists(self.state_path))
        rc, out, _ = self.run_mod(r, "--dry-run", "on")
        self.assertIn("would pause sync-a.service", out)

    def test_on_twice_keeps_first_record(self):
        self.write_park("sync-a.service")
        r = FakeRunner(standard_units())
        self.assertEqual(self.run_json(r, "on")[0], 0)
        first = self.state()
        with open(self.park_path, "a") as f:
            f.write("indexer-b.service\n")
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertEqual(res["paused"], ["indexer-b.service"])
        self.assertEqual(r.verbs("freeze"), ["sync-a.service", "indexer-b.service"])
        st = self.state()
        self.assertEqual(st["since"], first["since"])
        self.assertEqual([e["id"] for e in st["paused"]], ["sync-a.service", "indexer-b.service"])

    def test_off_thaws_only_recorded_and_removes_state(self):
        self.write_park("sync-a.service")
        units = standard_units()
        units["indexer-b.service"]["FreezerState"] = "frozen"  # frozen by someone else
        r = FakeRunner(units)
        self.run_json(r, "on")
        rc, res, _ = self.run_json(r, "off", "--dry-run")
        self.assertEqual((rc, res["unpaused"]), (0, ["sync-a.service"]))
        self.assertEqual(r.verbs("thaw"), [])
        self.assertTrue(os.path.exists(self.state_path))
        rc, res, _ = self.run_json(r, "off")
        self.assertEqual(rc, 0)
        self.assertEqual(res["unpaused"], ["sync-a.service"])
        self.assertEqual(r.verbs("thaw"), ["sync-a.service"])
        self.assertEqual(r.units["sync-a.service"]["FreezerState"], "running")
        self.assertEqual(r.units["indexer-b.service"]["FreezerState"], "frozen")
        self.assertFalse(os.path.exists(self.state_path))
        rc, res, _ = self.run_json(r, "off")
        self.assertEqual(rc, 0)
        self.assertEqual(res["skipped"], [{"id": None, "reason": "no session is on"}])

    def test_unpause_one_item_updates_state(self):
        self.write_park("sync-a.service", "app-chat-c.scope")
        r = FakeRunner(standard_units())
        self.run_json(r, "on")
        rc, res, _ = self.run_json(r, "unpause", "sync-a", "--dry-run")
        self.assertEqual((rc, res["unpaused"]), (0, ["sync-a.service"]))
        self.assertEqual(r.verbs("thaw"), [])
        rc, res, _ = self.run_json(r, "unpause", "sync-a")
        self.assertEqual(rc, 0)
        self.assertEqual(res["unpaused"], ["sync-a.service"])
        self.assertEqual(r.verbs("thaw"), ["sync-a.service"])
        self.assertEqual(r.units["sync-a.service"]["FreezerState"], "running")
        self.assertEqual(r.units["app-chat-c.scope"]["FreezerState"], "frozen")
        self.assertEqual([e["id"] for e in self.state()["paused"]], ["app-chat-c.scope"])

    def test_unpause_never_thaws_what_it_did_not_pause(self):
        units = standard_units()
        units["indexer-b.service"]["FreezerState"] = "frozen"
        r = FakeRunner(units)
        rc, res, _ = self.run_json(r, "unpause", "indexer-b.service")
        self.assertEqual(rc, 0)
        self.assertEqual(res["skipped"], [{"id": "indexer-b.service", "reason": "not paused by this tool"}])
        self.assertEqual(r.verbs("thaw"), [])
        self.assertEqual(r.units["indexer-b.service"]["FreezerState"], "frozen")

    def test_failed_thaw_keeps_entry_exits1_and_retry_works(self):
        self.write_park("sync-a.service", "app-chat-c.scope")
        r = FakeRunner(standard_units(), fail_thaw={"sync-a.service"})
        self.run_json(r, "on")
        rc, res, err = self.run_json(r, "off")
        self.assertEqual(rc, 1)
        self.assertFalse(res["ok"])
        self.assertEqual([f["id"] for f in res["failed"]], ["sync-a.service"])
        self.assertEqual(res["unpaused"], ["app-chat-c.scope"])
        self.assertIn("failed sync-a.service", err)
        self.assertEqual([e["id"] for e in self.state()["paused"]], ["sync-a.service"])
        r.fail_thaw.clear()
        rc, res, _ = self.run_json(r, "off")
        self.assertEqual((rc, res["unpaused"]), (0, ["sync-a.service"]))
        self.assertFalse(os.path.exists(self.state_path))

    def test_failed_freeze_is_not_recorded_and_exits1(self):
        self.write_park("sync-a.service", "app-chat-c.scope")
        r = FakeRunner(standard_units(), fail_freeze={"sync-a.service"})
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 1)
        self.assertEqual([f["id"] for f in res["failed"]], ["sync-a.service"])
        self.assertEqual(res["paused"], ["app-chat-c.scope"])
        self.assertEqual([e["id"] for e in self.state()["paused"]], ["app-chat-c.scope"])

    def test_freeze_timeout_or_unknown_state_keeps_entry_so_off_can_thaw(self):
        """A freeze that timed out may still complete: the record stays and off thaws it."""
        self.write_park("sync-a.service")

        class SlowFreeze(FakeRunner):
            def run(self, args):
                if args[0] == "freeze":
                    self.calls.append(list(args))
                    self.units[args[-1]]["FreezerState"] = "freezing"
                    return 124, "", "systemctl: timed out"
                return super().run(args)

        r = SlowFreeze(standard_units())
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 1)
        self.assertEqual([f["id"] for f in res["failed"]], ["sync-a.service"])
        self.assertIn("kept in state", res["failed"][0]["error"])
        self.assertEqual([e["id"] for e in self.state()["paused"]], ["sync-a.service"])
        rc, res, _ = self.run_json(r, "off")
        self.assertEqual((rc, res["unpaused"]), (0, ["sync-a.service"]))
        self.assertEqual(r.verbs("thaw"), ["sync-a.service"])
        self.assertEqual(r.units["sync-a.service"]["FreezerState"], "running")
        self.assertFalse(os.path.exists(self.state_path))

    def test_thaw_of_stopped_unit_drops_entry(self):
        self.write_park("sync-a.service")
        r = FakeRunner(standard_units())
        self.run_json(r, "on")
        del r.units["sync-a.service"]  # unit went away while paused
        rc, res, _ = self.run_json(r, "off")
        self.assertEqual(rc, 0)
        self.assertEqual(res["unpaused"], ["sync-a.service"])
        self.assertIn("nothing left to resume", res["skipped"][0]["reason"])
        self.assertFalse(os.path.exists(self.state_path))

    def test_stale_session_after_reboot_drops_without_thaw(self):
        self.write_park("sync-a.service")
        r = FakeRunner(standard_units())
        self.run_json(r, "on")
        self.set_boot("boot-b")
        rc, st, _ = self.run_json(r, "status")
        self.assertEqual(st["state"], "stale")
        rc, res, _ = self.run_json(r, "off")
        self.assertEqual(rc, 0)
        self.assertEqual(res["unpaused"], ["sync-a.service"])
        self.assertEqual(r.verbs("thaw"), [])
        self.assertFalse(os.path.exists(self.state_path))


class ProtectionTests(Base):
    def test_protected_units_never_frozen_even_if_listed_or_whitelisted_or_explicit(self):
        units = standard_units()
        self.add_proc(UBASE + "/app.slice/app-term-d.scope", 4242, "claude")
        self.write_park("pipewire.service", "wireplumber.service", "pipewire-pulse.service",
                        "omarchy-audio-watch.service", "pw-err-watch.service", "agent-relay.service",
                        "test-runner.service", "app-term-d.scope")
        r = FakeRunner(units)
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertEqual(res["paused"], [])
        self.assertEqual(r.verbs("freeze"), [])
        reasons = {s["id"]: s["reason"] for s in res["skipped"]}
        self.assertIn("protected unit", reasons["pipewire.service"])
        self.assertIn("protected unit", reasons["wireplumber.service"])
        self.assertIn("protected unit", reasons["pipewire-pulse.service"])
        self.assertIn("protected unit", reasons["omarchy-audio-watch.service"])
        self.assertIn("protected unit", reasons["pw-err-watch.service"])
        self.assertIn("protected unit", reasons["agent-relay.service"])
        self.assertEqual(reasons["test-runner.service"], "this session's own unit")
        self.assertEqual(reasons["app-term-d.scope"], "runs a protected process (claude)")
        for u in units.values():
            self.assertEqual(u["FreezerState"], "running")
        # whitelisting a protected unit does not make it pausable, and unpause of it is a no op
        self.run_json(r, "whitelist", "add", "pipewire.service")
        self.assertEqual(self.run_json(r, "unpause", "pipewire.service")[0], 0)
        self.assertEqual(r.verbs("freeze") + r.verbs("thaw"), [])

    def test_own_parent_cgroup_and_sound_server_process_protect(self):
        units = standard_units()
        units["host-g.service"] = unit(cg=UBASE + "/app.slice/host-g.service")
        units["mixer-h.service"] = unit(cg=UBASE + "/app.slice/mixer-h.service")
        self.set_self_cgroup(UBASE + "/app.slice/host-g.service/child/leaf")
        self.add_proc(UBASE + "/app.slice/mixer-h.service/sub", 777, "x", argv0="/usr/bin/wireplumber")
        self.write_park("host-g.service", "mixer-h.service", "sync-a.service")
        r = FakeRunner(units)
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertEqual(r.verbs("freeze"), ["sync-a.service"])
        reasons = {s["id"]: s["reason"] for s in res["skipped"]}
        self.assertEqual(reasons["host-g.service"], "this session's own unit")
        self.assertEqual(reasons["mixer-h.service"], "runs a protected process (wireplumber)")

    def test_agent_word_in_cmdline_terminal_hosts_and_desktop_plumbing_protect(self):
        units = standard_units()
        for name in ("app-desk-i.scope", "app-term-j.scope", "app-mux-k.service", "plain-l.service"):
            units[name] = unit(cg=f"{UBASE}/app.slice/{name}")
        units["input-fcitx5.service"] = unit(cg=UBASE + "/app.slice/input-fcitx5.service")
        units["dconf.service"] = unit(cg=UBASE + "/app.slice/dconf.service")
        units["usb-audio-reconnect.service"] = unit(cg=UBASE + "/app.slice/usb-audio-reconnect.service")
        # a desktop agent app: binary name says nothing, its data dir names the agent
        self.add_proc(UBASE + "/app.slice/app-desk-i.scope", 501, "DeskApp",
                      argv0="/opt/deskapp/DeskApp\0--user-data-dir=/var/tmp/u/.config/Codex")
        self.add_proc(UBASE + "/app.slice/app-term-j.scope", 502, "ghostty")
        self.add_proc(UBASE + "/app.slice/app-mux-k.service", 503, "tmux: server")
        # word match only: "geminids" or "claudette" must not count as an agent
        self.add_proc(UBASE + "/app.slice/plain-l.service", 504, "viewer", argv0="/usr/bin/viewer\0geminids-claudette.png")
        self.write_park("app-desk-i.scope", "app-term-j.scope", "app-mux-k.service", "plain-l.service",
                        "input-fcitx5.service", "dconf.service", "usb-audio-reconnect.service")
        r = FakeRunner(units)
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertEqual(r.verbs("freeze"), ["plain-l.service"])
        reasons = {s["id"]: s["reason"] for s in res["skipped"]}
        self.assertEqual(reasons["app-desk-i.scope"], "runs a protected process (codex)")
        self.assertEqual(reasons["app-term-j.scope"], "runs a protected process (ghostty)")
        self.assertEqual(reasons["app-mux-k.service"], "runs a protected process (tmux: server)")
        self.assertIn("protected unit", reasons["input-fcitx5.service"])
        self.assertIn("protected unit", reasons["dconf.service"])
        self.assertIn("protected unit", reasons["usb-audio-reconnect.service"])

    def test_recheck_at_apply_point(self):
        """A unit that turns protected between listing and freezing is not frozen."""
        units = standard_units()
        self.write_park("sync-a.service")
        test = self

        class Turncoat(FakeRunner):
            shows = 0

            def run(self, args):
                if args[0] == "show" and args[-1] == "sync-a.service":
                    Turncoat.shows += 1
                    if Turncoat.shows == 2:
                        test.add_proc(UBASE + "/app.slice/sync-a.service", 999, "pipewire")
                return super().run(args)

        r = Turncoat(units)
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(rc, 0)
        self.assertEqual(r.verbs("freeze"), [])
        self.assertEqual(res["skipped"][0]["reason"], "runs a protected process (pipewire)")

    def test_source_never_runs_stop_kill_or_system_scope(self):
        with open(SCRIPT) as f:
            src = f.read()
        # executable code only: from the first class on, comments dropped (docstrings above say "never sudo")
        body = src[src.index("class UsageError"):]
        code = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
        for bad in ('"stop"', '"kill"', '"restart"', "pkill", "taskset", "cpuset.cpus", "pw-metadata",
                    "set-volume", "sudo", '"--system"', "os.kill"):
            self.assertFalse(bad in code, f"forbidden in code: {bad}")
        self.assertIn('[self.systemctl, "--user", *args]', src)


class WhitelistTests(Base):
    def test_add_persists_and_unpauses_if_paused(self):
        self.write_park("sync-a.service", "app-chat-c.scope")
        r = FakeRunner(standard_units())
        self.run_json(r, "on")
        rc, res, _ = self.run_json(r, "whitelist", "add", "sync-a")
        self.assertEqual(rc, 0)
        self.assertEqual(res["unpaused"], ["sync-a.service"])
        self.assertEqual(res["whitelisted"], ["sync-a.service"])
        self.assertEqual(r.verbs("thaw"), ["sync-a.service"])
        self.assertEqual(r.units["sync-a.service"]["FreezerState"], "running")
        with open(self.wl_path) as f:
            wl = strict_json_loads(f.read())
        self.assertEqual(wl, {"schema": "omarchy-studio.session-whitelist.v1", "items": ["sync-a.service"]})
        self.assertEqual([e["id"] for e in self.state()["paused"]], ["app-chat-c.scope"])
        # next on never pauses it again
        rc, res, _ = self.run_json(r, "on")
        self.assertEqual(res["paused"], [])
        self.assertIn({"id": "sync-a.service", "reason": "whitelisted"}, res["skipped"])
        self.assertEqual(r.verbs("freeze").count("sync-a.service"), 1)

    def test_add_not_paused_list_remove(self):
        r = FakeRunner(standard_units())
        rc, res, _ = self.run_json(r, "whitelist", "add", "indexer-b.service")
        self.assertEqual((rc, res["unpaused"], res["whitelisted"]), (0, [], ["indexer-b.service"]))
        self.run_json(r, "whitelist", "add", "app-chat-c.scope")
        self.run_json(r, "whitelist", "add", "indexer-b.service")  # idempotent
        rc, res, _ = self.run_json(r, "whitelist", "list")
        self.assertEqual(res["whitelisted"], ["app-chat-c.scope", "indexer-b.service"])
        rc, res, _ = self.run_json(r, "whitelist", "remove", "indexer-b")
        self.assertEqual((rc, res["whitelisted"]), (0, ["app-chat-c.scope"]))
        with open(self.wl_path) as f:
            self.assertEqual(strict_json_loads(f.read())["items"], ["app-chat-c.scope"])
        rc, res, _ = self.run_json(r, "whitelist", "remove", "indexer-b")
        self.assertEqual(res["skipped"], [{"id": "indexer-b.service", "reason": "not whitelisted"}])
        self.assertEqual(r.verbs("thaw") + r.verbs("freeze"), [])

    def test_dry_run_add_writes_nothing_and_does_not_thaw(self):
        self.write_park("sync-a.service")
        r = FakeRunner(standard_units())
        self.run_json(r, "on")
        rc, res, _ = self.run_json(r, "whitelist", "add", "sync-a.service", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(res["unpaused"], ["sync-a.service"])
        self.assertFalse(os.path.exists(self.wl_path))
        self.assertEqual(r.verbs("thaw"), [])
        self.assertEqual([e["id"] for e in self.state()["paused"]], ["sync-a.service"])

    def test_corrupt_whitelist_exits1_and_is_not_overwritten(self):
        os.makedirs(os.path.dirname(self.wl_path))
        with open(self.wl_path, "w") as f:
            f.write("{not json")
        r = FakeRunner(standard_units())
        rc, out, err = self.run_mod(r, "whitelist", "add", "sync-a.service")
        self.assertEqual(rc, 1)
        self.assertIn("not valid JSON", err)
        with open(self.wl_path) as f:
            self.assertEqual(f.read(), "{not json")
        rc, out, err = self.run_mod(r, "--json", "status")
        self.assertEqual(rc, 1)
        self.assertFalse(strict_json_loads(out)["ok"])


class SubprocessCliTests(Base):
    """The real script, run as a user would, against a fake systemctl."""

    def setUp(self):
        super().setUp()
        self.db = os.path.join(self.tmp, "units.json")
        self.log = os.path.join(self.tmp, "systemctl.log")
        open(self.log, "w").close()
        with open(self.db, "w") as f:
            json.dump({"units": standard_units()}, f)
        self.fake = os.path.join(self.tmp, "fakebin", "fake-systemctl")
        os.makedirs(os.path.dirname(self.fake))
        with open(self.fake, "w") as f:
            f.write(FAKE_SYSTEMCTL.replace("{python}", sys.executable))
        os.chmod(self.fake, 0o755)
        self.env.update({"OMARCHY_STUDIO_SESSION_SYSTEMCTL": self.fake,
                         "FAKE_SYSTEMCTL_DB": self.db, "FAKE_SYSTEMCTL_LOG": self.log})

    def cli(self, *args):
        return sp.run([sys.executable, "-I", SCRIPT, *args], env=self.env, capture_output=True, text=True, timeout=30)

    def units(self):
        with open(self.db) as f:
            return json.load(f)["units"]

    def test_full_cycle_via_cli(self):
        self.write_park("sync-a.service", "pipewire.service", "app-chat-c.scope")
        p = self.cli("--help")
        self.assertEqual(p.returncode, 0)
        self.assertIn("usage:", p.stdout)
        self.assertEqual(self.cli("--no-such-flag").returncode, 2)
        p = self.cli("on", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        res = strict_json_loads(p.stdout)
        self.assertEqual(sorted(res["paused"]), ["app-chat-c.scope", "sync-a.service"])
        u = self.units()
        self.assertEqual(u["sync-a.service"]["FreezerState"], "frozen")
        self.assertEqual(u["pipewire.service"]["FreezerState"], "running")
        p = self.cli("--json", "whitelist", "add", "sync-a.service")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(strict_json_loads(p.stdout)["unpaused"], ["sync-a.service"])
        self.assertEqual(self.units()["sync-a.service"]["FreezerState"], "running")
        self.assertTrue(os.path.exists(self.wl_path))
        p = self.cli("status")
        self.assertEqual(p.returncode, 0)
        self.assertIn("paused (1):", p.stdout)
        self.assertIn("app-chat-c.scope", p.stdout)
        p = self.cli("unpause", "app-chat-c.scope")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("unpause app-chat-c.scope", p.stdout)
        p = self.cli("off")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(self.state_path))
        self.assertTrue(all(x["FreezerState"] == "running" for x in self.units().values()))
        with open(self.log) as f:
            log = f.read().splitlines()
        self.assertTrue(log)
        self.assertTrue(all(l.startswith("--user ") for l in log))
        frozen = [l for l in log if l.startswith("--user freeze")]
        self.assertEqual(sorted(frozen), ["--user freeze -- app-chat-c.scope", "--user freeze -- sync-a.service"])
        self.assertFalse(any("pipewire" in l and ("freeze" in l or "thaw" in l) for l in log))
        self.assert_guard_unused()

    def test_default_runner_without_override_hits_guard_not_real_systemd(self):
        """Proves the isolation: with no override, `systemctl` resolves to the guard stub."""
        del self.env["OMARCHY_STUDIO_SESSION_SYSTEMCTL"]
        self.write_park("sync-a.service")
        p = self.cli("--json", "on", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        res = strict_json_loads(p.stdout)
        self.assertEqual(res["paused"], [])
        self.assertEqual(res["skipped"], [{"id": "sync-a.service", "reason": "unit not found"}])
        with open(self.called) as f:
            self.assertIn("systemctl --user show", f.read())
        self.assertFalse(os.path.exists(self.state_path))


if __name__ == "__main__":
    unittest.main(verbosity=1)
