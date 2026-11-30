# audio-doctor

A diagnostics kit for PipeWire audio on Arch based systems (built for Omarchy Studio). It finds where sound stops, lints PipeWire and WirePlumber configuration, watches per-node PipeWire errors, and measures realtime audio fitness. It only diagnoses by default; it never changes audio settings or restarts PipeWire unless you explicitly ask.

## Quickstart

```bash
git clone https://github.com/KewkLW/audio-doctor && cd audio-doctor
./omarchy-studio install            # install into ~/.local/bin (no sudo) + hardware report
omarchy-studio status               # show installed tools, watch unit, modules, and hardware
omarchy-studio doctor               # ~3 s passive check: prints VERDICT: first, then config-audit
omarchy-studio undo                 # remove everything installed (keeps your saved data)
```

Make sure `~/.local/bin` is on your `PATH`. Every command supports `-h` / `--help` (exit 0 without touching audio or starting a run) and `--json` for machine-readable output.

**Alpha testers:** please test `omarchy-studio install`, `omarchy-studio status`, `omarchy-studio doctor`, `omarchy-audio-audit --quick`, and `omarchy-studio undo`, and share any traceback, missing dependency, unexpected warning, or generated HTML report.

**Full guide: [docs/FEATURES-AND-USAGE.md](docs/FEATURES-AND-USAGE.md)** covers every tool, the recent improvements, step by step usage for each command, common workflows, and the JSON and exit code contract for agents.

## Features and recent improvements

Features:

- **Diagnose:** `audio-doctor` (hop by hop signal check, `VERDICT:` first), `config-audit` (PipeWire and WirePlumber drop-in lint), `whatis` (real app behind a process, stale clients), `pw-err-watch` (per node `ERR` counters and graph driver).
- **Measure and monitor:** `omarchy-audio-audit` (realtime fitness report), `omarchy-audio-watch` (30 s background sampler), `footprint` (before and after snapshots).
- **Studio tools:** `omarchy-studio-session` (Paused Background Apps with whitelist), `omarchy-studio-rates` (resampling audit and rates drop-in), `omarchy-studio-freeze` (advisory update freeze and version drift), `omarchy-studio-runtime` (Wine and yabridge health), `omarchy-studio-stems` (stem delivery validator), `plugin-inventory` and `plugin-compat-db` (private plugin scan and pre-switch grader).
- **Hardware and desktop:** `modules/rme-adi2` (RME ADI-2 Pro checks, Pro Audio rule, `studio-keepalive`) and `plugins/omarchy-studio/` (Omarchy shell QML bar widget).

Recent improvements:

- Phase 0.5 unified CLI: `omarchy-studio` install, undo, status, detect, first-run, doctor, update, and one front end for every studio tool.
- Strict `--json` across all tools, with documented exit codes.
- G24 dead-capture BREAK detection in `audio-doctor`.
- Paused Background Apps with a persistent whitelist, and the QML bar UI to control it.
- PipeWire resampling audit, Wine and yabridge runtime health audit, plugin compat DB with pre-switch grader, studio update freeze, and stem delivery validator.
- Docker clean-install proof in a fresh Arch container (`tests/docker-clean-install.sh`).

## omarchy-studio

`omarchy-studio` is the single front end for installing, checking, and removing the kit.

| Command | What it does |
|---|---|
| `omarchy-studio install [--start\|--no-start] [--force] [--link] [--first-run [--no-audio]] [--install-deps [--dry-run]]` | Runs `install.sh` from this checkout (no sudo by default), then prints the first-run hardware report. A fresh install records bundled migrations as applied so `update` shows none pending. `--first-run` prints the full hardware plus baseline report after install (`--no-audio` skips PipeWire). `--install-deps` installs missing required Arch packages first with one `sudo pacman -S --needed ...` call; add `--dry-run` to print that command without running anything. |
| `omarchy-studio undo` | Runs `uninstall.sh`: removes everything `install.sh` placed and keeps your data in `~/.local/state/omarchy-studio/`. |
| `omarchy-studio status [--graph] [--no-audio]` | Shows what is installed (manifest, commands, watch unit, modules), the detected hardware, and the `graph` object (`quantum`, `rate`, `force_quantum`, `force_rate`, `allowed_rates`, `latency_ms`, `dsp_load`). Plain `status` runs no PipeWire tool and sets every `graph` value to `null`. `--graph` reads it live with one passive `pw-metadata -n settings 0` and one `pw-top -b -n 2` (read-only, plays nothing, ~1 s). `--no-audio` skips PipeWire tools and forces all `graph` values to `null` (wins over `--graph`). |
| `omarchy-studio detect` | Runs the read-only first-run hardware report: audio interfaces, CPU P-core / E-core topology, and GPU. |
| `omarchy-studio first-run [--no-audio]` | Read-only hardware report plus baseline recommendations (CPU governor, kernel preemption, threaded interrupts, realtime limits, USB power, power tuners, NVIDIA driver, PipeWire graph buffer size). Plays nothing. Reads the live graph clock with one passive `pw-metadata -n settings 0`; `--no-audio` reads `/proc`, `/sys`, and config files only (no PipeWire tool, safe under an audio hold). Names `omarchy-audio-audit --first-run` as the next step without starting it. |
| `omarchy-studio doctor [--audit]` | Runs `audio-doctor` (passive live diagnosis, plays nothing) then `config-audit`. `--audit` runs `config-audit` only. |
| `omarchy-studio update [--apply]` | Shows version, git state against the local upstream ref (no fetch, no pull), and the migration registry. `--apply` runs pending migrations. |
| `omarchy-studio session ...` | Runs `audit/omarchy-studio-session` with the rest of the line: `status`, `on`, `off`, `unpause <id>`, `whitelist list\|add\|remove` (`--dry-run` where the tool accepts it). `omarchy-studio session --help` prints the tool's usage. |
| `omarchy-studio rates ...` | Runs `audit/omarchy-studio-rates` with the rest of the line: `status`, `render`, `apply [--dry-run]`, `undo [--dry-run]`. |
| `omarchy-studio freeze ...` | Runs `audit/omarchy-studio-freeze` with the rest of the line: `status`, `freeze [--days N] [--dry-run]`, `unfreeze [--dry-run]`, `snapshot-versions`, `bundle-diff [--previous]`. |
| `omarchy-studio runtime ...` | Runs `audit/omarchy-studio-runtime` with the rest of the line (read-only Wine and yabridge audit). `omarchy-studio runtime --help` prints its options. |
| `omarchy-studio stems ...` | Runs `audit/omarchy-studio-stems` with the rest of the line (read-only stem validator). `omarchy-studio stems --help` prints its options. |
| `omarchy-studio plugins [inventory\|compat] ...` | `inventory` (the default) runs `audit/plugin-inventory`; `compat` runs `audit/plugin-compat-db`. `omarchy-studio plugins inventory --help` and `omarchy-studio plugins compat --help` print their usage. |
| `omarchy-studio help` | Prints usage and exits 0 (same as `-h` / `--help`, accepted before or after a command). |

Pass `--json` in any position for machine-readable JSON on stdout (with `install --install-deps`, `--json` requires `--dry-run` and exits `2` otherwise). Exit codes: `0` ok, `1` finding or failed step, `2` bad usage (nothing was run). `status`, `detect`, `first-run`, `doctor`, and `update` never change audio settings.

`session`, `rates`, `freeze`, `runtime`, `stems`, and `plugins` hand every word after the subcommand to the kit tool unchanged; a `--json` or `-h` / `--help` given before the subcommand is passed on too. The tool's exit code becomes `omarchy-studio`'s, and the tool does exactly what its own `--help` says. `omarchy-studio` uses the tool next to its checkout (`audit/`), else the installed command of the same name on `PATH`. `undo` never uses sudo; `install` uses sudo only for the single `sudo pacman -S --needed ...` call of `--install-deps` without `--dry-run`.

## The tools

| Command | What it does |
|---|---|
| `omarchy-studio` | Single front end for `install`, `undo`, `status`, `detect`, `first-run`, `doctor`, and `update`, plus the delegating `session`, `rates`, `freeze`, `runtime`, `stems`, and `plugins` subcommands. |
| `audio-doctor` | Walks the audio chain (services, hardware, routing, real signal levels, dead-capture detection, optional device state, stale apps) and prints `VERDICT:` first. Takes ~3 s, passive by default. Start here for any "no sound" problem. |
| `config-audit` | Reads every PipeWire and WirePlumber drop-in via `spa-json-dump` and compares it with the running graph. Reports config traps that break audio later (loopbacks that never relink, missing targets, files that do not parse). |
| `whatis` | Names the real app behind a generic process name (browser web apps, Wine/Proton, AppImage, Electron, Flatpak, scripts) and flags apps that lost audio after a PipeWire restart. |
| `omarchy-audio-audit` | Measures realtime fitness: timer latency with and without CPU sleep states, xruns per buffer size, power settings, and disk wake latency. Writes `audit.json` and `report.html`. Full run ~12 min, `--quick` ~4 min. `status` and `report [ID]` inspect saved runs read-only (no audio, no sudo). |
| `omarchy-audio-watch` | Background monitor: every 30 s it logs CPU, NVMe, PipeWire xruns, and NVIDIA GPU metrics if present. Supports `run [--interval 30]`, `status`, `event "text"`, and `report [OUT.html] [--since 'YYYY-MM-DD HH:MM']`. Runs as a user service once started. |
| `footprint` | `footprint NAME [--secs 30]` snapshots CPU, memory, threads, and the PipeWire graph; `footprint compare A B` shows the delta (for example before and after loading a DAW project); `footprint list` (or `status`) lists saved snapshots. |
| `audit/pw-err-watch` | Read-only per-node PipeWire `ERR` watcher backed by `pw-top -b -n 2`. Skips unmeasured rows (`W/Q` of `???` or `---`) so initial frames never cause fake `ERR=0` resets, re-baselines cleanly when nodes vanish and reappear, and gates RME nodes on `modules/rme-adi2/detect`. Each poll also reports the active graph `driver` object (`name`, `id`, `quantum`, `rate`, `latency_ms`, `dsp_load`, `busy_over_quantum`, `xruns`) from the last measured frame when present; counted reports also carry the last poll's `driver`. Options: `--once`, `--count N`, `--interval SECS` (default `2.0`), `--json`. |
| `audit/plugin-inventory` | Read-only Linux native (LV2, CLAP, VST3, VST2) and bridged Windows (`yabridgectl status`) plugin scanner. Never launches Wine, loads plugins, plays audio, or writes files. Emits privacy-safe aggregate counts and path categories (never raw user paths or plugin names). Options: `--json`, `--no-yabridge`, `--lv2-dir DIR`, `--clap-dir DIR`, `--vst3-dir DIR`, `--vst2-dir DIR`, `--yabridgectl PATH` (or `none`). |
| `audit/omarchy-studio-session` | Pause and resume opt-in background apps (systemd user units) during a studio session using the cgroup freezer (`systemctl --user freeze` / `thaw`; nothing is stopped or killed). Commands: `status`, `on`, `off`, `unpause <id>`, `whitelist list`, `whitelist add <id>`, `whitelist remove <id>`. Options: `--json`, `--dry-run`, `-h` / `--help`. Reads candidates from `$XDG_CONFIG_HOME/omarchy-studio/session-park.list`, writes whitelist to `$XDG_CONFIG_HOME/omarchy-studio/session-whitelist.json` and state to `$XDG_STATE_HOME/omarchy-studio/session.state.json`. Protected units (sound servers, safety watchers, agents, desktop shell, own unit) are never paused. |
| `audit/omarchy-studio-rates` | PipeWire sample-rate resampling audit and generic drop-in manager. Commands: `status` (passively reads `clock.force-rate` and `clock.allowed-rates` via `pw-metadata -n settings 0` and warns if `force-rate` forces resampling), `render` (prints the generic `10-studio-rates.conf` for 44100/48000/88200/96000/176400/192000 Hz with no `force-rate`), `apply [--dry-run]` (writes `$XDG_CONFIG_HOME/pipewire/pipewire.conf.d/10-studio-rates.conf` with backup manifest `$XDG_STATE_HOME/omarchy-studio/rates-manifest.json`), `undo [--dry-run]`. Options: `--json`, `--dry-run`, `-h` / `--help`. Never restarts PipeWire or modifies live metadata. |
| `audit/plugin-compat-db` | Local SQLite plugin compatibility database and pre-switch grader. Read-only toward the system (never launches Wine, never loads plugins, plays no audio). Commands: `init`, `import-inventory [--file PATH]`, `record --plugin ID --runtime VER --grade green\|amber\|red [--loads] [--draws] [--clicks] [--keys] [--audio] [--license STATE] [--note TEXT]`, `grade [--runtime VER]`, `diff VER1 VER2`, `export-html --out PATH`. Options: `--json`, `--db PATH` (default `$XDG_DATA_HOME/omarchy-studio/plugin-compat.db`), `-h` / `--help`. |
| `audit/omarchy-studio-freeze` | Studio-safe update freeze and version-bundle audit. Commands: `status` (timed advisory freeze, expiry, held packages, drift since the freeze, and installed audio-stack versions: kernel, pipewire, wireplumber, wine, yabridge, nvidia), `freeze [--days N] [--dry-run]` (records a timed freeze, default 7 days, 1 to 365, in `$XDG_STATE_HOME/omarchy-studio/freeze.state.json` and prints the pacman `IgnorePkg` / `--ignore` and snapper pre/post commands for you to run; freezing again while frozen keeps the baseline and the later expiry), `unfreeze [--dry-run]` (removes the state and prints the undo commands), `snapshot-versions` (records all installed package versions under `$XDG_STATE_HOME/omarchy-studio/version-snapshots/`), `bundle-diff [--previous]` (compares the newest snapshot with installed versions, or with the snapshot before it, and flags audio-stack drift). Options: `--json` and `-h` / `--help` (any position), `--dry-run` (after `freeze` or `unfreeze`). Never edits `/etc/pacman.conf`, never runs sudo, snapper, or a pacman transaction; it runs only `pacman -Q` and `uname -r`. Exit: `0` ok (drift is reported, not an error), `1` error (pacman unreadable, corrupt state, no snapshot to compare), `2` bad usage. Also `omarchy-studio freeze ...`. |
| `audit/omarchy-studio-runtime` | Read-only Wine and yabridge runtime audit: versions (and the known broken yabridge <= 5.1.1 with Wine >= 9.22 click offset pair), yabridge config, Wine prefix layout and health, and stuck or orphaned `wineserver` processes. Never launches Wine (only `wine --version`), never changes a prefix, package, or file, plays no audio. Options: `--json`, `--wine PATH`, `--yabridgectl PATH` (`none` = treat as absent), `--prefix-dir DIR` (repeatable; `WINEPREFIX` is also audited when set), `--show-paths` (list prefix paths with `~` for your home; off by default because prefix names often name vendors), `--orphan-age SECONDS` (default `120`), `-h` / `--help`. Exit: `0` audit done with no `BREAK` finding (always `0` with `--json`, which carries the verdict), `1` a `BREAK` finding in text mode, `2` usage error. Also `omarchy-studio runtime ...`. |
| `audit/omarchy-studio-stems` | Read-only stem delivery validator and manifest generator: `audit/omarchy-studio-stems [options] PATH [PATH ...]`, where PATH is a directory (every `*.wav` / `*.wave` in it, not recursive) or a WAV file. Checks sample rate consistency, bit depth, channel count, length alignment, peak and RMS dBFS per stem, clipping (peak >= -0.1 dBFS), silent stems and silent channels, and empty, truncated, corrupt, or non-PCM files. Options: `--json` (delivery manifest), `--rate HZ`, `--bits N` (8, 16, 24, or 32), `--channels N` (each deviation is an error), `--tolerance-ms MS` (allowed length difference, default `0`: stems must match to the sample), `-h` / `--help`. Never plays audio or modifies a file. Exit: `0` delivery clean (warnings allowed), `1` errors found or nothing readable, `2` bad usage. Also `omarchy-studio stems ...`. |
| `plugins/omarchy-studio/` | Native Omarchy shell QML bar widget and popup card (`omarchy.studio`) showing live PipeWire graph telemetry (`omarchy-studio status --graph --json`, `pw-err-watch --once --json`), Session Mode toggle, and Paused Background Apps with Unpause and Whitelist controls (`omarchy-studio-session`). Staged in-repo; preview with `omarchy agent look plugin ./plugins/omarchy-studio`. Note (G54): `manifest.json` uses the first-party `omarchy.studio` id (`omarchy.*` is reserved by `omarchy plugin validate` for first-party plugins in `$OMARCHY_PATH/shell/plugins/`, whereas user-installed plugins in `~/.config/omarchy/plugins/` require a non-reserved id). |

All commands accept `-h` / `--help` (exit 0 without running) and reject unknown flags with usage on stderr (exit 2). Run without options, `audio-doctor` and `config-audit` only read and measure; `--fix` (both) relinks streams whose target is present, `--secs N` (`audio-doctor`) sets the metering window (default `1.0`), and `--tone` (`audio-doctor`) plays a quiet test tone.

## Machine-readable output (`--json`)

Every kit command supports `--json` on stdout:

```bash
omarchy-studio --json status                        # also works with install, undo, detect, first-run, doctor, update (graph values are null without --graph)
omarchy-studio status --graph --json                # status JSON with passive live graph read (pw-metadata + pw-top; --no-audio forces null graph values)
omarchy-studio first-run --no-audio --json          # read-only hardware + baseline JSON without calling PipeWire
omarchy-studio install --install-deps --dry-run --json  # missing required packages + pacman command JSON (no sudo)
audio-doctor --json                                 # full hop-by-hop JSON report (or --audit --json)
config-audit --json                                 # drop-in list + findings JSON
whatis --json                                       # defaults to --audio; also accepts PID|NAME, --gui, --audio
omarchy-audio-audit status --json                   # saved audit summary (bare --json runs status --json)
omarchy-audio-audit report [ID] --json              # JSON summary of latest or named audit
omarchy-audio-watch status --json                   # watcher status + latest sample (bare --json runs status --json)
omarchy-audio-watch report [--since ...] --json     # JSON summary (optionally also writes OUT.html)
omarchy-audio-watch event "note" --json             # append event marker and print JSON
footprint list --json                               # list snapshots (bare --json runs list --json; also NAME / compare A B)
audit/pw-err-watch --once --json                    # single JSON report with optional driver object (--count N for N polls; omit for streaming JSON lines)
audit/plugin-inventory --json                       # read-only native + yabridge plugin inventory JSON (--no-yabridge skips yabridgectl)
audit/omarchy-studio-session status --json          # paused items, whitelisted items, and candidates (also on, off, unpause, whitelist; supports --dry-run)
audit/omarchy-studio-rates status --json            # passive PipeWire rate audit + drop-in state (also render, apply --dry-run, undo --dry-run)
audit/plugin-compat-db grade --json                 # green/amber/red/untested summary (also init, import-inventory, record, diff, export-html; accepts --db PATH)
audit/omarchy-studio-freeze status --json           # freeze state, drift, and audio-stack versions (also freeze, unfreeze, snapshot-versions, bundle-diff)
audit/omarchy-studio-runtime --json                 # Wine + yabridge runtime audit with verdict (always exit 0 with --json)
audit/omarchy-studio-stems --json DIR               # stem delivery manifest for every WAV in DIR (also --rate, --bits, --channels, --tolerance-ms)
omarchy-studio freeze status --json                 # same as audit/omarchy-studio-freeze status --json (also session, rates, runtime, stems, plugins [inventory|compat])
```

## Dead-capture detection (G24)

`audio-doctor` distinguishes a stalled or restarting PCM capture stream from ordinary silence (`SILENT`, peak below `-90 dBFS`):

- During metering, `audio-doctor` checks PipeWire nodes stuck in `ERROR` state and samples `pw-record` byte counts midway through the `--secs` window.
- If a capture exits early, logs a capture error, records 0 bytes, stalls without advancing, or advances far below the expected frame rate, `audio-doctor` raises a `[BREAK] capture` finding, displays `DEAD (capture stalled)` in the level column, and records `capture_status: "dead_capture"` with `capture_frames` and `capture_reason` in `--json`.
- Pair this with `audit/pw-err-watch --once` (or `--count 5`) to see whether per-node PipeWire `ERR` counters are climbing.

## Install

`omarchy-studio install` runs `./install.sh` and then prints the first-run hardware report (add `--first-run` for the full hardware plus baseline recommendations report, or `--first-run --no-audio` to skip PipeWire). `./install.sh` needs no sudo and never installs packages. On a fresh install (when neither the install manifest nor `~/.local/state/omarchy-studio/migrations/` existed before the run), `omarchy-studio install` records all bundled migrations as applied in `~/.local/state/omarchy-studio/migrations/` once the manifest is written, without running them, so `omarchy-studio update` reports nothing pending (this also happens if `install.sh` exits 1 after placing the kit, for example due to a missing required tool). Reinstalls, upgrades, and reinstalls after `omarchy-studio undo` (which keeps `~/.local/state/omarchy-studio/`) are not fresh installs, so pending migrations stay pending for `omarchy-studio update --apply`.

`./install.sh` places:

- `omarchy-studio` in `~/.local/bin/omarchy-studio` (always a symlink to this checkout so it can find `install.sh` and `uninstall.sh`)
- the kit commands (`audio-doctor`, `config-audit`, `whatis`, `omarchy-audio-audit`, `omarchy-audio-watch`, `footprint`, `pw-err-watch`, `plugin-inventory`, `omarchy-studio-session`, `omarchy-studio-rates`, `omarchy-studio-freeze`, `omarchy-studio-runtime`, `omarchy-studio-stems`, `plugin-compat-db`) in `~/.local/bin` (copies; `--link` makes symlinks to the checkout instead)
- `omarchy-audio-watch.service` in `~/.config/systemd/user/`, installed but **not started**
- the agent skill in `~/.claude/skills/audio-doctor/SKILL.md` (only used by Claude Code; harmless otherwise)
- the device modules from `modules/` in `~/.local/share/audio-doctor/modules/`
- a manifest of all of the above in `~/.local/share/audio-doctor/install-manifest`

Every tool in `audit/` can also be run directly from the checkout (for example `./audit/pw-err-watch` or `./audit/omarchy-studio-freeze`). `plugins/omarchy-studio/` is staged in the checkout and does not modify `~/.config/omarchy/plugins/` automatically; preview it with `omarchy agent look plugin ./plugins/omarchy-studio` (G54: `manifest.json` uses the first-party `omarchy.studio` id reserved by `omarchy plugin validate` for `$OMARCHY_PATH/shell/plugins/`, while user-installed plugins use a non-reserved id).

`install.sh` honours `XDG_CONFIG_HOME` and `XDG_DATA_HOME`. `--bindir DIR` puts the commands in `DIR` instead (device modules are told the bin dir via `XDG_BIN_HOME`). If a file it wants to place already exists and was not placed by it, or was placed by it and changed since, it leaves that file alone, says so, and exits 1 (`--force` replaces it). A module whose files were not all placed by this run is not run at all. If a required tool is missing it still installs, prints the `pacman` package to add, and exits 1.

It ends with `Done.` and exit 0 only when everything was placed (and, with `--start`, the service started). Otherwise it lists what failed or was left alone, says `Install INCOMPLETE`, and exits 1; what it did place is in the manifest, so `omarchy-studio undo` / `./uninstall.sh` still removes it.

To start the background watch service, answer yes at the prompt, pass `--start`, or later run:

```bash
systemctl --user enable --now omarchy-audio-watch.service
```

### Dependencies

The installer checks these and prints the `pacman` command for anything missing. `./install.sh --check` runs only the check. To preview the package install command through `omarchy-studio` without running sudo or installing anything, run `omarchy-studio install --install-deps --dry-run` (also accepts `--json`). To install missing required Arch packages before running `install.sh`, run `omarchy-studio install --install-deps` (executes one `sudo pacman -S --needed ...` call; if nothing is missing, it skips sudo).

| Needed for | Commands | Arch package |
|---|---|---|
| everything (required) | `python3` | `python` |
| everything (required) | `pw-cli`, `pw-dump`, `pw-top`, `pw-metadata`, `pw-link`, `spa-json-dump` | `pipewire` |
| everything (required) | `pw-cat`, `pw-play`, `pw-record` | `pipewire-audio` |
| everything (required) | `wpctl` | `wireplumber` |
| everything (required) | `pactl` | `libpulse` |
| device detection (required) | `lsusb` | `usbutils` |
| the audit (required) | `cyclictest` | `rt-tests` |
| the audit (optional) | `rtla` | no Arch repo package; AUR, or build from kernel source `tools/tracing/rtla` |
| the audit (optional) | `turbostat` | `turbostat` |
| the audit (optional) | `stress-ng` | `stress-ng` |
| the audit (optional) | `lspci` | `pciutils` |
| CPU temp fallback (optional) | `sensors` | `lm_sensors` |
| `audio-doctor --tone` (optional) | `ffmpeg` | `ffmpeg` |

## Uninstall

```bash
omarchy-studio undo
```

You can also run `./uninstall.sh` directly from the checkout. It stops and disables the watch service, runs `disable` for each module it installed (only when that `disable` is still the file it placed), then removes the files in the manifest (the installed commands, the `omarchy-studio` link, Python bytecode, the unit, the skill, and the modules). Files you edited after install are kept and listed. If a module's `disable` fails, that module's installed copy stays, the manifest is rewritten to what remains on disk, and it exits 1; fix the cause and run `omarchy-studio undo` again. It never deletes your results in `~/.local/state/omarchy-studio/` (audit reports, watch logs, footprints) or any report you saved elsewhere.

## What the kit changes on your system

By default, nothing beyond the installed files listed above. Installing does not start any service, change any setting, or restart PipeWire.

Actions that change runtime state only happen when you explicitly invoke them:

- `audio-doctor --fix` and `config-audit --fix` relink app streams whose target exists but is not linked.
- `audio-doctor --tone` plays a quiet 440 Hz tone (at -30 dBFS) into the default output.
- `omarchy-audio-audit` tests PipeWire buffer sizes one at a time during its sweep and restores the original value on every exit path. It plays a silent stream and adds CPU load (`stress-ng`) while it measures. It refuses the sweep while a DAW is connected.
- The watch service, once started, samples every 30 s at low priority and writes to `~/.local/state/omarchy-studio/watch/`.
- A device module that detects its device at install time places its config drop-ins. New PipeWire configuration takes effect at the next PipeWire start; nothing in the kit restarts PipeWire. `omarchy-studio undo` / `uninstall.sh` removes those pieces.
- `audit/omarchy-studio-session` freezes and thaws only opt-in systemd user units listed in `$XDG_CONFIG_HOME/omarchy-studio/session-park.list` when you run `on`, `off`, `unpause`, or `whitelist add` / `remove`, and stores its whitelist and state under `$XDG_CONFIG_HOME/omarchy-studio/` and `$XDG_STATE_HOME/omarchy-studio/`. It never stops or kills units, never pauses protected units, never uses sudo, and never touches PipeWire.
- `audit/omarchy-studio-rates apply` writes `$XDG_CONFIG_HOME/pipewire/pipewire.conf.d/10-studio-rates.conf` and a backup manifest in `$XDG_STATE_HOME/omarchy-studio/rates-manifest.json`; `undo` restores or removes it. Neither restarts PipeWire or modifies live metadata.
- `audit/omarchy-studio-freeze` writes only under `$XDG_STATE_HOME/omarchy-studio/` (`freeze.state.json` on `freeze`, removed on `unfreeze`; snapshots in `version-snapshots/` on `snapshot-versions`); `--dry-run` writes nothing. The freeze is advisory: nothing is held until you apply the printed `IgnorePkg` line or `--ignore` list yourself. It never edits `/etc/pacman.conf` and never runs sudo, snapper, or a pacman transaction.
- `audit/omarchy-studio-runtime` and `audit/omarchy-studio-stems` change nothing: they only read (`runtime` runs `wine --version` and `yabridgectl --version`, never Wine programs; `stems` reads WAV files and plays nothing).
- `audit/plugin-compat-db` writes only its SQLite database (default `$XDG_DATA_HOME/omarchy-studio/plugin-compat.db`) on `init`, `import-inventory`, and `record`, plus the requested HTML file on `export-html --out PATH`. It never launches Wine, loads plugins, or touches audio.

## The one sudo prompt

`omarchy-audio-audit` uses sudo once per run for its read-only root latency probes: `cyclictest`, `rtla` timerlat, `turbostat`, and `lspci` (to read PCIe power states). The root helper only measures; it changes nothing.

- **Interactive terminal (default):** runs `sudo -v` once on your terminal so you can enter your password (or use PAM push / fingerprint), then launches the root helper without prompting again.
- **Unattended modes:** `--sudo ntfy` uses non-interactive PAM push approval; `--sudo keyring` reads the password from the desktop keyring via `secret-tool`.
- **No sudo:** `omarchy-audio-audit --no-root` skips the root probes on purpose. If sudo is cancelled or fails, the audit skips the root probes, notes it in the report, and still runs everything else.

The only other sudo path in the kit is the opt-in `omarchy-studio install --install-deps` (without `--dry-run`), which runs a single `sudo pacman -S --needed ...` call when required Arch packages are missing. Default `omarchy-studio install`, `--install-deps --dry-run`, `omarchy-studio undo`, `./install.sh`, `./uninstall.sh`, and all other kit commands never use sudo.

## With or without an RME ADI-2 Pro

Everything works on any PipeWire system. The RME ADI-2 Pro module adds hardware checks only when the device is present on USB.

- Without the device: every tool runs; RME checks and RME nodes in `audit/pw-err-watch` are skipped and no RME errors appear.
- With the device: `audio-doctor` reads device state (mute, volume, output source, faults) and `omarchy-audio-audit` checks auto-standby. Both use the separate `adi2` CLI from [adi2-control](https://github.com/KewkLW/adi2-control) when installed on your `PATH`.
- The RME module in `modules/rme-adi2/` is enabled by `install.sh` when the device is plugged in at install time (run `omarchy-studio install` again if you plug it in later). Its `studio-keepalive` helper uses a fail-safe read-only MIDI status pulse and never modifies `device.auto_standby`.

## Testing

```bash
tests/install-roundtrip.sh [cycles]
python3 -I tests/test_cli_safety.py
python3 -I tests/test_json_output.py
python3 -I tests/test_audio_doctor_hardening.py
python3 -I tests/test_omarchy_studio.py
python3 -I tests/test_graph_telemetry.py
python3 -I tests/test_plugin_inventory.py
python3 -I tests/test_session_backend.py
python3 -I tests/test_studio_rates.py
python3 -I tests/test_plugin_compat_db.py
python3 -I tests/test_studio_freeze.py
python3 -I tests/test_studio_runtime.py
python3 -I tests/test_studio_stems.py
```

`tests/install-roundtrip.sh` installs into throwaway `HOME` directories under `/tmp`, verifies manifests, runs installed commands in safe no-audio modes, tests failure and interrupt paths, uninstalls cleanly, and proves your real home install is untouched. The Python suites test `--help`, unknown flags, `--json` output, G24 dead-capture classification, `pw-err-watch` parsing, re-baselining, and `driver` telemetry, `omarchy-studio` subcommands and `status --graph`, `audit/plugin-inventory` scanning and privacy filtering, `audit/omarchy-studio-session` freeze/thaw, protection, and whitelist handling, `audit/omarchy-studio-rates` resampling audit and manifest-backed drop-in apply/undo, `audit/plugin-compat-db` SQLite grading, diffs, and HTML export, `audit/omarchy-studio-freeze` freeze state, snapshots, and bundle diffs, `audit/omarchy-studio-runtime` version, prefix, and wineserver checks, `audit/omarchy-studio-stems` WAV validation and manifests, and RME gating offline.

## License

MIT, see `LICENSE`.
