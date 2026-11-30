#!/usr/bin/env python3
"""Offline tests for audit/plugin-compat-db.

Every run uses a scratch HOME and XDG_DATA_HOME and synthetic plugin IDs and
fixture directories only. Guard stubs for Wine, audio and device tools sit first
on PATH; the tests fail if any of them was called.
"""
import html.parser
import json
import os
import shutil
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TOOL = os.path.join(REPO, "audit", "plugin-compat-db")
INVENTORY = os.path.join(REPO, "audit", "plugin-inventory")

GUARDED = ("wine", "wine64", "wineserver", "yabridge-host.exe", "yabridge-host-32.exe",
           "yabridgectl", "pw-play", "pw-cat", "pw-record", "pw-metadata", "adi2", "sudo", "stress-ng")


def strict_loads(text):
    def _reject(val):
        raise ValueError(f"non-RFC-8259 JSON constant: {val}")
    return json.loads(text, parse_constant=_reject)


def synthetic_inventory(native=3, bridged=2):
    return {
        "schema": "omarchy-studio.plugin-inventory.v1",
        "tool": "audit/plugin-inventory",
        "read_only": True,
        "totals": {"native": native, "bridged": bridged, "all": native + bridged},
        "native": {"total": native, "by_format": {"lv2": native, "clap": 0, "vst3": 0, "vst2": 0}},
        "yabridge": {"available": bridged > 0, "status": "ok", "total": bridged},
        "warnings": [],
    }


class _Strict(html.parser.HTMLParser):
    VOID = {"meta", "br", "hr", "img", "link", "input"}

    def __init__(self):
        super().__init__()
        self.stack, self.tags, self.attrs, self.errors = [], [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.extend(attrs)
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unbalanced </{tag}> (open: {self.stack[-1:]})")
        else:
            self.stack.pop()


class PluginCompatDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ad-plugin-compat-test-")
        self.home = os.path.join(self.tmp, "home")
        self.xdg = os.path.join(self.tmp, "xdg-data")
        self.guard = os.path.join(self.tmp, "guard")
        os.makedirs(self.home)
        os.makedirs(self.guard)
        self.called = os.path.join(self.guard, "called")
        open(self.called, "w").close()
        for tool in GUARDED:
            p = os.path.join(self.guard, tool)
            with open(p, "w") as fh:
                fh.write(f'#!/bin/sh\necho "{tool} $*" >>"{self.called}"\nexit 99\n')
            os.chmod(p, 0o755)
        self.env = {
            "PATH": f"{self.guard}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": self.home,
            "XDG_DATA_HOME": self.xdg,
            "LANG": "C.UTF-8",
        }
        self.db = os.path.join(self.xdg, "omarchy-studio", "plugin-compat.db")

    def tearDown(self):
        with open(self.called) as fh:
            calls = fh.read()
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(calls, "", f"guarded tools were called: {calls!r}")

    def run_tool(self, *args, env=None, stdin=None):
        return sp.run([sys.executable, "-I", TOOL, *args], capture_output=True, text=True,
                      env=env or self.env, input=stdin, timeout=60)

    def ok(self, *args, **kw):
        r = self.run_tool(*args, **kw)
        self.assertEqual(r.returncode, 0, f"{args}: rc={r.returncode} stderr={r.stderr}")
        return r

    def js(self, *args, **kw):
        r = self.ok("--json", *args, **kw)
        d = strict_loads(r.stdout)
        self.assertEqual(d["schema"], "omarchy-studio.plugin-compat-db.v1")
        return d

    def import_synthetic(self, native=3, bridged=2):
        p = os.path.join(self.tmp, "inv.json")
        with open(p, "w") as fh:
            json.dump(synthetic_inventory(native, bridged), fh)
        return self.js("import-inventory", "--file", p)

    # ------------------------------------------------------------ CLI surface

    def test_help_exits_zero_and_touches_nothing(self):
        for args in (("--help",), ("-h",), ("record", "--help"), ("diff", "-h"), ("--bogus", "--help")):
            r = self.run_tool(*args)
            self.assertEqual(r.returncode, 0, args)
            self.assertIn("usage: plugin-compat-db", r.stdout)
        self.assertFalse(os.path.exists(self.xdg), "help created data files")

    def test_usage_errors_exit_2(self):
        cases = [
            (), ("--no-such-flag",), ("grade", "--no-such-flag"), ("frobnicate",),
            ("init", "extra"), ("--db",), ("--db", ""),
            ("record",), ("record", "--plugin", "p1", "--runtime", "1.0"),
            ("record", "--plugin", "p1", "--runtime", "1.0", "--grade", "blue"),
            ("record", "--plugin", "p1", "--runtime", "1.0", "--grade"),
            ("record", "--plugin", "", "--runtime", "1.0", "--grade", "red"),
            ("record", "--plugin", "p1", "--runtime", "bad version", "--grade", "red"),
            ("record", "--plugin", "p1", "--runtime", "1.0", "--grade", "red", "--license", "a b"),
            ("record", "--plugin", "p1", "--runtime", "1.0", "--grade", "red", "--grade", "green"),
            ("record", "--plugin", "p\x01", "--runtime", "1.0", "--grade", "red"),
            ("diff",), ("diff", "1.0"), ("diff", "1.0", "2.0", "3.0"),
            ("export-html",), ("export-html", "--out"), ("import-inventory", "--file"),
            ("grade", "--loads"),
        ]
        for args in cases:
            r = self.run_tool(*args)
            self.assertEqual(r.returncode, 2, f"{args}: rc={r.returncode} out={r.stdout} err={r.stderr}")
            self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.exists(self.db), "a usage error created the database")

    def test_json_is_strict_for_every_command(self):
        self.import_synthetic()
        self.js("record", "--plugin", "synthetic-one", "--runtime", "9.0", "--grade", "green", "--loads")
        self.js("record", "--plugin", "synthetic-one", "--runtime", "10.0", "--grade", "amber")
        out = os.path.join(self.tmp, "page.html")
        for args, cmd in ((("init",), "init"), (("grade",), "grade"), (("diff", "9.0", "10.0"), "diff"),
                          (("export-html", "--out", out), "export-html")):
            d = self.js(*args)
            self.assertEqual(d["command"], cmd)
            # Round-trips with allow_nan=False (no NaN/Infinity anywhere)
            json.dumps(d, allow_nan=False)

    # ------------------------------------------------------------ init / paths

    def test_init_creates_db_at_xdg_path_and_is_idempotent(self):
        d = self.js("init")
        self.assertTrue(d["created"])
        self.assertTrue(os.path.isfile(self.db))
        d = self.js("init")
        self.assertFalse(d["created"])
        con = sqlite3.connect(self.db)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()
        self.assertTrue({"meta", "inventory_snapshots", "results"} <= tables)

    def test_default_path_falls_back_to_home_without_xdg(self):
        env = dict(self.env)
        del env["XDG_DATA_HOME"]
        self.js("init", env=env)
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".local", "share", "omarchy-studio", "plugin-compat.db")))
        self.assertFalse(os.path.exists(self.xdg))

    def test_unsupported_version_and_foreign_db_are_refused(self):
        self.js("init")
        con = sqlite3.connect(self.db)
        with con:
            con.execute("UPDATE meta SET value='99' WHERE key='db_version'")
        con.close()
        for args in (("init",), ("record", "--plugin", "p1", "--runtime", "1", "--grade", "red"),
                     ("grade",), ("diff", "1", "2")):
            r = self.run_tool(*args)
            self.assertEqual(r.returncode, 1, f"{args}: {r.stderr}")
            self.assertNotIn("Traceback", r.stderr)
            if args[0] in ("init", "record"):
                self.assertIn("version 99 is not supported", r.stderr)
            else:
                self.assertIn("unsupported version", r.stderr)
        foreign = os.path.join(self.tmp, "foreign.db")
        con = sqlite3.connect(foreign)
        with con:
            con.execute("CREATE TABLE other (x INTEGER)")
        con.close()
        r = self.run_tool("--db", foreign, "record", "--plugin", "p1", "--runtime", "1", "--grade", "red")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a plugin-compat-db database", r.stderr)
        con = sqlite3.connect(foreign)
        tables = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()
        self.assertEqual(tables, {"other"}, "wrote tables into a foreign database")

    def test_db_override(self):
        alt = os.path.join(self.tmp, "alt", "x.db")
        self.js("--db", alt, "init")
        self.assertTrue(os.path.isfile(alt))
        self.assertFalse(os.path.exists(self.db))

    def test_read_commands_never_create_db(self):
        g = self.js("grade")
        self.assertFalse(g["database_present"])
        self.assertIsNone(g["summary"]["untested"])
        d = self.js("diff", "1.0", "2.0")
        self.assertEqual(d["counts"]["regressions"], 0)
        r = self.run_tool("export-html", "--out", os.path.join(self.tmp, "x.html"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not initialized", r.stderr)
        self.assertFalse(os.path.exists(self.xdg))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "x.html")))

    def test_read_commands_open_read_only(self):
        self.js("init")
        os.chmod(self.db, 0o444)
        os.chmod(os.path.dirname(self.db), 0o555)
        try:
            with open(self.db, "rb") as fh:
                before = fh.read()
            self.js("grade")
            self.js("diff", "1", "2")
            with open(self.db, "rb") as fh:
                self.assertEqual(fh.read(), before)
            self.assertEqual(sorted(os.listdir(os.path.dirname(self.db))), ["plugin-compat.db"])
        finally:
            os.chmod(os.path.dirname(self.db), 0o755)
            os.chmod(self.db, 0o644)

    # ------------------------------------------------------------ import-inventory

    def test_import_real_plugin_inventory_output(self):
        """Feed the sibling tool's real --json output (synthetic fixture dirs) in, file and stdin."""
        fx = os.path.join(self.tmp, "fixtures")
        lv2 = os.path.join(fx, "lv2")
        clap = os.path.join(fx, "clap")
        for i in range(3):
            os.makedirs(os.path.join(lv2, f"synthetic-{i}.lv2"))
        os.makedirs(clap)
        for i in range(2):
            open(os.path.join(clap, f"synthetic-{i}.clap"), "w").close()
        env = dict(self.env, PLUGIN_INVENTORY_LV2_DIRS=lv2, PLUGIN_INVENTORY_CLAP_DIRS=clap,
                   PLUGIN_INVENTORY_VST3_DIRS="", PLUGIN_INVENTORY_VST2_DIRS="",
                   PLUGIN_INVENTORY_YABRIDGECTL="none")
        inv = sp.run([sys.executable, "-I", INVENTORY, "--json"], capture_output=True, text=True,
                     env=env, timeout=60)
        self.assertEqual(inv.returncode, 0, inv.stderr)
        rep = strict_loads(inv.stdout)
        self.assertEqual(rep["totals"]["all"], 5)

        d = self.js("import-inventory", stdin=inv.stdout)
        self.assertEqual(d["totals"], {"native": 5, "bridged": 0, "all": 5})
        p = os.path.join(self.tmp, "inv.json")
        with open(p, "w") as fh:
            fh.write(inv.stdout)
        d2 = self.js("import-inventory", "--file", p)
        self.assertEqual(d2["snapshot_id"], d["snapshot_id"] + 1)

        con = sqlite3.connect(self.db)
        stored = strict_loads(con.execute("SELECT report_json FROM inventory_snapshots WHERE id=?",
                                          (d2["snapshot_id"],)).fetchone()[0])
        con.close()
        self.assertEqual(stored, rep)

        g = self.js("grade")
        self.assertEqual(g["inventory"]["all"], 5)
        self.assertEqual(g["summary"]["untested"], 5)

    def test_import_rejects_bad_input(self):
        bad = {
            "nan.json": '{"schema": "omarchy-studio.plugin-inventory.v1", "totals": {"native": NaN}}',
            "notjson.json": "this is not json",
            "array.json": "[1, 2]",
            "schema.json": json.dumps(dict(synthetic_inventory(), schema="something.else.v1")),
            "sum.json": json.dumps(dict(synthetic_inventory(), totals={"native": 1, "bridged": 1, "all": 3})),
            "neg.json": json.dumps(dict(synthetic_inventory(), totals={"native": -1, "bridged": 1, "all": 0})),
            "float.json": json.dumps(dict(synthetic_inventory(), totals={"native": 1.5, "bridged": 0, "all": 1.5})),
            "mismatch.json": json.dumps(dict(synthetic_inventory(3, 2), native={"total": 4})),
        }
        for name, body in bad.items():
            p = os.path.join(self.tmp, name)
            with open(p, "w") as fh:
                fh.write(body)
            r = self.run_tool("--json", "import-inventory", "--file", p)
            self.assertEqual(r.returncode, 1, f"{name}: {r.stdout} {r.stderr}")
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("error", strict_loads(r.stdout))
        r = self.run_tool("import-inventory", "--file", os.path.join(self.tmp, "missing.json"))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        if os.path.exists(self.db):
            con = sqlite3.connect(self.db)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM inventory_snapshots").fetchone()[0], 0)
            con.close()

    def test_error_messages_scrub_home(self):
        p = os.path.join(self.home, "nope", "inv.json")
        r = self.run_tool("import-inventory", "--file", p)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn(self.home, r.stderr)
        self.assertIn("~", r.stderr)

    # ------------------------------------------------------------ record / grade

    def test_record_and_grade_summary(self):
        self.import_synthetic(native=6, bridged=4)  # 10 plugins
        rec = self.js("record", "--plugin", "synthetic-a", "--runtime", "9.0", "--grade", "green",
                      "--loads", "--draws", "--clicks", "--keys", "--audio", "--license", "ok",
                      "--note", "all good")
        self.assertEqual(rec["checks"], {c: True for c in ("loads", "draws", "clicks", "keys", "audio")})
        self.js("record", "--plugin", "synthetic-b", "--runtime", "9.0", "--grade", "amber", "--loads", "--audio")
        self.js("record", "--plugin", "synthetic-c", "--runtime", "9.0", "--grade", "red", "--license", "trial")
        # Re-test of synthetic-c on the same runtime: the newest record wins (same second is fine)
        self.js("record", "--plugin", "synthetic-c", "--runtime", "9.0", "--grade", "amber", "--loads")
        g = self.js("grade")
        self.assertEqual(g["summary"], {"green": 1, "amber": 2, "red": 0, "untested": 7})
        self.assertEqual(g["graded_plugins"], 3)
        self.assertEqual(g["by_runtime"]["9.0"], {"green": 1, "amber": 2, "red": 0})
        self.assertEqual(g["failing_checks_by_runtime"]["9.0"],
                         {"loads": 0, "draws": 2, "clicks": 2, "keys": 2, "audio": 1})
        self.assertEqual(g["by_license"], {"ok": 1, "unrecorded": 2})
        self.assertEqual([(p["plugin"], p["grade"], p["runtime"]) for p in g["plugins"]],
                         [("synthetic-a", "green", "9.0"), ("synthetic-b", "amber", "9.0"),
                          ("synthetic-c", "amber", "9.0")])
        self.assertEqual(g["plugins"][0]["note"], "all good")
        txt = self.ok("grade").stdout
        self.assertIn("green: 1  amber: 2  red: 0  untested: 7", txt)

        # Runtime filter and the overall grade (newest record across runtimes)
        self.js("record", "--plugin", "synthetic-a", "--runtime", "10.0", "--grade", "red")
        g = self.js("grade")
        self.assertEqual(g["summary"]["red"], 1)
        self.assertEqual(g["summary"]["green"], 0)
        g9 = self.js("grade", "--runtime", "9.0")
        self.assertEqual(g9["summary"]["green"], 1)
        self.assertEqual(g9["runtime_filter"], "9.0")
        self.assertEqual(g["known_runtimes"], ["9.0", "10.0"])

    def test_untested_floors_at_zero_and_without_inventory_is_null(self):
        self.js("record", "--plugin", "synthetic-a", "--runtime", "1", "--grade", "green")
        self.assertIsNone(self.js("grade")["summary"]["untested"])
        self.import_synthetic(native=0, bridged=0)
        self.assertEqual(self.js("grade")["summary"]["untested"], 0)

    # ------------------------------------------------------------ diff

    def test_diff_flags_regressions_and_improvements(self):
        R = lambda p, v, g, *f: self.js("record", "--plugin", p, "--runtime", v, "--grade", g, *f)
        R("syn-green-to-red", "9.0", "green", "--loads", "--draws", "--audio")
        R("syn-green-to-red", "10.0", "red", "--loads")
        R("syn-green-to-amber", "9.0", "green", "--loads", "--draws")
        R("syn-green-to-amber", "10.0", "amber", "--loads")
        R("syn-red-to-green", "9.0", "red")
        R("syn-red-to-green", "10.0", "green", "--loads", "--draws")
        R("syn-same", "9.0", "amber", "--loads", "--keys")
        R("syn-same", "10.0", "amber", "--loads")
        R("syn-only-old", "9.0", "green")
        R("syn-only-new", "10.0", "red")
        # A stale 10.0 record superseded by a re-test must not count
        R("syn-retest", "9.0", "green")
        R("syn-retest", "10.0", "red")
        R("syn-retest", "10.0", "green")
        R("syn-other-runtime", "8.0", "red")

        d = self.js("diff", "9.0", "10.0")
        self.assertEqual([e["plugin"] for e in d["regressions"]], ["syn-green-to-amber", "syn-green-to-red"])
        self.assertEqual([e["plugin"] for e in d["improvements"]], ["syn-red-to-green"])
        self.assertEqual(sorted(e["plugin"] for e in d["unchanged"]), ["syn-retest", "syn-same"])
        self.assertEqual(d["only_in_from"], [{"plugin": "syn-only-old", "grade": "green"}])
        self.assertEqual(d["only_in_to"], [{"plugin": "syn-only-new", "grade": "red"}])
        reg = {e["plugin"]: e for e in d["regressions"]}
        self.assertEqual(reg["syn-green-to-red"]["checks_lost"], ["draws", "audio"])
        self.assertEqual((reg["syn-green-to-red"]["from"], reg["syn-green-to-red"]["to"]), ("green", "red"))
        same = {e["plugin"]: e for e in d["unchanged"]}["syn-same"]
        self.assertEqual(same["checks_lost"], ["keys"])
        self.assertEqual(d["counts"], {"regressions": 2, "improvements": 1, "unchanged": 2,
                                       "only_in_from": 1, "only_in_to": 1, "unchanged_with_lost_checks": 1})

        # Reverse direction swaps regressions and improvements
        rev = self.js("diff", "10.0", "9.0")
        self.assertEqual([e["plugin"] for e in rev["improvements"]], ["syn-green-to-amber", "syn-green-to-red"])
        self.assertEqual([e["plugin"] for e in rev["regressions"]], ["syn-red-to-green"])

        txt = self.ok("diff", "9.0", "10.0").stdout
        self.assertIn("REGRESSION: syn-green-to-red: green -> red (lost: draws, audio)", txt)
        self.assertIn("improved: syn-red-to-green: red -> green", txt)

        # A runtime with no records: everything is "only in" the other side
        empty = self.js("diff", "9.0", "11.0")
        self.assertEqual(empty["to_tested"], 0)
        self.assertEqual(empty["counts"]["regressions"], 0)
        self.assertEqual(empty["counts"]["only_in_from"], d["from_tested"])

    # ------------------------------------------------------------ export-html

    def test_export_html_is_self_contained_valid_and_escaped(self):
        self.import_synthetic(native=4, bridged=1)
        payload = '<script>alert("x")</script>&\'"'
        self.js("record", "--plugin", payload, "--runtime", "9.0", "--grade", "green", "--loads",
                "--note", "<b>note</b> & 'quotes'")
        self.js("record", "--plugin", payload, "--runtime", "10.0", "--grade", "red")
        self.js("record", "--plugin", "synthetic-fx", "--runtime", "9.0", "--grade", "amber")
        self.js("record", "--plugin", "synthetic-fx", "--runtime", "10.0", "--grade", "green")
        out = os.path.join(self.tmp, "status.html")
        d = self.js("export-html", "--out", out)
        self.assertEqual(d["runtimes"], ["9.0", "10.0"])
        with open(out, encoding="utf-8") as fh:
            page = fh.read()
        self.assertEqual(d["bytes"], len(page.encode("utf-8")))
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        p = _Strict()
        p.feed(page)
        p.close()
        self.assertEqual(p.errors, [])
        self.assertEqual(p.stack, [])
        self.assertNotIn("script", p.tags, "user data produced a <script> element")
        self.assertNotIn("<script", page)
        self.assertNotIn("<b>", page)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;&amp;&#x27;&quot;", page)
        # Self-contained: no external fetches of any kind
        for needle in ("http://", "https://", "src=", "<link", "@import", "url("):
            self.assertNotIn(needle, page.lower())
        self.assertFalse([a for a in p.attrs if a[0] in ("src", "href")])
        # Content: summary, the 9.0 -> 10.0 diff, its regression and improvement
        self.assertIn("9.0 to 10.0", page)
        self.assertIn("regression", page)
        self.assertIn("improvement", page)
        self.assertIn('<td class="untested g">3</td>', page)
        # No temp file left behind
        self.assertEqual(sorted(os.listdir(self.tmp)), sorted(["home", "guard", "xdg-data", "inv.json", "status.html"]))

    def test_export_html_bad_out(self):
        self.js("init")
        r = self.run_tool("export-html", "--out", os.path.join(self.tmp, "no", "such", "dir", "x.html"))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        r = self.run_tool("export-html", "--out", self.tmp)
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
