# audio-doctor features and usage

This guide covers every tool shipped in this repository, what changed recently, and how to use each command step by step. It is written for people and for agents. Every command and flag below was checked against the `--help` output of the tools in this checkout.

Contents:

1. [Safety model](#1-safety-model)
2. [Feature list](#2-feature-list)
3. [Recent improvements](#3-recent-improvements)
4. [Install, check, remove](#4-install-check-remove)
5. [Usage by tool](#5-usage-by-tool)
6. [Workflows](#6-workflows)
7. [JSON mode and exit codes (for agents and scripts)](#7-json-mode-and-exit-codes-for-agents-and-scripts)

## 1. Safety model

- Diagnose first. `audio-doctor`, `config-audit`, `whatis`, `pw-err-watch`, `plugin-inventory`, `omarchy-studio-runtime`, `omarchy-studio-stems`, and the `status` views only read. Tools that write (`install`, `undo`, `update --apply`, `session on|off|unpause|whitelist`, `rates apply|undo`, `freeze freeze|unfreeze|snapshot-versions`, `plugin-compat-db init|import-inventory|record|export-html`, `--fix`) do so only when you name the command, and most take `--dry-run`.
- `omarchy-audio-audit` with no options is the full measured run: one sudo approval, a buffer size sweep with a silent stream, and `stress-ng` load. Use `status` or `report` to read saved runs without measuring.
- No command restarts PipeWire, pipewire-pulse, or WirePlumber.
- No command raises a volume. Only `audio-doctor --tone` makes an audible sound (a quiet -30 dBFS 440 Hz tone), and only when you pass it.
- `-h` / `--help` prints usage and exits 0 without running anything, and unknown flags print usage on stderr and exit 2, on every kit command. The RME module helper `studio-keepalive` is the exception: it accepts only `on`, `off`, `status` and answers anything else with its usage line and exit 1.
- Sudo: `omarchy-audio-audit` asks once per run for its read-only root probes (skip with `--no-root`). `omarchy-studio install --install-deps` (without `--dry-run`) runs one `sudo pacman -S --needed ...`. Nothing else uses sudo.
- State and results live in `~/.local/state/omarchy-studio/`. `omarchy-studio undo` never deletes them.

## 2. Feature list

Commands are listed by their installed name (`install.sh` puts them in `~/.local/bin`). From a checkout, `omarchy-studio`, `audio-doctor`, `config-audit`, `whatis`, `omarchy-audio-audit`, and `omarchy-audio-watch` run as `./<name>`; `footprint`, `pw-err-watch`, `plugin-inventory`, `plugin-compat-db`, `studio-keepalive`, and every `omarchy-studio-*` tool live in `audit/` and run as `./audit/<name>`.

### Front end

| Tool | What it does |
|---|---|
| `omarchy-studio` | One command to install, check, update and remove the kit. Subcommands: `install`, `undo`, `status`, `detect`, `first-run`, `doctor`, `update`, `help`, plus the delegating `session`, `rates`, `freeze`, `runtime`, `stems`, and `plugins [inventory\|compat]`. `--json` in any position. |

### Diagnosis

| Tool | What it does |
|---|---|
| `audio-doctor` | Walks the audio chain (services, hardware, routing, real signal levels per hop, dead capture streams, optional RME device state, stale apps) and prints `VERDICT:` first. About 3 s, passive. Flags: `--json`, `--tone`, `--app NAME`, `--secs N` (default `1.0`), `--audit`, `--fix`. |
| `config-audit` | Lints every PipeWire and WirePlumber drop-in (parsed with `spa-json-dump`) against the running graph: loopbacks that never relink, missing targets, files that do not parse. Flags: `--json`, `--fix`. |
| `whatis` | Names the real app behind a generic process name (browser web apps, Electron, Wine/Proton, AppImage, Flatpak, interpreter scripts) and flags `stale` apps that lost their PipeWire connection in a restart. Targets: `PID\|NAME`, `--gui`, `--audio`; `--json` (defaults to `--audio`). |
| `pw-err-watch` | Per node PipeWire `ERR` watcher on `pw-top -b -n 2`. Skips unmeasured rows, re-baselines when nodes vanish and come back, gates RME nodes on `modules/rme-adi2/detect`, and reports the graph `driver` object (`name`, `id`, `quantum`, `rate`, `latency_ms`, `dsp_load`, `busy_over_quantum`, `xruns`). Flags: `--once`, `--count N`, `--interval SECS` (default `2.0`), `--json`. |

### Measurement and monitoring

| Tool | What it does |
|---|---|
| `omarchy-audio-audit` | Realtime fitness audit: timer latency with and without CPU sleep states, xruns per buffer size, power settings, disk wake latency. Writes `audit.json` and `report.html`. Full run about 12 min, `--quick` about 4 min. `status` and `report [ID]` read saved runs (no audio, no sudo). |
| `omarchy-audio-watch` | Background sampler (every 30 s): activity tag, NVIDIA GPU if present, CPU temperature, throttle, busy and clock, every NVMe, PipeWire xruns, kernel Xid lines. Commands: `run`, `status`, `event`, `report`. Ships `omarchy-audio-watch.service` (installed, not started). |
| `footprint` | Snapshot of CPU, memory, threads and the PipeWire graph over N seconds (`NAME [--secs N]`, default 30), `compare A B` for the delta, `list` / `status` for saved snapshots. |

### Studio tools

| Tool | What it does |
|---|---|
| `omarchy-studio-session` | Paused Background Apps: freezes opt-in systemd user units during a session with the cgroup freezer (nothing is stopped or killed) and keeps a persistent whitelist. Commands: `status`, `on`, `off`, `unpause <id>`, `whitelist list\|add <id>\|remove <id>`. Flags: `--json`, `--dry-run`. |
| `omarchy-studio-rates` | PipeWire resampling audit and drop-in manager. `status` reads `clock.force-rate` and `clock.allowed-rates` passively; `render` prints a generic `10-studio-rates.conf` (44100 to 192000 Hz, no `force-rate`); `apply` and `undo` write or restore it with a backup manifest. Never restarts PipeWire. |
| `omarchy-studio-freeze` | Advisory timed update freeze and audio stack version audit (kernel, pipewire, wireplumber, wine, yabridge, nvidia). Commands: `status`, `freeze [--days N]`, `unfreeze`, `snapshot-versions`, `bundle-diff [--previous]`. Prints the pacman and snapper commands for you to run; runs only `pacman -Q` and `uname -r`. |
| `omarchy-studio-runtime` | Read-only Wine and yabridge health audit: versions (flags the broken yabridge 5.1.1 or older with Wine 9.22 or newer click offset pair), yabridge config, Wine prefix layout and health, stuck or orphaned `wineserver` processes. Never launches Wine beyond `wine --version`. |
| `omarchy-studio-stems` | Read-only stem delivery validator and manifest generator for WAV files: sample rate consistency, bit depth, channels, length alignment, peak and RMS dBFS, clipping, silent stems and channels, empty, truncated, corrupt or non-PCM files. |
| `plugin-inventory` | Read-only plugin scanner: Linux native LV2, CLAP, VST3, VST2 and bridged Windows plugins (`yabridgectl status`). Reports aggregate counts and path categories only, never raw paths or plugin names. |
| `plugin-compat-db` | Local SQLite plugin compatibility database and pre-switch grader: import inventories, record green / amber / red test results per runtime, grade a runtime, diff two runtimes, export an HTML status page. |

### Hardware module and desktop widget

| Piece | What it does |
|---|---|
| `modules/rme-adi2` | RME ADI-2 Pro module. `detect` (reads lsusb and sysfs only), `status [--json]`, `enable`, `disable`. When the device is on USB at install time it places a WirePlumber Pro Audio rule, PipeWire stereo loopbacks, and the `studio-keepalive` helper. Unlocks device state checks in `audio-doctor` and auto-standby checks in `omarchy-audio-audit` (through the separate `adi2` CLI when installed). |
| `studio-keepalive` | RME module helper: `on` / `off` / `status`. A fail-safe read-only MIDI status pulse (`adi2 status` every 60 s) that keeps the ADI-2 awake during automated tests. Never writes a device setting; stops by itself after 8 hours. |
| `plugins/omarchy-studio/` | Omarchy shell QML bar widget and popup card (`omarchy.studio`): live graph telemetry (quantum, rate, latency, DSP load, xruns, errors), Session Mode toggle, Paused Background Apps with Unpause and Whitelist buttons. Staged in the repo; not installed into `~/.config/omarchy/plugins/` automatically. |

## 3. Recent improvements

| Change | What you get |
|---|---|
| Phase 0.5 unified CLI | `omarchy-studio` replaces separate install, status and doctor steps: `install` (with `--first-run`, `--install-deps [--dry-run]`, migration state on fresh installs), `undo`, `status`, `detect` (audio interfaces, CPU P-core / E-core topology, GPU), `first-run` baseline recommendations, `doctor`, `update` with a migration registry. Five line quickstart in the README. |
| Strict `--json` across all tools | Every kit command emits machine-readable JSON on stdout. The newer tools emit strict RFC 8259 JSON (no `NaN` or `Infinity`). Bare `--json` on `omarchy-audio-audit`, `omarchy-audio-watch`, and `footprint` runs their status or list view. |
| G24 dead-capture BREAK detection | `audio-doctor` tells a stalled or restarting capture stream from plain silence: `[BREAK] capture`, `DEAD (capture stalled)` in the level column, and `capture_status: "dead_capture"` with `capture_frames` and `capture_reason` in JSON. |
| Live graph telemetry | `omarchy-studio status --graph` reads quantum, rate, forced values, allowed rates, latency and DSP load passively. `pw-err-watch` adds the `driver` object. |
| Paused Background Apps, persistent whitelist, QML bar UI | `omarchy-studio-session` pauses opt-in user units with the cgroup freezer and remembers a never-pause whitelist. The `plugins/omarchy-studio/` bar widget shows the paused list with Unpause and Whitelist controls. |
| PipeWire resampling audit | `omarchy-studio-rates status` warns when `clock.force-rate` forces resampling; `render`, `apply`, `undo` manage a generic multi-rate drop-in with a backup manifest. |
| Wine / yabridge runtime health audit | `omarchy-studio-runtime` checks versions, the known click offset pair, prefixes, and orphaned `wineserver` processes, without launching Wine. |
| Plugin compat DB and pre-switch grader | `plugin-inventory` counts plugins privately; `plugin-compat-db` grades them per runtime and diffs runtimes before you switch Wine or yabridge versions. |
| Studio update freeze | `omarchy-studio-freeze` records a timed advisory freeze, prints the `IgnorePkg` and snapper commands, snapshots package versions, and flags audio stack drift. |
| Stem delivery validator | `omarchy-studio-stems` checks a stem folder before delivery and prints a JSON manifest with `--json`. |
| One front end for every tool | `omarchy-studio session`, `rates`, `freeze`, `runtime`, `stems`, and `plugins [inventory\|compat]` hand the rest of the line to the tool. `install.sh` places all fourteen kit commands. |
| Docker clean-install proof | `tests/docker-clean-install.sh` installs the committed checkout in a fresh `archlinux:latest` container with no RME device, runs every command's `--help` and a bad flag, the unit suites, then `undo`, and proves zero leftovers. |

## 4. Install, check, remove

```bash
git clone <repo-url> audio-doctor && cd audio-doctor
./omarchy-studio install            # copies the kit into ~/.local/bin, no sudo, then prints the hardware report
omarchy-studio status               # what is installed, the watch unit, modules, hardware
omarchy-studio doctor               # audio-doctor then config-audit
omarchy-studio undo                 # removes what install placed, keeps ~/.local/state/omarchy-studio/
```

Install options (all from `omarchy-studio --help`):

```bash
omarchy-studio install --start                     # also enable and start omarchy-audio-watch.service
omarchy-studio install --no-start                  # never ask about the service
omarchy-studio install --link                      # symlink the kit commands to the checkout instead of copying
omarchy-studio install --force                     # replace files that were changed or not placed by install
omarchy-studio install --first-run                 # full hardware plus baseline report after install
omarchy-studio install --first-run --no-audio      # same, without any PipeWire tool
omarchy-studio install --install-deps --dry-run    # print the one pacman command for missing packages, run nothing
omarchy-studio install --install-deps              # run that one sudo pacman -S --needed ..., then install
```

`./install.sh --check` only checks dependencies. `./install.sh --bindir DIR` installs the commands into `DIR`.

Check and update:

```bash
omarchy-studio status --graph       # adds the live graph object (one pw-metadata read, one pw-top run, about 1 s)
omarchy-studio status --no-audio    # no PipeWire tool at all; graph values are null
omarchy-studio detect               # audio interfaces, CPU P-core / E-core topology, GPU
omarchy-studio first-run            # baseline recommendations: governor, preemption, IRQ threads, rtlimits, USB power, buffer size
omarchy-studio first-run --no-audio # /proc, /sys and config files only (safe under an audio hold)
omarchy-studio update               # version, git state against the local upstream ref (no fetch), pending migrations
omarchy-studio update --apply       # run pending migrations
omarchy-studio doctor               # audio-doctor (passive live diagnosis) then config-audit
omarchy-studio doctor --audit       # config-audit only, no live graph read
omarchy-studio help                 # usage, exit 0 (same as -h / --help, before or after a command)
```

## 5. Usage by tool

### 5.1 audio-doctor

Start here for any "no sound" problem.

```bash
audio-doctor                        # full hop by hop diagnosis, prints VERDICT: first
audio-doctor --app firefox          # only streams whose app or media name matches
audio-doctor --secs 3               # longer metering window (default 1.0 s)
audio-doctor --json                 # full JSON report
audio-doctor --audit                # config audit only (same as config-audit)
audio-doctor --fix                  # relink streams whose target exists but is unlinked, then diagnose
audio-doctor --tone                 # also play a quiet -30 dBFS 440 Hz tone into the default sink
```

Read the output top down: the `VERDICT:` line names the first broken hop. A `[BREAK] capture` line with `DEAD (capture stalled)` means the capture stream stalled (G24), which is different from `SILENT` (peak below -90 dBFS, signal path fine but nothing playing).

### 5.2 config-audit

```bash
config-audit                        # list drop-ins and findings
config-audit --json                 # same as JSON
config-audit --fix                  # relink live streams whose target is present
```

### 5.3 whatis

```bash
whatis 12345                        # one PID
whatis chrome                       # every app matching a name (comm, real name, or window)
whatis --gui                        # every desktop window
whatis --audio                      # every window app plus every PipeWire client
whatis --json                       # JSON, defaults to --audio
```

An app marked `stale` started before the current pipewire-pulse and has no PipeWire client: restart that app, not PipeWire.

### 5.4 pw-err-watch

```bash
pw-err-watch                        # watch until Ctrl-C, poll every 2 s
pw-err-watch --once                 # one poll (same as --count 1)
pw-err-watch --count 5 --interval 1 # five polls, one second apart
pw-err-watch --once --json          # one JSON report with the driver object
```

### 5.5 omarchy-audio-audit

```bash
omarchy-audio-audit                 # full run, about 12 min, one sudo approval
omarchy-audio-audit --quick         # about 4 min smoke test
omarchy-audio-audit --no-root       # skip the root latency probes, no sudo
omarchy-audio-audit --first-run     # write the 'first-run' slot once
omarchy-audio-audit --sizes 256,128,64 --loads idle
omarchy-audio-audit --daw 60        # with a connected JACK client: xruns at the current size for 60 s per load
omarchy-audio-audit --label before-tuning --no-disk
omarchy-audio-audit --sudo ntfy     # unattended sudo by PAM push (or --sudo keyring)
omarchy-audio-audit status          # saved audits and environment, read-only
omarchy-audio-audit report          # summary of the latest saved audit (or report ID)
```

Other flags: `--disk-path DIR`. `--root-helper`, `--rtla`, and `--user` are internal. The sweep plays a silent stream, adds CPU load, restores the original buffer size on every exit path, and refuses to run while a DAW is connected.

### 5.6 omarchy-audio-watch

```bash
systemctl --user enable --now omarchy-audio-watch.service   # start the sampler as a user service
omarchy-audio-watch status                                   # watcher status and latest sample
omarchy-audio-watch event "switched GPU lock on"             # add a before/after marker
omarchy-audio-watch report ~/watch.html --since '2026-11-01 00:00'
omarchy-audio-watch report --json                            # JSON summary only
omarchy-audio-watch run --interval 30                        # the sampler in the foreground
```

Samples go to `~/.local/state/omarchy-studio/watch/YYYY-MM-DD.jsonl`, markers to `events.jsonl`.

### 5.7 footprint

```bash
footprint before-daw                # 30 s snapshot named before-daw
footprint with-project --secs 60    # 60 s snapshot
footprint compare before-daw with-project
footprint list                      # saved snapshots (also: footprint status)
```

### 5.8 omarchy-studio-session (Paused Background Apps)

1. List the units you allow to be paused, one per line, in `$XDG_CONFIG_HOME/omarchy-studio/session-park.list` (`#` starts a comment). The list is empty until you fill it.
2. Preview, then pause:

```bash
omarchy-studio session on --dry-run    # what would be paused
omarchy-studio session on              # freeze every eligible candidate
omarchy-studio session status          # paused, whitelisted, candidates
omarchy-studio session unpause example.service
omarchy-studio session whitelist add example.service     # never pause it; resumes it now if paused
omarchy-studio session whitelist list
omarchy-studio session whitelist remove example.service
omarchy-studio session off             # resume everything this tool paused
```

`<id>` is a systemd user unit name; a name without a suffix means `<name>.service`. Protected units (sound servers, safety watchers, agents, the desktop shell, the session's own unit) are never paused. The whitelist lives in `$XDG_CONFIG_HOME/omarchy-studio/session-whitelist.json`, state in `$XDG_STATE_HOME/omarchy-studio/session.state.json`.

### 5.9 omarchy-studio-rates

```bash
omarchy-studio rates status            # passive: clock.rate, force-rate, allowed-rates, quantum; warns on forced resampling
omarchy-studio rates render            # print the generic 10-studio-rates.conf
omarchy-studio rates apply --dry-run   # preview the write
omarchy-studio rates apply             # write ~/.config/pipewire/pipewire.conf.d/10-studio-rates.conf with a backup manifest
omarchy-studio rates undo --dry-run
omarchy-studio rates undo              # restore or remove the drop-in from the manifest
```

The drop-in takes effect at the next PipeWire start. The tool never restarts PipeWire and never edits live metadata.

### 5.10 omarchy-studio-freeze

Before a session or a release week:

```bash
omarchy-studio freeze snapshot-versions       # record all installed package versions
omarchy-studio freeze freeze --days 3 --dry-run
omarchy-studio freeze freeze --days 3         # record a 3 day freeze, print IgnorePkg / --ignore and snapper commands
omarchy-studio freeze status                  # expiry, held packages, drift, audio stack versions
omarchy-studio freeze bundle-diff             # newest snapshot against installed versions
omarchy-studio freeze bundle-diff --previous  # newest snapshot against the one before it
omarchy-studio freeze unfreeze                # remove the freeze state, print the undo commands
```

`--days` accepts 1 to 365 (default 7). Freezing again while frozen keeps the baseline and the later expiry. The freeze is advisory: nothing is held until you apply the printed `IgnorePkg` line or `--ignore` list yourself.

### 5.11 omarchy-studio-runtime

```bash
omarchy-studio runtime                         # text report; exit 1 on a BREAK finding
omarchy-studio runtime --json                  # JSON with the verdict (always exit 0)
omarchy-studio runtime --prefix-dir ~/.wine-daw --show-paths
omarchy-studio runtime --wine /usr/bin/wine --yabridgectl none
omarchy-studio runtime --orphan-age 300        # wineserver orphan threshold in seconds (default 120)
```

`WINEPREFIX` is audited too when set. `--prefix-dir` is repeatable. Paths are hidden unless you pass `--show-paths`, because prefix names often name vendors.

### 5.12 omarchy-studio-stems

```bash
omarchy-studio stems ~/Exports/song-stems                                # every *.wav / *.wave in the folder (not recursive)
omarchy-studio stems --rate 48000 --bits 24 --channels 2 ~/Exports/song-stems
omarchy-studio stems --tolerance-ms 5 kick.wav bass.wav                  # allow 5 ms length difference
omarchy-studio stems --json ~/Exports/song-stems > manifest.json         # delivery manifest
```

A line `DELIVERABLE: 0 error(s)` and exit 0 means the folder is ready to send. Warnings do not fail the run: silent stems, silent channels, and mixed bit depths or channel counts when you did not ask for one. Errors exit 1: mixed sample rates, a length difference above `--tolerance-ms`, a deviation from `--rate`, `--bits`, or `--channels`, clipping (peak at or above -0.1 dBFS), and empty, truncated, corrupt, or non-PCM files.

### 5.13 plugin-inventory and plugin-compat-db

```bash
omarchy-studio plugins                                   # same as plugins inventory
omarchy-studio plugins inventory --json --no-yabridge    # native plugins only
plugin-inventory --vst3-dir ~/vst3 --yabridgectl none     # override search dirs (each repeatable)
```

Other inventory flags: `--lv2-dir DIR`, `--clap-dir DIR`, `--vst2-dir DIR`, `--yabridgectl PATH`. Environment overrides: `PLUGIN_INVENTORY_LV2_DIRS`, `PLUGIN_INVENTORY_CLAP_DIRS`, `PLUGIN_INVENTORY_VST3_DIRS`, `PLUGIN_INVENTORY_VST2_DIRS`, `PLUGIN_INVENTORY_YABRIDGECTL`.

Pre-switch grading, before you move to a new Wine or yabridge version:

```bash
omarchy-studio plugins compat init
plugin-inventory --json | plugin-compat-db import-inventory              # or: import-inventory --file report.json
plugin-compat-db record --plugin synth-a --runtime wine-9.21 --grade green --loads --draws --audio
plugin-compat-db record --plugin synth-a --runtime wine-9.22 --grade amber --loads --note "click offset"
plugin-compat-db grade --runtime wine-9.22               # green / amber / red / untested summary
plugin-compat-db diff wine-9.21 wine-9.22                # regressions, improvements, unchanged
plugin-compat-db export-html --out ~/plugin-compat.html  # self-contained local status page
```

`record` also takes `--clicks`, `--keys`, and `--license STATE`. Plugin IDs are labels you choose. `--db PATH` picks another database (default `$XDG_DATA_HOME/omarchy-studio/plugin-compat.db`).

### 5.14 RME ADI-2 Pro module

```bash
~/.local/share/audio-doctor/modules/rme-adi2/detect          # exit 0 and one line when the device is on USB
~/.local/share/audio-doctor/modules/rme-adi2/status --json   # each placed piece, device, adi2 CLI
studio-keepalive status                                      # pulse state
studio-keepalive on                                          # read-only MIDI status pulse every 60 s
studio-keepalive off
```

From a checkout use `modules/rme-adi2/detect` and `modules/rme-adi2/status`. `install.sh` runs `enable` when the device is on USB at install time; run `omarchy-studio install` again if you plug it in later. `omarchy-studio undo` runs `disable`, which removes exactly what `enable` placed. Without the device every tool still runs and no RME error appears.

### 5.15 Omarchy shell bar widget

```bash
omarchy agent look plugin ./plugins/omarchy-studio      # preview without touching the live bar
```

Left click opens or closes the popup card; right click refreshes telemetry. The widget polls `omarchy-studio status --graph --json` and `pw-err-watch --once --json`, and drives `omarchy-studio-session status --json`, `on`, `off`, `unpause <id>`, `whitelist add <id>`, and `whitelist remove <id>`. The manifest id is the first-party `omarchy.studio`; `omarchy plugin validate` reserves `omarchy.*` for `$OMARCHY_PATH/shell/plugins/`, so a user install under `~/.config/omarchy/plugins/` needs a non-reserved id (G54).

## 6. Workflows

### No sound

1. `audio-doctor` and read the `VERDICT:` line.
2. If it names a stream that is not linked: `audio-doctor --fix`.
3. If it names a dead capture: `pw-err-watch --count 5` to see whether node errors climb.
4. If an app is silent after a PipeWire restart: `whatis --audio` and restart the app marked `stale`.
5. Config traps that break audio later: `config-audit`.

### New machine baseline

1. `./omarchy-studio install --first-run`
2. `omarchy-studio first-run` and apply the recommendations you want.
3. `omarchy-audio-audit --first-run` for the measured baseline (one sudo approval).
4. `systemctl --user enable --now omarchy-audio-watch.service` to track the machine over time.

### Before a recording session

1. `omarchy-studio rates status` (no forced resampling).
2. `omarchy-studio runtime` (Wine and yabridge healthy, no orphaned `wineserver`).
3. `omarchy-studio session on` to pause the opt-in background apps.
4. `footprint before-session`, then after loading the project `footprint with-project` and `footprint compare before-session with-project`.
5. After the session: `omarchy-studio session off`.

### Before a system update

1. `omarchy-studio freeze snapshot-versions`
2. Grade critical plugins on the current runtime with `plugin-compat-db record ...`.
3. Update, then `omarchy-studio freeze bundle-diff` to see audio stack drift.
4. Grade again on the new runtime and run `plugin-compat-db diff OLD NEW`.
5. During a project crunch use `omarchy-studio freeze freeze --days N` instead and apply the printed `IgnorePkg` line.

### Delivering stems

1. Export the stems into one folder.
2. `omarchy-studio stems --rate 48000 --bits 24 FOLDER`
3. Fix every error line, rerun until `DELIVERABLE: 0 error(s)`.
4. `omarchy-studio stems --json FOLDER > manifest.json` and send the manifest with the files.

### Remove everything

`omarchy-studio undo` (or `./uninstall.sh`). Edited files are kept and listed. Results in `~/.local/state/omarchy-studio/` stay.

## 7. JSON mode and exit codes (for agents and scripts)

Use `--json` and parse stdout. Usage errors go to stderr.

| Command | JSON form |
|---|---|
| `omarchy-studio` | `--json` in any position with any subcommand; `install --install-deps --json` requires `--dry-run` (exit 2 otherwise) |
| `audio-doctor` | `audio-doctor --json` (or `--audit --json`) |
| `config-audit` | `config-audit --json` |
| `whatis` | `whatis --json [PID\|NAME\|--gui\|--audio]` |
| `pw-err-watch` | `--once --json` or `--count N --json` for one report; no count streams JSON lines |
| `omarchy-audio-audit` | `status --json`, `report [ID] --json`; bare `--json` runs `status --json` |
| `omarchy-audio-watch` | `status --json`, `event "text" --json`, `report [OUT.html] --json`; bare `--json` runs `status --json` |
| `footprint` | `list --json`, `NAME --json`, `compare A B --json`; bare `--json` lists |
| `omarchy-studio-session` | `--json` before or after the command |
| `omarchy-studio-rates` | `--json` in any position |
| `omarchy-studio-freeze` | `--json` in any position |
| `omarchy-studio-runtime` | `--json` (always exit 0; read the verdict in the JSON) |
| `omarchy-studio-stems` | `--json PATH ...` prints the delivery manifest |
| `plugin-inventory` | `--json` |
| `plugin-compat-db` | `--json` with any command |
| `modules/rme-adi2/status` | `--json` |

Exit codes:

- `0` ok. `1` a finding, a failed step, or a runtime error. `2` bad usage, nothing was run.
- `omarchy-studio session`, `rates`, `freeze`, `runtime`, `stems`, and `plugins` return the delegated tool's exit code.
- `omarchy-studio-freeze`: drift is reported, not an error (exit 0).
- `omarchy-studio-runtime`: exit 1 only for a `BREAK` finding in text mode.
- `omarchy-studio-stems`: exit 0 means the delivery is clean (warnings allowed).
- `studio-keepalive status` exits 1 when the pulse runs but cannot reach the device.

Agent rules of thumb:

- Run `audio-doctor --json` first for any sound problem; it never changes anything.
- Use `--no-audio` (`omarchy-studio status`, `first-run`, `install --first-run`) when audio must not be touched.
- Use `--dry-run` before `session on`, `rates apply`, `rates undo`, `freeze freeze`, `freeze unfreeze`, and `install --install-deps`.
- Point `plugin-compat-db --db PATH` at a scratch file for tests.
