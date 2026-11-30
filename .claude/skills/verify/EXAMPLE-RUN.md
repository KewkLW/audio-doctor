# Example run: the no-audio tier on this branch

A recorded run of the no-audio block in `SKILL.md`, so a reader (and the reviewer) can see what a
passing run looks like and that every step really ran. Recorded on `b54-update-audio-doctor-claude-skills-ve` (the branch
that added `audit/omarchy-studio-runtime`, `audit/omarchy-studio-stems`, and `omarchy-studio freeze`
to the no-audio tier while keeping the interpreter resolution and G37 safety intact), from its
worktree root,
with the block extracted unedited from `SKILL.md` exactly as its "The block" section says:

```bash
F=$(mktemp) && trap 'rm -f -- "$F"' EXIT
sed -n '/^# --- no-audio tier begin ---$/,/^# --- no-audio tier end ---$/p' .claude/skills/verify/SKILL.md >"$F"
head -3 "$F"    # the begin marker and the recursion guard
if grep -nE 'SKILL\.md|\$F|\$0|BASH_SOURCE' "$F"; then echo "STOP: the block refers to itself, not run"
else systemd-run --user --scope -q -p TasksMax=2000 timeout 600 bash "$F" >run.txt 2>&1; echo "block exit $?"; fi
```

Before the runs the extract was checked with `head -3` (begin marker and recursion guard) and the
self-reference grep (no hits), and the extracted file (128 lines) was checked top to bottom:
nothing in it reads `SKILL.md` or starts itself. A fresh extract from the committed `SKILL.md` is
byte-identical to the file that ran. It ran under the 2000 task cap and the 10 minute timeout and printed `block exit 0`;
a second run (same command) gave the same 68 PASS lines (summaries identical) and `block exit 0`.
The output below is the second run.

## Why the interpreters are resolved first

The same block without the interpreter resolution (the block on master before this change), run the
same way on the same machine, was RED: 13 steps failed (3, 4d, 4e, 4h, 4i, 4l to 4s). The 12 step 4
failures each printed `mise ERROR Config files in ~/.config/mise/config.toml are not trusted`; step 3
(`RESULT: FAIL`) runs the same Python kit commands under its own scratch HOME, and passes with the fix. `python3` on PATH is a mise
shim, and mise refuses to start under the scratch HOME, so every Python kit command run with the
scratch HOME failed before it began. With the resolution (`mise which python3`, else `command -v`, never
a `*/shims/*` path, put ahead of PATH before the guard PATH is built, as `bin/verify-gate.sh` does) the
same steps pass, and the guard and stub directories still come first (step 7 proves no stub was called).

The machine has an RME ADI-2 on USB (`modules/rme-adi2/detect` without the stub exits 0); the block's stub `lsusb` (exits 1) makes the module see it as
absent, so this is also the run on a machine without the RME. The audio tier was not run: the AUDIO
HOLD is in force and no device holder note exists. No device access, no `adi2` call (it is a logging
stub; step 7 proves it was not called).

Scrubbing: the block itself writes the worktree as `<worktree>`, its scratch dir as `<scratch>` and
the home dir as `~`. One more substitution was made here: the path of the installed checkout that
step 3 prints is written as `<checkout>`.

## Block output

Expected non-zero exits: 6a `detect` exits 1 (stub lsusb: device absent); 5s
`audit/omarchy-studio-stems --json (empty dir)` exits 1 (empty directory, no readable WAV stems);
4e, 4i, 4n, 4p, 4r, 4u, 4w, 4y, 4aa, 4ac, 4ae, 4al and 4an exit 2 (unknown flag). `config-audit`
and `audio-doctor --audit` (4f, 4j) may exit 1 on a BREAK in the live config; here they exited 0.
The JSON steps (4g, 4k, 5a to 5t) print `command exit N` first: that is the tool's own exit code,
which the step reports. Step 5 prints only the command or tool name and the key count of each JSON
object, never its values.

```text

== 1a bash -n (11 shell files): bash -c r=0; for f; do bash -n "$f" || r=1; done; exit $r _ audit/studio-keepalive install.sh modules/rme-adi2/bin/studio-keepalive modules/rme-adi2/detect modules/rme-adi2/disable modules/rme-adi2/enable modules/rme-adi2/status modules/rme-adi2/test-roundtrip.sh tests/docker-clean-install.sh tests/install-roundtrip.sh uninstall.sh
   | 
   exit 0

== 1b python ast.parse (27 files): python3 -I -c import ast,sys
for f in sys.argv[1:]: ast.parse(open(f).read(), f) audio-doctor audit/footprint audit/omarchy-studio-freeze audit/omarchy-studio-rates audit/omarchy-studio-runtime audit/omarchy-studio-session audit/omarchy-studio-stems audit/plugin-compat-db audit/plugin-inventory audit/pw-err-watch config-audit omarchy-audio-audit omarchy-audio-watch omarchy-studio tests/test_audio_doctor_hardening.py tests/test_cli_safety.py tests/test_graph_telemetry.py tests/test_json_output.py tests/test_omarchy_studio.py tests/test_plugin_compat_db.py tests/test_plugin_inventory.py tests/test_session_backend.py tests/test_studio_freeze.py tests/test_studio_rates.py tests/test_studio_runtime.py tests/test_studio_stems.py whatis
   | 
   exit 0

== 1c plugins/omarchy-studio/manifest.json: python3 -I -c import json,os,sys
p=sys.argv[1]; d=json.load(open(p)); req=("schemaVersion","id","name","version","kinds","entryPoints")
miss=[k for k in req if k not in d]; assert not miss and isinstance(d["entryPoints"], dict), f"bad manifest: {miss}"
base=os.path.dirname(p)
for k,v in d["entryPoints"].items(): assert os.path.isfile(os.path.join(base, v)), f"missing entryPoint {k}: {v}"
print("manifest ok:", d["id"], d["version"], len(d), "keys") <worktree>/plugins/omarchy-studio/manifest.json
   | manifest ok: omarchy.studio 0.1.0 9 keys
   exit 0

== 2 shellcheck -S error: shellcheck -S error -e SC1087 audit/studio-keepalive install.sh modules/rme-adi2/bin/studio-keepalive modules/rme-adi2/detect modules/rme-adi2/disable modules/rme-adi2/enable modules/rme-adi2/status modules/rme-adi2/test-roundtrip.sh tests/docker-clean-install.sh tests/install-roundtrip.sh uninstall.sh
   | 
   exit 0

== 3 tests/install-roundtrip.sh (stub lsusb): bash tests/install-roundtrip.sh
   | == real install, before
   | # bin entries
   | audio-doctor -> <checkout>/audio-doctor
   | ...
   | 
   | RESULT: PASS (2 cycles)
   exit 0

== 4a install.sh --help: <worktree>/install.sh --help
   | install.sh [options]
   | 
   | Installs into the current user's home (honours HOME, XDG_CONFIG_HOME, XDG_DATA_HOME):
   | ...
   |   --check         only check dependencies (exit 1 when a required one is missing)
   |   -h, --help      this text
   exit 0

== 4b install.sh --check: <worktree>/install.sh --check
   | Dependencies:
   |   ok        python3
   |   ok        pw-cli
   | ...
   |   ok        sensors
   |   ok        ffmpeg
   exit 0

== 4c uninstall.sh --help: <worktree>/uninstall.sh --help
   | uninstall.sh: stop and remove the watch unit, run each module's disable, then remove every
   | file install.sh listed in $XDG_DATA_HOME/audio-doctor/install-manifest. Honours HOME and XDG_*.
   | That includes the omarchy-studio link (omarchy-studio undo runs this script).
   | Your results in ~/.local/state/omarchy-studio are never touched.
   exit 0

== 4d audio-doctor --help: <worktree>/audio-doctor --help
   | usage: audio-doctor [options]   (no options: full hop-by-hop diagnosis, ~3 s, passive)
   |   -h, --help          print this and exit (no check)
   |   --json              machine-readable JSON output
   | ...
   |   --audit             config audit only (same as config-audit)
   |   --fix               relink streams whose target is present but unlinked, then diagnose
   exit 0

== 4e audio-doctor --no-such-flag: <worktree>/audio-doctor --no-such-flag
   | audio-doctor: unknown argument: --no-such-flag
   | usage: audio-doctor [options]   (no options: full hop-by-hop diagnosis, ~3 s, passive)
   |   -h, --help          print this and exit (no check)
   | ...
   |   --audit             config audit only (same as config-audit)
   |   --fix               relink streams whose target is present but unlinked, then diagnose
   exit 2

== 4f audio-doctor --audit: <worktree>/audio-doctor --audit
   | config audit: 10 drop-ins read
   |   /etc/pipewire/client.conf.d/50-omarchy-rtkit.conf
   |   /etc/pipewire/jack.conf.d/50-omarchy-rtkit.conf
   | ...
   |   ~/.config/wireplumber/wireplumber.conf.d/kef-lsx-no-suspend.conf
   |   [INFO ] rme       no RME ADI-2: module off
   exit 0

== 4g audio-doctor --audit --json: bash -c o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); print(len(d[\"files\"]), \"drop-ins,\", len(d[\"findings\"]), \"findings\")" || { echo "not the expected JSON"; exit 3; }; exit $r _ <worktree>/audio-doctor --audit --json
   | command exit 0
   | 10 drop-ins, 1 findings
   exit 0

== 4h config-audit --help: <worktree>/config-audit --help
   | usage: config-audit [options]   (read-only lint of PipeWire/WirePlumber drop-ins)
   |   -h, --help          print this and exit (no check)
   |   --fix               relink live streams whose target is present
   |   --json              machine-readable JSON output
   exit 0

== 4i config-audit --no-such-flag: <worktree>/config-audit --no-such-flag
   | config-audit: unknown argument: --no-such-flag
   | usage: config-audit [options]   (read-only lint of PipeWire/WirePlumber drop-ins)
   |   -h, --help          print this and exit (no check)
   |   --fix               relink live streams whose target is present
   |   --json              machine-readable JSON output
   exit 2

== 4j config-audit: <worktree>/config-audit
   | config audit: 10 drop-ins read
   |   /etc/pipewire/client.conf.d/50-omarchy-rtkit.conf
   |   /etc/pipewire/jack.conf.d/50-omarchy-rtkit.conf
   | ...
   |   ~/.config/wireplumber/wireplumber.conf.d/kef-lsx-no-suspend.conf
   |   [INFO ] rme       no RME ADI-2: module off
   exit 0

== 4k config-audit --json: bash -c o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); print(len(d[\"files\"]), \"drop-ins,\", len(d[\"findings\"]), \"findings\")" || { echo "not the expected JSON"; exit 3; }; exit $r _ <worktree>/config-audit --json
   | command exit 0
   | 10 drop-ins, 1 findings
   exit 0

== 4l whatis --help: <worktree>/whatis --help
   | whatis: say which real app a process is, when its process name hides it.
   | 
   |   whatis PID|NAME     identify one pid, or every app matching NAME (comm, real name, window)
   | ...
   | .desktop / Steam manifest files. It never signals or touches a process or window.
   | audio-doctor imports this file (SourceFileLoader, since it has no .py suffix).
   exit 0

== 4m omarchy-audio-audit --help: <worktree>/omarchy-audio-audit --help
   | usage: omarchy-audio-audit [status|report [ID]] [options]   (no options: full run, ~12 min, one sudo approval)
   |   -h, --help          print this and exit (no run)
   |   status              read-only status of saved audits and environment (no audio, no sudo)
   | ...
   |   --rtla PATH         internal: rtla path for the root helper
   |   --user NAME         internal: the invoking user, for the root helper
   exit 0

== 4n omarchy-audio-audit --no-such-flag: <worktree>/omarchy-audio-audit --no-such-flag
   | omarchy-audio-audit: unknown argument: --no-such-flag
   | usage: omarchy-audio-audit [status|report [ID]] [options]   (no options: full run, ~12 min, one sudo approval)
   |   -h, --help          print this and exit (no run)
   | ...
   |   --rtla PATH         internal: rtla path for the root helper
   |   --user NAME         internal: the invoking user, for the root helper
   exit 2

== 4o omarchy-audio-watch --help: <worktree>/omarchy-audio-watch --help
   | omarchy-audio-watch: long-running, cheap monitor of the things that can hurt (or help) audio over time.
   | Start of W11 (omarchy-audio-watch). Samples every 30 s, xruns every other sample, into
   | ~/.local/state/omarchy-studio/watch/YYYY-MM-DD.jsonl. Toggles (GPU lock, NVMe cap) append markers to
   | ...
   | CPU (package temp, throttle-time delta, busy %, avg MHz), every NVMe by serial (temp, pm_qos tolerance),
   | PipeWire audio hardware and DAW xrun increases, new kernel Xid lines, own CPU cost.
   exit 0

== 4p omarchy-audio-watch --no-such-flag: <worktree>/omarchy-audio-watch --no-such-flag
   | omarchy-audio-watch: unknown or incomplete command: --no-such-flag
   | omarchy-audio-watch: long-running, cheap monitor of the things that can hurt (or help) audio over time.
   | Start of W11 (omarchy-audio-watch). Samples every 30 s, xruns every other sample, into
   | ...
   | CPU (package temp, throttle-time delta, busy %, avg MHz), every NVMe by serial (temp, pm_qos tolerance),
   | PipeWire audio hardware and DAW xrun increases, new kernel Xid lines, own CPU cost.
   exit 2

== 4q audit/footprint --help: <worktree>/audit/footprint --help
   | usage: footprint NAME [--secs 30] [--json] | footprint compare A B [--json] | footprint list [--json]
   |   -h, --help          print this and exit (no snapshot)
   |   --json              machine-readable JSON output (bare --json lists saved snapshots)
   | ...
   |   NAME [--secs N]     take a system + PipeWire snapshot over N seconds (default 30)
   |   compare A B         show the delta between two saved snapshots
   exit 0

== 4r audit/footprint --no-such-flag: <worktree>/audit/footprint --no-such-flag
   | footprint: invalid snapshot name or option: --no-such-flag
   | usage: footprint NAME [--secs 30] [--json] | footprint compare A B [--json] | footprint list [--json]
   |   -h, --help          print this and exit (no snapshot)
   | ...
   |   NAME [--secs N]     take a system + PipeWire snapshot over N seconds (default 30)
   |   compare A B         show the delta between two saved snapshots
   exit 2

== 4s tests/test_cli_safety.py: python3 -I <worktree>/tests/test_cli_safety.py
   | ............
   | ----------------------------------------------------------------------
   | Ran 12 tests in 1.853s
   | ...
   | OK
   | /tmp/ad-watch-rep-nw84e18e/report.html
   exit 0

== 4t omarchy-studio --help: <worktree>/omarchy-studio --help
   | usage: omarchy-studio [--json] COMMAND [options]
   | 
   | Commands:
   | ...
   | do exactly what the delegated tool does (see its --help). undo never uses sudo; install
   | uses it only for the one pacman command of --install-deps without --dry-run.
   exit 0

== 4u omarchy-studio --no-such-flag: <worktree>/omarchy-studio --no-such-flag
   | omarchy-studio: unknown option: --no-such-flag
   | usage: omarchy-studio [--json] COMMAND [options]
   | 
   | ...
   | do exactly what the delegated tool does (see its --help). undo never uses sudo; install
   | uses it only for the one pacman command of --install-deps without --dry-run.
   exit 2

== 4v audit/pw-err-watch --help: <worktree>/audit/pw-err-watch --help
   | usage: pw-err-watch [options]
   |   -h, --help          print this usage and exit (no pw-top run)
   |   --once              poll once and exit (same as --count 1)
   | ...
   | from the last measured frame, or absent when pw-top shows no measured driver.
   | The counted report (--count N / --once) also carries the last poll's "driver".
   exit 0

== 4w audit/pw-err-watch --no-such-flag: <worktree>/audit/pw-err-watch --no-such-flag
   | pw-err-watch: unknown argument: --no-such-flag
   | usage: pw-err-watch [options]
   |   -h, --help          print this usage and exit (no pw-top run)
   | ...
   | from the last measured frame, or absent when pw-top shows no measured driver.
   | The counted report (--count N / --once) also carries the last poll's "driver".
   exit 2

== 4x audit/omarchy-studio-session --help: <worktree>/audit/omarchy-studio-session --help
   | usage: omarchy-studio-session [--json] [--dry-run] <command> [args]
   | 
   | Pause opt-in background apps (systemd user units) during a studio session.
   | ...
   | Pause is the cgroup freezer (systemctl --user freeze/thaw): nothing is stopped
   | or killed. Exit codes: 0 ok, 1 a step failed (named on stderr), 2 bad usage.
   exit 0

== 4y audit/omarchy-studio-session --no-such-flag: <worktree>/audit/omarchy-studio-session --no-such-flag
   | omarchy-studio-session: unknown option: --no-such-flag
   | usage: omarchy-studio-session [--json] [--dry-run] <command> [args]
   | 
   | ...
   | Pause is the cgroup freezer (systemctl --user freeze/thaw): nothing is stopped
   | or killed. Exit codes: 0 ok, 1 a step failed (named on stderr), 2 bad usage.
   exit 2

== 4z audit/omarchy-studio-rates --help: <worktree>/audit/omarchy-studio-rates --help
   | usage: omarchy-studio-rates [--json] COMMAND [options]
   | 
   | Commands:
   | ...
   | 
   | Exit: 0 ok, 1 error, 2 bad usage (nothing was run).
   exit 0

== 4aa audit/omarchy-studio-rates --no-such-flag: <worktree>/audit/omarchy-studio-rates --no-such-flag
   | omarchy-studio-rates: unknown option: --no-such-flag
   | try 'omarchy-studio-rates --help'
   exit 2

== 4ab audit/plugin-compat-db --help: <worktree>/audit/plugin-compat-db --help
   | usage: plugin-compat-db [--json] [--db PATH] COMMAND [options]
   | 
   | Local plugin compatibility database and pre-switch grader. Read-only toward the
   | ...
   | exit codes: 0 ok, 1 runtime error (bad input file, missing database, I/O),
   | 2 usage error (unknown flag or command, bad or missing value).
   exit 0

== 4ac audit/plugin-compat-db --no-such-flag: <worktree>/audit/plugin-compat-db --no-such-flag
   | plugin-compat-db: unknown option: --no-such-flag
   | usage: plugin-compat-db [--json] [--db PATH] COMMAND [options]
   | 
   | ...
   | exit codes: 0 ok, 1 runtime error (bad input file, missing database, I/O),
   | 2 usage error (unknown flag or command, bad or missing value).
   exit 2

== 4ad audit/omarchy-studio-freeze --help: <worktree>/audit/omarchy-studio-freeze --help
   | usage: omarchy-studio-freeze [--json] COMMAND [options]
   | 
   | Commands:
   | ...
   | Exit: 0 ok (drift is reported, not an error), 1 error (pacman unreadable, corrupt
   | state, no snapshot to compare), 2 bad usage (nothing was run).
   exit 0

== 4ae audit/omarchy-studio-freeze --no-such-flag: <worktree>/audit/omarchy-studio-freeze --no-such-flag
   | omarchy-studio-freeze: unknown option: --no-such-flag
   | try 'omarchy-studio-freeze --help'
   exit 2

== 4af omarchy-studio session --help: <worktree>/omarchy-studio session --help
   | usage: omarchy-studio-session [--json] [--dry-run] <command> [args]
   | 
   | Pause opt-in background apps (systemd user units) during a studio session.
   | ...
   | Pause is the cgroup freezer (systemctl --user freeze/thaw): nothing is stopped
   | or killed. Exit codes: 0 ok, 1 a step failed (named on stderr), 2 bad usage.
   exit 0

== 4ag omarchy-studio rates --help: <worktree>/omarchy-studio rates --help
   | usage: omarchy-studio-rates [--json] COMMAND [options]
   | 
   | Commands:
   | ...
   | 
   | Exit: 0 ok, 1 error, 2 bad usage (nothing was run).
   exit 0

== 4ah omarchy-studio plugins --help: <worktree>/omarchy-studio plugins --help
   | usage: omarchy-studio [--json] plugins [inventory|compat] [options]
   | 
   |   inventory [options]   (the default) audit/plugin-inventory: read only scan of LV2, CLAP, VST3 and VST2
   | ...
   | Every word after inventory or compat goes to the tool unchanged. Options right after 'plugins' (anything
   | starting with '-') go to inventory. Neither tool launches Wine, loads a plugin or plays audio.
   exit 0

== 4ai omarchy-studio plugins inventory --help: <worktree>/omarchy-studio plugins inventory --help
   | usage: plugin-inventory [options]
   |   -h, --help                print this usage and exit (read-only, no scan)
   |   --json                    strict RFC 8259 JSON output
   | ...
   |   PLUGIN_INVENTORY_VST2_DIRS
   |   PLUGIN_INVENTORY_YABRIDGECTL
   exit 0

== 4aj omarchy-studio plugins compat --help: <worktree>/omarchy-studio plugins compat --help
   | usage: plugin-compat-db [--json] [--db PATH] COMMAND [options]
   | 
   | Local plugin compatibility database and pre-switch grader. Read-only toward the
   | ...
   | exit codes: 0 ok, 1 runtime error (bad input file, missing database, I/O),
   | 2 usage error (unknown flag or command, bad or missing value).
   exit 0

== 4ak audit/omarchy-studio-runtime --help: <worktree>/audit/omarchy-studio-runtime --help
   | usage: omarchy-studio-runtime [options]
   | 
   | Read-only audit of the Wine + yabridge runtime: versions (and the known broken
   | ...
   | the verdict); 1 a BREAK finding in text mode; 2 usage error (unknown flag, bad
   | or missing value).
   exit 0

== 4al audit/omarchy-studio-runtime --no-such-flag: <worktree>/audit/omarchy-studio-runtime --no-such-flag
   | omarchy-studio-runtime: unknown argument: --no-such-flag
   | try 'omarchy-studio-runtime --help'
   exit 2

== 4am audit/omarchy-studio-stems --help: <worktree>/audit/omarchy-studio-stems --help
   | usage: omarchy-studio-stems [options] PATH [PATH ...]
   | 
   | Read-only stem delivery validator and manifest generator. PATH is a directory
   | ...
   | Exit: 0 delivery is clean (warnings allowed), 1 errors found or nothing readable,
   | 2 bad usage (nothing was read).
   exit 0

== 4an audit/omarchy-studio-stems --no-such-flag: <worktree>/audit/omarchy-studio-stems --no-such-flag
   | omarchy-studio-stems: unknown option: --no-such-flag
   | usage: omarchy-studio-stems [options] PATH [PATH ...]
   | 
   | ...
   | Exit: 0 delivery is clean (warnings allowed), 1 errors found or nothing readable,
   | 2 bad usage (nothing was read).
   exit 2

== 4ao omarchy-studio freeze --help: <worktree>/omarchy-studio freeze --help
   | usage: omarchy-studio-freeze [--json] COMMAND [options]
   | 
   | Commands:
   | ...
   | Exit: 0 ok (drift is reported, not an error), 1 error (pacman unreadable, corrupt
   | state, no snapshot to compare), 2 bad usage (nothing was run).
   exit 0

== 5a omarchy-studio status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ status <worktree>/omarchy-studio status --json
   | command exit 0
   | JSON object, command status, 5 keys
   exit 0

== 5b omarchy-studio detect --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ detect <worktree>/omarchy-studio detect --json
   | command exit 0
   | JSON object, command detect, 2 keys
   exit 0

== 5c omarchy-studio update --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ update <worktree>/omarchy-studio update --json
   | command exit 0
   | JSON object, command update, 5 keys
   exit 0

== 5d audit/footprint list --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ footprint <worktree>/audit/footprint list --json
   | command exit 0
   | JSON object, command footprint, 6 keys
   exit 0

== 5e omarchy-audio-watch status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ omarchy-audio-watch <worktree>/omarchy-audio-watch status --json
   | command exit 0
   | JSON object, command omarchy-audio-watch, 11 keys
   exit 0

== 5f omarchy-audio-audit status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ omarchy-audio-audit <worktree>/omarchy-audio-audit status --json
   | command exit 0
   | JSON object, command omarchy-audio-audit, 9 keys
   exit 0

== 5g whatis --json 1 (one pid): bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ whatis <worktree>/whatis --json 1
   | command exit 0
   | JSON object, command whatis, 6 keys
   exit 0

== 5h omarchy-studio first-run --no-audio --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ first-run <worktree>/omarchy-studio first-run --no-audio --json
   | command exit 0
   | JSON object, command first-run, 8 keys
   exit 0

== 5i omarchy-studio install --install-deps --dry-run --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ install <worktree>/omarchy-studio install --install-deps --dry-run --json
   | command exit 0
   | JSON object, command install, 3 keys
   exit 0

== 5j audit/omarchy-studio-session status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ status <worktree>/audit/omarchy-studio-session status --json
   | command exit 0
   | JSON object, command status, 8 keys
   exit 0

== 5k audit/omarchy-studio-rates render --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ render <worktree>/audit/omarchy-studio-rates render --json
   | command exit 0
   | JSON object, command render, 10 keys
   exit 0

== 5l audit/plugin-compat-db grade --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ grade <worktree>/audit/plugin-compat-db grade --json
   | command exit 0
   | JSON object, command grade, 13 keys
   exit 0

== 5m audit/omarchy-studio-freeze status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ status <worktree>/audit/omarchy-studio-freeze status --json
   | command exit 0
   | JSON object, command status, 11 keys
   exit 0

== 5n omarchy-studio session status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ status <worktree>/omarchy-studio session status --json
   | command exit 0
   | JSON object, command status, 8 keys
   exit 0

== 5o omarchy-studio rates render --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ render <worktree>/omarchy-studio rates render --json
   | command exit 0
   | JSON object, command render, 10 keys
   exit 0

== 5p omarchy-studio plugins compat grade --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ grade <worktree>/omarchy-studio plugins compat grade --json
   | command exit 0
   | JSON object, command grade, 13 keys
   exit 0

== 5q omarchy-studio plugins inventory --no-yabridge --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"tool\") == sys.argv[1], \"tool is not \" + sys.argv[1]; print(\"JSON object, tool\", d[\"tool\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ audit/plugin-inventory <worktree>/omarchy-studio plugins inventory --no-yabridge --lv2-dir <scratch>/empty --clap-dir <scratch>/empty --vst3-dir <scratch>/empty --vst2-dir <scratch>/empty --json
   | command exit 0
   | JSON object, tool audit/plugin-inventory, 7 keys
   exit 0

== 5r audit/omarchy-studio-runtime --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ omarchy-studio-runtime <worktree>/audit/omarchy-studio-runtime --json
   | command exit 0
   | JSON object, command omarchy-studio-runtime, 11 keys
   exit 0

== 5s audit/omarchy-studio-stems --json (empty dir): bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"tool\") == sys.argv[1], \"tool is not \" + sys.argv[1]; print(\"JSON object, tool\", d[\"tool\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ omarchy-studio-stems <worktree>/audit/omarchy-studio-stems --json <scratch>/empty
   | command exit 1
   | JSON object, tool omarchy-studio-stems, 10 keys
   exit 1

== 5t omarchy-studio freeze status --json: bash -c want=$1; shift; o=$("$@"); r=$?; echo "command exit $r"; printf "%s\n" "$o" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d, dict) and d.get(\"command\") == sys.argv[1], \"command is not \" + sys.argv[1]; print(\"JSON object, command\", d[\"command\"] + \",\", len(d), \"keys\")" "$want" || { echo "not the expected JSON"; exit 3; }; exit $r _ status <worktree>/omarchy-studio freeze status --json
   | command exit 0
   | JSON object, command status, 11 keys
   exit 0

== 6a rme-adi2/detect (expect 1): <worktree>/modules/rme-adi2/detect
   | 
   exit 1

== 6b RME specific commands: skipped (detect reports the device absent; module status and studio-keepalive are not run)

== 7 guard stubs unused: sh -c ! [ -s "$1" ] || { cat "$1"; exit 1; } _ <scratch>/guard/called
   | 
   exit 0

== summary
  PASS 1a bash -n (11 shell files) (exit 0)
  PASS 1b python ast.parse (27 files) (exit 0)
  PASS 1c plugins/omarchy-studio/manifest.json (exit 0)
  PASS 2 shellcheck -S error (exit 0)
  PASS 3 tests/install-roundtrip.sh (stub lsusb) (exit 0)
  PASS 4a install.sh --help (exit 0)
  PASS 4b install.sh --check (exit 0)
  PASS 4c uninstall.sh --help (exit 0)
  PASS 4d audio-doctor --help (exit 0)
  PASS 4e audio-doctor --no-such-flag (exit 2)
  PASS 4f audio-doctor --audit (exit 0)
  PASS 4g audio-doctor --audit --json (exit 0)
  PASS 4h config-audit --help (exit 0)
  PASS 4i config-audit --no-such-flag (exit 2)
  PASS 4j config-audit (exit 0)
  PASS 4k config-audit --json (exit 0)
  PASS 4l whatis --help (exit 0)
  PASS 4m omarchy-audio-audit --help (exit 0)
  PASS 4n omarchy-audio-audit --no-such-flag (exit 2)
  PASS 4o omarchy-audio-watch --help (exit 0)
  PASS 4p omarchy-audio-watch --no-such-flag (exit 2)
  PASS 4q audit/footprint --help (exit 0)
  PASS 4r audit/footprint --no-such-flag (exit 2)
  PASS 4s tests/test_cli_safety.py (exit 0)
  PASS 4t omarchy-studio --help (exit 0)
  PASS 4u omarchy-studio --no-such-flag (exit 2)
  PASS 4v audit/pw-err-watch --help (exit 0)
  PASS 4w audit/pw-err-watch --no-such-flag (exit 2)
  PASS 4x audit/omarchy-studio-session --help (exit 0)
  PASS 4y audit/omarchy-studio-session --no-such-flag (exit 2)
  PASS 4z audit/omarchy-studio-rates --help (exit 0)
  PASS 4aa audit/omarchy-studio-rates --no-such-flag (exit 2)
  PASS 4ab audit/plugin-compat-db --help (exit 0)
  PASS 4ac audit/plugin-compat-db --no-such-flag (exit 2)
  PASS 4ad audit/omarchy-studio-freeze --help (exit 0)
  PASS 4ae audit/omarchy-studio-freeze --no-such-flag (exit 2)
  PASS 4af omarchy-studio session --help (exit 0)
  PASS 4ag omarchy-studio rates --help (exit 0)
  PASS 4ah omarchy-studio plugins --help (exit 0)
  PASS 4ai omarchy-studio plugins inventory --help (exit 0)
  PASS 4aj omarchy-studio plugins compat --help (exit 0)
  PASS 4ak audit/omarchy-studio-runtime --help (exit 0)
  PASS 4al audit/omarchy-studio-runtime --no-such-flag (exit 2)
  PASS 4am audit/omarchy-studio-stems --help (exit 0)
  PASS 4an audit/omarchy-studio-stems --no-such-flag (exit 2)
  PASS 4ao omarchy-studio freeze --help (exit 0)
  PASS 5a omarchy-studio status --json (exit 0)
  PASS 5b omarchy-studio detect --json (exit 0)
  PASS 5c omarchy-studio update --json (exit 0)
  PASS 5d audit/footprint list --json (exit 0)
  PASS 5e omarchy-audio-watch status --json (exit 0)
  PASS 5f omarchy-audio-audit status --json (exit 0)
  PASS 5g whatis --json 1 (one pid) (exit 0)
  PASS 5h omarchy-studio first-run --no-audio --json (exit 0)
  PASS 5i omarchy-studio install --install-deps --dry-run --json (exit 0)
  PASS 5j audit/omarchy-studio-session status --json (exit 0)
  PASS 5k audit/omarchy-studio-rates render --json (exit 0)
  PASS 5l audit/plugin-compat-db grade --json (exit 0)
  PASS 5m audit/omarchy-studio-freeze status --json (exit 0)
  PASS 5n omarchy-studio session status --json (exit 0)
  PASS 5o omarchy-studio rates render --json (exit 0)
  PASS 5p omarchy-studio plugins compat grade --json (exit 0)
  PASS 5q omarchy-studio plugins inventory --no-yabridge --json (exit 0)
  PASS 5r audit/omarchy-studio-runtime --json (exit 0)
  PASS 5s audit/omarchy-studio-stems --json (empty dir) (exit 1)
  PASS 5t omarchy-studio freeze status --json (exit 0)
  PASS 6a rme-adi2/detect (expect 1) (exit 1)
  PASS 7 guard stubs unused (exit 0)
NO-AUDIO TIER GREEN
```

`block exit 0`.

## Guard and failure paths

The recursion guard and the step 5 JSON wrappers (`JC` and `JT`) from the block (taken from the
extracted file), checked with stand-in commands:

```text
$ JC, want status, command prints {"command":"status"} and exits 5
command exit 5
JSON object, command status, 1 keys
exit 5
$ JC, want status, command prints {"command":"detect"} and exits 0
command exit 0
Traceback (most recent call last):
AssertionError: command is not status
not the expected JSON
exit 3
$ JC, want status, command prints non-JSON and exits 0
command exit 0
Traceback (most recent call last):
json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)
not the expected JSON
exit 3
$ VERIFY_NOAUDIO_RUNNING=1 bash <extracted block>
no-audio block: already running (recursion guard), refusing
exit 2
```

A nested run refuses with exit 2. A JSON step reports the command's own exit code (5 here, so the
step fails); a JSON object that names another command or tool, or output that is not JSON, is exit 3.
The block exits `"$RC"`: 1 when any step is `FAIL`, 0 only when all pass.

## RME absent: install roundtrip with the stub lsusb

`PATH="<interpreters>:<stubdir>:$PATH" bash tests/install-roundtrip.sh` (stub `lsusb` exits 1), exit 0.
Its absent-device lines (two install cycles, then the uninstall), grepped from the full log:

```text
    |   rme-adi2: device not present, not enabled
  module rme-adi2: device absent; its status reports 0 piece(s) placed
  ok    module rme-adi2 absent: no module pieces placed, no module manifest
    |   rme-adi2: device not present, not enabled
  module rme-adi2: device absent; its status reports 0 piece(s) placed
  ok    module rme-adi2 absent: no module pieces placed, no module manifest
    |   absent: device not present, not enabled
RESULT: PASS (2 cycles)
```

## Privacy grep

Run on both committed files after the run output above was pasted in. The private value list (user
name, home and mount paths, vault name, hostname, tailnet name, keyring tool and account, mail domain,
git author name, and the like) is kept outside the repo, so it appears here as `<private-patterns>`.

```text
$ grep -n -i -F -f <private-patterns> SKILL.md EXAMPLE-RUN.md
exit 1
$ grep -nE '(^|[[:space:]"'"'"'=(])/(hom[e]|mn[t]|Users|roo[t])/' SKILL.md EXAMPLE-RUN.md   # absolute home or mount paths
exit 1
$ grep -nE '[0-9]{1,3}(\.[0-9]{1,3}){3}' SKILL.md EXAMPLE-RUN.md   # IPv4
exit 1
$ grep -nE '\.ts\.ne[t]|\.loca[l]([[:space:]]|$)' SKILL.md EXAMPLE-RUN.md   # host names
exit 1
$ grep -nE '\b[0-9A-Fa-f]{12,}\b' SKILL.md EXAMPLE-RUN.md   # serial-like hex
exit 1
```

Every grep exits 1: no hits.
