---
name: audio-doctor
description: Diagnose "no sound" / audio problems on this machine fast. Run `audio-doctor` FIRST for any "I don't hear X", "no audio", "sound stopped", "YT is silent", headphones/interface silent, wrong output, crackle-free-but-silent, or after touching PipeWire/WirePlumber config. It meters real signal at every hop (app stream -> sink -> loopback -> hardware sink -> optional RME ADI-2 device state), detects dead/stalled capture streams (G24), and names the first broken hop in ~3 s.
---

# audio-doctor

`audio-doctor` (installed in `~/.local/bin`) walks the PipeWire audio chain and prints `VERDICT:` first.

```
audio-doctor                 # always start here (~3 s, passive, no sound made)
audio-doctor --app youtube   # one app's streams only (matches app or tab/media name)
audio-doctor --secs 2.0      # metering window in seconds (default 1.0)
audio-doctor --tone          # ALSO plays a quiet -30 dBFS 440 Hz tone into the default sink; tell the user first
audio-doctor --json          # machine-readable JSON output
audio-doctor --fix           # relink streams/loopbacks whose target is back but unlinked, then diagnose
audio-doctor --audit         # config audit only (= `config-audit`; accepts --json)
audio-doctor -h | --help     # usage without running a check
```

## omarchy-studio: single front end

`omarchy-studio` (symlinked into `~/.local/bin/omarchy-studio` by `install.sh`) wraps install, undo, status, hardware detection, first-run baseline, doctor, and update, and delegates `session`, `rates`, `freeze`, and `plugins` to the kit tools. Pass `--json` in any position for JSON on stdout.

```
omarchy-studio install [--start|--no-start] [--force] [--link] [--first-run [--no-audio]] [--install-deps [--dry-run]]
                                                                 # install.sh (no sudo by default) + hardware report
omarchy-studio install --first-run [--no-audio] [--json]         # install + full hardware and baseline report
omarchy-studio install --install-deps --dry-run [--json]         # print missing required pacman command; runs nothing, no sudo
omarchy-studio undo                                              # run uninstall.sh (keeps ~/.local/state/omarchy-studio/)
omarchy-studio status [--graph] [--no-audio] [--json]            # installed state, hardware, and graph object (nulls unless --graph)
omarchy-studio detect [--json]                                   # read-only hardware report: audio, CPU P/E topology, GPU
omarchy-studio first-run [--no-audio] [--json]                   # hardware + read-only baseline recs (plays nothing; names audit)
omarchy-studio doctor [--audit] [--json]                         # passive audio-doctor then config-audit (--audit: config only)
omarchy-studio update [--apply] [--json]                         # version, local git state (no fetch/pull), migrations
omarchy-studio session ...                                       # = audit/omarchy-studio-session ... (status, on, off, unpause ID, whitelist list|add|remove)
omarchy-studio rates ...                                         # = audit/omarchy-studio-rates ... (status, render, apply, undo)
omarchy-studio freeze ...                                        # = audit/omarchy-studio-freeze ... (status, freeze, unfreeze, snapshot-versions, bundle-diff)
omarchy-studio plugins [inventory|compat] ...                    # inventory (default) = audit/plugin-inventory; compat = audit/plugin-compat-db
omarchy-studio help | -h | --help                                # usage without running
```

- `session`, `rates`, `freeze`, and `plugins` pass every word after the subcommand to the tool unchanged (a `--json` or `-h` / `--help` before the subcommand is passed on too) and return the tool's exit code. They use the tool in the checkout's `audit/`, else the installed command of the same name on `PATH`. `omarchy-studio session --help`, `rates --help`, `freeze --help`, `plugins inventory --help`, and `plugins compat --help` print the tool's own usage.
- There is no `omarchy-studio runtime` or `omarchy-studio stems` (exit 2, unknown command). Run `audit/omarchy-studio-runtime` and `audit/omarchy-studio-stems` from the checkout; `install.sh` does not install them.

- `status` always includes the `graph` object (`quantum`, `rate`, `force_quantum`, `force_rate`, `allowed_rates`, `latency_ms`, `dsp_load`). Plain `status` runs no PipeWire tool and sets every `graph` value to `null`. `status --graph` reads it live with one passive `pw-metadata -n settings 0` and one `pw-top -b -n 2` (read-only, plays nothing, ~1 s; missing values stay `null`). `--no-audio` skips PipeWire tools and forces all `graph` values to `null` (wins over `--graph`).
- `first-run` is read-only and plays nothing: by default it adds one passive `pw-metadata -n settings 0` read for the live graph clock; `--no-audio` reads `/proc`, `/sys`, and config files only (no PipeWire tool, safe under an audio hold). It names `omarchy-audio-audit --first-run` as the next step and never starts it.
- Fresh-install migration marking: when neither the install manifest nor `~/.local/state/omarchy-studio/migrations/` existed before `omarchy-studio install`, bundled migrations are recorded as applied once the manifest is written (even if `install.sh` exits 1 after placing the kit), without running them, so `omarchy-studio update` shows none pending. Reinstalls, upgrades, and reinstalls after `undo` (which keeps `~/.local/state/omarchy-studio/`) are not fresh installs, so pending migrations remain pending for `omarchy-studio update --apply`.
- Exit codes: `0` ok, `1` finding or failed step, `2` bad usage (nothing run). `status`, `detect`, `first-run`, `doctor`, and `update` never change audio settings. `undo` never uses sudo; `install` uses sudo only for the single `sudo pacman -S --needed ...` call of `--install-deps` without `--dry-run` (with `--json`, `--install-deps` requires `--dry-run`, exit 2 otherwise).

## config-audit: catch config traps before they break audio

`config-audit` (folded into every `audio-doctor` run as hop `config`) reads every PipeWire/WirePlumber drop-in (`/usr/share`, `/etc`, `~/.config`) via `spa-json-dump` and compares it with the running graph. Run it after ANY PipeWire/WirePlumber config change.

```
config-audit                 # read-only lint of PipeWire/WirePlumber drop-ins
config-audit --json          # machine-readable JSON output
config-audit --fix           # relink live streams whose target is present
config-audit -h | --help     # usage without running a check
```

| check | flags | why it matters |
|---|---|---|
| parse | a drop-in that does not parse | PipeWire may skip it or fail to start |
| reconnect | `target.object` + `node.dont-reconnect` | after the target drops once (power cycle, replug) WirePlumber never relinks. Use `node.dont-fallback` + `node.linger` |
| fallback | `node.dont-fallback` without `node.linger` | WirePlumber destroys the node while its target is missing |
| target | target node missing right now, with the reason (device absent / card on wrong profile) | |
| profile | target is a `pro-output/pro-input` node but no rule pins the card to pro-audio | only remembered state keeps it |
| drift | disk config differs from the running node; WARN if the running node still has the reconnect trap | restart pending |
| live | a stream with a present target and no links | `--fix` relinks by channel |
| dupes / legacy | same `node.name` in two files; WirePlumber 0.4 `*.lua.d` dirs | |

Verify a new loopback flag set without restarting PipeWire: `pw-loopback` against a `pactl load-module module-null-sink`, then unload/reload the sink (present -> gone -> back, cold start, capture direction).

## pw-err-watch: watch PipeWire per-node ERR counters

`audit/pw-err-watch` is a read-only PipeWire per-node `ERR` watcher backed by `pw-top -b -n 2`. It skips unmeasured rows (`W/Q` of `???` or `---`) so initial frames never cause fake `ERR=0` resets, re-baselines cleanly when nodes vanish and reappear, and gates RME nodes on `modules/rme-adi2/detect`. Each poll also reads the active graph `driver` object (`name`, `id`, `quantum`, `rate`, `latency_ms`, `dsp_load`, `busy_over_quantum`, `xruns`) from the last measured `pw-top` frame, omitted when no measured driver is present. Counted reports (`--once` / `--count N`) also carry the last poll's `driver` at the top level.

```
audit/pw-err-watch                     # watch until Ctrl-C (default 2.0 s interval)
audit/pw-err-watch --once              # poll once and exit (= --count 1)
audit/pw-err-watch --count 5           # run N polls and exit
audit/pw-err-watch --interval 1.0      # seconds between polls (default 2.0)
audit/pw-err-watch --once --json       # single JSON report with optional driver object (omit --once/--count for streaming JSON lines)
audit/pw-err-watch -h | --help         # usage without running pw-top
```

## plugin-inventory: read-only native and yabridge plugin scanner

`audit/plugin-inventory` scans standard Linux native plugin directories (`~/.lv2`, `/usr/lib/lv2`, `~/.clap`, `/usr/lib/clap`, `~/.vst3`, `/usr/lib/vst3`, `~/.vst`, `/usr/lib/vst`) and parses `yabridgectl status` when installed. It never launches Wine, never loads plugins, plays no audio, and writes no files. Output contains privacy-safe aggregate counts and path categories (no raw private paths or plugin names).

```
audit/plugin-inventory                       # read-only text summary (native + yabridge)
audit/plugin-inventory --json                # strict RFC 8259 JSON (schema omarchy-studio.plugin-inventory.v1)
audit/plugin-inventory --no-yabridge         # skip yabridgectl status check
audit/plugin-inventory --lv2-dir DIR         # override search dir (repeatable; also --clap-dir, --vst3-dir, --vst2-dir)
audit/plugin-inventory --yabridgectl PATH    # override yabridgectl binary (or 'none' to disable)
audit/plugin-inventory -h | --help           # usage without scanning
```

- Top-level JSON keys: `schema`, `tool`, `read_only`, `totals` (`native`, `bridged`, `all`), `native` (`total`, `by_format`, `by_scope`, `skipped_yabridge_dirs`, `directories`), `yabridge` (`available`, `status`, `total`, `directories_count`, `by_format`, `by_status`, `by_arch`, `by_path_category`, `host_64_present`, `host_32_present`, `chainloaders`), `warnings`.
- `yabridge.status` degrades cleanly across `ok`, `absent`, `skipped`, and `error`. Environment overrides: `PLUGIN_INVENTORY_LV2_DIRS`, `PLUGIN_INVENTORY_CLAP_DIRS`, `PLUGIN_INVENTORY_VST3_DIRS`, `PLUGIN_INVENTORY_VST2_DIRS`, `PLUGIN_INVENTORY_YABRIDGECTL`.

## omarchy-studio-session: Paused Background Apps backend

`audit/omarchy-studio-session` pauses and resumes opt-in background apps (systemd user units) during a studio session using the cgroup freezer (`systemctl --user freeze` / `thaw`). Nothing is stopped or killed. Only units listed in `$XDG_CONFIG_HOME/omarchy-studio/session-park.list` (one unit per line, `#` starts a comment; empty by default) are candidates. Whitelisted units and protected units (sound servers, safety watchers, agents, the desktop shell, this session's own unit) are never paused.

```
audit/omarchy-studio-session [--json] [--dry-run] status          # paused items, whitelisted items, and candidates
audit/omarchy-studio-session [--json] on [--dry-run]              # pause every eligible candidate
audit/omarchy-studio-session [--json] off [--dry-run]             # resume every item this tool paused
audit/omarchy-studio-session [--json] unpause <id> [--dry-run]    # resume one paused item now and update state
audit/omarchy-studio-session [--json] whitelist list              # items that are never paused
audit/omarchy-studio-session [--json] whitelist add <id>          # never pause <id>; resumes it now if paused
audit/omarchy-studio-session [--json] whitelist remove <id>       # allow <id> to be paused again
audit/omarchy-studio-session -h | --help                          # usage without changing anything
```

- `<id>` is a systemd user unit name (`example.service`, `app-example.scope`); a bare name means `<name>.service`.
- XDG paths: opt-in park list `$XDG_CONFIG_HOME/omarchy-studio/session-park.list`, whitelist `$XDG_CONFIG_HOME/omarchy-studio/session-whitelist.json`, state `$XDG_STATE_HOME/omarchy-studio/session.state.json`.
- JSON schema: `omarchy-studio.session.v1` (`--json` accepted before or after the subcommand; strict RFC 8259 JSON). Exit codes: `0` ok, `1` step failed (named on stderr), `2` bad usage. Never uses sudo or touches PipeWire.

## plugins/omarchy-studio: Omarchy shell bar widget and popup

`plugins/omarchy-studio/` is the native Omarchy shell QML bar widget and popup card (`BarWidget.qml`, `StudioPopup.qml`, `StudioModel.js`, `PlainText.qml`, `manifest.json`, `i18n/en.json`). It displays live PipeWire graph telemetry (`omarchy-studio status --graph --json`, `pw-err-watch --once --json`), a Session Mode toggle, and the Paused Background Apps list with Unpause and Whitelist controls (`omarchy-studio-session`).

```
omarchy agent look plugin ./plugins/omarchy-studio    # preview in the Omarchy shell without touching the live bar
```

- Staged in the checkout; does not edit `~/.config/omarchy/plugins/`. Left click opens or closes the popup card; right click refreshes telemetry immediately.
- Note (G54): `manifest.json` uses the first-party id `omarchy.studio`. `omarchy plugin validate` reserves the `omarchy.*` namespace for first-party plugins in `$OMARCHY_PATH/shell/plugins/`, whereas user-installed plugins in `~/.config/omarchy/plugins/` require a non-reserved plugin id.

## omarchy-studio-rates: resampling audit and 10-studio-rates.conf

`audit/omarchy-studio-rates` audits PipeWire sample-rate resampling and manages the generic `10-studio-rates.conf` drop-in (`44100/48000/88200/96000/176400/192000` Hz, no `force-rate`). It never restarts PipeWire, never writes live PipeWire metadata, and plays no audio.

```
audit/omarchy-studio-rates [--json] status             # passively read clock.force-rate and clock.allowed-rates via pw-metadata -n settings 0
audit/omarchy-studio-rates [--json] render             # print the generic 10-studio-rates.conf drop-in
audit/omarchy-studio-rates [--json] apply [--dry-run]  # write $XDG_CONFIG_HOME/pipewire/pipewire.conf.d/10-studio-rates.conf + backup manifest
audit/omarchy-studio-rates [--json] undo [--dry-run]   # restore or remove 10-studio-rates.conf using the backup manifest
audit/omarchy-studio-rates -h | --help                 # usage without running anything
```

- `--json` and `-h` / `--help` are accepted in any position. Schema: `omarchy-studio.rates.v1`. Backup manifest: `$XDG_STATE_HOME/omarchy-studio/rates-manifest.json`.
- `status` degrades cleanly with `null` clock fields when PipeWire is absent, and warns if `clock.force-rate` is forcing resampling. New drop-ins take effect at the next PipeWire start (login or reboot). Exit codes: `0` ok, `1` error, `2` bad usage.

## plugin-compat-db: SQLite plugin compatibility database and pre-switch grader

`audit/plugin-compat-db` maintains a local SQLite database of per-runtime plugin test grades so a Wine / yabridge runtime switch can be graded before making it. Read-only toward the system: never launches Wine, never loads a plugin, plays no audio.

```
audit/plugin-compat-db [--json] [--db PATH] init                                    # create database (no-op if it exists)
audit/plugin-compat-db [--json] [--db PATH] import-inventory [--file PATH]          # import a plugin-inventory --json snapshot (stdin if --file omitted or '-')
audit/plugin-compat-db [--json] [--db PATH] record --plugin ID --runtime VER --grade green|amber|red \
    [--loads] [--draws] [--clicks] [--keys] [--audio] [--license STATE] [--note TEXT]
audit/plugin-compat-db [--json] [--db PATH] grade [--runtime VER]                   # green/amber/red/untested summary and breakdown
audit/plugin-compat-db [--json] [--db PATH] diff VER1 VER2                          # regressions, improvements, unchanged, only in one
audit/plugin-compat-db [--json] [--db PATH] export-html --out PATH                  # write self-contained local HTML status page
audit/plugin-compat-db -h | --help                                                  # usage without touching anything
```

- Default DB: `$XDG_DATA_HOME/omarchy-studio/plugin-compat.db` (`XDG_DATA_HOME` defaults to `~/.local/share`). Schema: `omarchy-studio.plugin-compat-db.v1`.
- Plugin IDs are opaque user-chosen labels (`plugin-inventory` never emits plugin names). `untested` equals `totals.all` (native + bridged) in the newest inventory snapshot minus distinct graded plugin IDs (floor 0). `grade`, `diff`, and `export-html` open the DB read-only. Exit codes: `0` ok, `1` runtime error, `2` usage error.

## omarchy-studio-freeze: studio-safe update freeze and version-bundle audit

`audit/omarchy-studio-freeze` (installed as `omarchy-studio-freeze`; also `omarchy-studio freeze ...`) records an advisory timed update freeze and audits audio-stack version drift. It never edits `/etc/pacman.conf`, never runs sudo, snapper, or a pacman transaction; the only commands it runs are the read-only `pacman -Q` and `uname -r`. Plays no audio.

```
audit/omarchy-studio-freeze [--json] status                     # freeze, expiry, held packages, drift, audio-stack versions
audit/omarchy-studio-freeze [--json] freeze [--days N] [--dry-run]   # record a timed freeze (default 7 days, 1 to 365) + print commands
audit/omarchy-studio-freeze [--json] unfreeze [--dry-run]       # remove the freeze state and print the undo commands
audit/omarchy-studio-freeze [--json] snapshot-versions          # record all installed package versions
audit/omarchy-studio-freeze [--json] bundle-diff [--previous]   # newest snapshot vs installed (or vs the snapshot before it)
audit/omarchy-studio-freeze -h | --help                         # usage without running anything
```

- Audio stack tracked: kernel, pipewire, wireplumber, wine, yabridge, nvidia. State: `$XDG_STATE_HOME/omarchy-studio/freeze.state.json`; snapshots: `$XDG_STATE_HOME/omarchy-studio/version-snapshots/`. `--dry-run` writes nothing.
- `freeze` prints the pacman `IgnorePkg` / `--ignore` and snapper pre/post commands for the user to run; nothing is held until they do. Freezing again while frozen keeps the baseline and the later expiry (it never shortens; `unfreeze` first to shorten).
- `--json` and `-h` / `--help` are accepted in any position; `--dry-run` goes after `freeze` or `unfreeze`. Schema: `omarchy-studio.freeze.v1`. Exit codes: `0` ok (drift is reported, not an error), `1` error (pacman unreadable, corrupt state, no snapshot to compare), `2` bad usage.

## omarchy-studio-runtime: Wine and yabridge runtime health

`audit/omarchy-studio-runtime` (checkout only) is a read-only audit of the Wine and yabridge runtime: versions (and the known broken yabridge <= 5.1.1 with Wine >= 9.22 click offset pair), yabridge config, Wine prefix layout and health, and stuck or orphaned `wineserver` processes. It never launches Wine (only `wine --version` and `yabridgectl --version`), never changes a prefix, package, or file, and plays no audio.

```
audit/omarchy-studio-runtime                         # text report; exit 1 on a BREAK finding
audit/omarchy-studio-runtime --json                  # strict JSON (schema omarchy-studio.runtime.v1), exit 0, verdict inside
audit/omarchy-studio-runtime --wine PATH             # wine binary to ask for --version ('none' = absent)
audit/omarchy-studio-runtime --yabridgectl PATH      # yabridgectl binary to ask for --version ('none' = absent)
audit/omarchy-studio-runtime --prefix-dir DIR        # extra Wine prefix candidate (repeatable; WINEPREFIX is audited when set)
audit/omarchy-studio-runtime --show-paths            # list prefix paths (with ~); off by default, prefix names often name vendors
audit/omarchy-studio-runtime --orphan-age SECONDS    # wineserver with no Wine program left is orphaned after this age (default 120)
audit/omarchy-studio-runtime -h | --help             # usage without auditing
```

- Test and stub environment: `OMARCHY_STUDIO_RUNTIME_WINE_VERSION`, `OMARCHY_STUDIO_RUNTIME_YABRIDGE_VERSION` (use as version output, run nothing), `OMARCHY_STUDIO_RUNTIME_WINE`, `OMARCHY_STUDIO_RUNTIME_YABRIDGECTL` (binary overrides, `none` = absent), `OMARCHY_STUDIO_RUNTIME_PROC` (`/proc` root), `OMARCHY_STUDIO_RUNTIME_PREFIX_DIRS` (colon separated).
- Exit codes: `0` audit done with no `BREAK` (always with `--json`), `1` a `BREAK` finding in text mode, `2` usage error.

## omarchy-studio-stems: stem delivery validator and manifest

`audit/omarchy-studio-stems` (checkout only) validates a stem delivery and prints a manifest (`--json` on stdout). PATH is a directory (every `*.wav` / `*.wave` in it, not recursive) or a WAV file. It never plays audio and never modifies a file.

```
audit/omarchy-studio-stems PATH [PATH ...]           # text report
audit/omarchy-studio-stems --json PATH ...           # strict JSON delivery manifest (schema omarchy-studio.stems.v1)
audit/omarchy-studio-stems --rate HZ PATH ...        # required sample rate (deviation is an error)
audit/omarchy-studio-stems --bits N PATH ...         # required bit depth: 8, 16, 24 or 32 (deviation is an error)
audit/omarchy-studio-stems --channels N PATH ...     # required channel count (deviation is an error)
audit/omarchy-studio-stems --tolerance-ms MS PATH ...   # allowed stem length difference (default 0: match to the sample)
audit/omarchy-studio-stems -h | --help               # usage without reading anything
```

- Checks: sample rate consistency, bit depth, channel count, length alignment, peak and RMS dBFS per stem, clipping (peak >= -0.1 dBFS), silent stems and silent channels, empty, truncated, corrupt, or non-PCM files.
- Exit codes: `0` delivery clean (warnings allowed), `1` errors found or nothing readable, `2` bad usage (nothing read).

## omarchy-audio-audit: baseline, first install, power checks

`omarchy-audio-audit` measures how fit the machine is for realtime audio. Run it on a first install (`--first-run`), before/after any tuning change, and when troubleshooting crackles or latency.

```
omarchy-audio-audit                                  # ~12 min: idle + synthetic stress; ONE sudo prompt for root probes
omarchy-audio-audit status [--json]                  # read-only status of saved audits and environment (no audio, no sudo)
omarchy-audio-audit report [ID] [--json]             # read-only summary of latest or named saved audit (no audio, no sudo)
omarchy-audio-audit --json                           # shorthand for status --json
omarchy-audio-audit --quick                          # ~4 min smoke test
omarchy-audio-audit --quick --no-root --loads idle   # ~1.5 min smoke test, no sudo
omarchy-audio-audit --sizes 1024,256,128,64,32       # buffer sizes for the sweep
omarchy-audio-audit --daw 60                         # a DAW is connected: xruns at the CURRENT buffer, never changes it
omarchy-audio-audit --first-run                      # write to the 'first-run' slot once (skips if it exists)
omarchy-audio-audit --sudo prompt|ntfy|keyring       # sudo auth mode (default: prompt on tty)
omarchy-audio-audit --label NAME                     # tag the result dir
omarchy-audio-audit --no-disk                        # skip the NVMe cold-read (disk wake) test
omarchy-audio-audit --disk-path /path/to/samples     # disk wake test on the sample library's drive
omarchy-audio-audit -h | --help                      # usage without starting a run
```

- Per load: latency probes (P/E split on hybrid CPUs), buffer sweep (interface vs client xruns, valid only if the driver ran at that size), context (temp, throttling, top CPU).
- **Power settings, always:** sleep/idle, USB autosuspend per interface + hubs + controller, governor/EPP/turbo, C-states, PCIe ASPM (per link with root), PCI runtime PM, NVIDIA, HDA, PipeWire suspend, NVMe APST, write-back, Wi-Fi, EEE, NMI watchdog, power tuners; verdict keep / session / measure / change. Plus a **disk wake test** (cold vs warm 4 KiB reads).
- Safety: restores `clock.force-quantum` / `clock.force-rate` exactly; refuses the sweep while any DAW is connected (JACK **or** native PipeWire backend); skips it when routing is broken; never restarts PipeWire.
- Output: `~/.local/state/omarchy-studio/audit/<time>/` (`audit.json`, `report.html`, `raw/`), plus `watch_seed`.

## omarchy-audio-watch and footprint

- `omarchy-audio-watch`: 30 s background monitor (CPU temp/throttling, NVMe temps, PipeWire hardware/DAW xruns, NVIDIA GPU metrics if present).
  - `omarchy-audio-watch run [--interval 30]` (user service: `omarchy-audio-watch.service`)
  - `omarchy-audio-watch status [--json]` (bare `--json` runs `status --json`)
  - `omarchy-audio-watch event "text" [--json]`
  - `omarchy-audio-watch report [OUT.html] [--since 'YYYY-MM-DD HH:MM'] [--json]`
  - `omarchy-audio-watch -h | --help`
- `footprint` (`audit/footprint`): CPU, memory, threads, and PipeWire graph snapshots for before/after comparisons.
  - `footprint NAME [--secs 30] [--json]`
  - `footprint compare A B [--json]`
  - `footprint list [--json]` (alias `status`; bare `--json` runs `list --json`)
  - `footprint -h | --help`

## Optional RME ADI-2 Pro module: studio-keepalive

Only active when an RME ADI-2 Pro (`2a39:3fd2`) is on USB. The ADI-2 has auto-standby: after a quiet stretch it powers down and drops off USB until someone presses its button or remote (the host cannot wake it).

```
studio-keepalive on        # starts a read-only MIDI status pulse every 60 s, never changes a device setting (no RME on USB: "module off", exit 0)
studio-keepalive off       # stops the pulse; nothing to restore (a killed or crashed pulse just stops, the device timer runs again)
studio-keepalive status
```

- While a DAW (such as Bitwig) holds the ADI-2's MIDI port raw, the pulse cannot reach the device: `on` refuses (exit 1) and `status` says so (exit 1). The pulse also ends by itself after 8 h (`KEEPALIVE_MAX_HOURS`).
- The keepalive never writes `device.auto_standby`: that stays the user's choice (`adi2 set device.auto_standby off|30min|1h|2h|4h`).

## whatis: which app is that process really?

`whatis` names the real app behind generic process names. `audio-doctor` imports it to label every stream owner and app.

```
whatis PID|NAME       # one pid, or every app matching NAME (comm / real name / window class or title)
whatis --gui          # every window
whatis --audio        # every window app + every PipeWire client
whatis --json ...     # machine-readable JSON (defaults to --audio if no target is given)
whatis -h | --help    # usage without running
```

Runtimes: native, chromium-webapp (`--app=` URL), electron (`app.asar`), wine-proton (`WINEPREFIX` / `STEAM_COMPAT_DATA_PATH` / default `~/.wine`, `PROTONPATH`, `SteamAppId`), appimage, flatpak, interpreter-script.

- `stale` = started before `pipewire-pulse`'s `ActiveEnterTimestamp` AND no PipeWire client. `audio-doctor` only reports stale apps that also show audio library evidence.

## Reading it

- Severity: `BREAK` (audio stops here) > `WARN` > `INFO`. The first `BREAK` is the answer.
- `level` is MEASURED peak, not a setting. `SILENT` = below -90 dBFS.
- `DEAD (capture stalled)` / `[BREAK] capture` (G24): the capture stream did not deliver advancing PCM (exited early, capture error, 0 bytes, stalled midway, or too few frames) or a PipeWire node is in `ERROR` state. In `--json`, look for `capture_status: "dead_capture"`, `capture_frames`, and `capture_reason`.

## Known failure -> fix

| Symptom in report | Cause | Fix |
|---|---|---|
| `[BREAK] capture` / `DEAD (capture stalled)` / PipeWire node in `ERROR` state | PCM restarting, capture pointer stalled, or dead capture stream (G24) | Check `audit/pw-err-watch --once`, `pw-top`, `journalctl --user -u pipewire`; power-cycle/replug the device or restart the app |
| stream connected but SILENT + "started BEFORE the last PipeWire restart" | app's audio engine went stale when PipeWire restarted | The user fully quits + reopens the app. Never kill the user's browser yourself |
| "opened before the PipeWire restart ..., no audio connection: X, Y" | same: those apps lost their PipeWire connection in the restart | The user fully quits + reopens each one they want sound from |
| sink MUTED / volume <=2% | mixer | `pactl set-sink-mute <sink> 0` (ask before raising volume) |
| virtual sink not linked to any hardware sink / `[BREAK] routing ... not linked although its target is present` | device power-cycled and loopback did not relink (`node.dont-reconnect` trap) | `audio-doctor --fix` (pw-link by channel, no restart). Permanent: replace `node.dont-reconnect` with `node.dont-fallback` + `node.linger` |
| virtual sink not linked, target missing | device off/unplugged/renamed, or card on wrong profile | power on/replug; `config-audit` names which; check `target.object` and profile rule |
| signal at sink but not at hardware sink | loopback links broken | `audio-doctor --fix`, or inspect links in `qpwgraph` |
| ADI-2 MUTED / DIM / source not USB | device state | `adi2 set line.mute off` etc. |
| ADI-2 volume <= -70 dB | knob turned down | tell the user; never raise volume yourself |
| tone reaches hardware sink, still silent | device/cable/headphones side | check hardware output, cable, headphones jack |
| stream plays to a non-default sink | per-app routing stuck | `pactl move-sink-input <idx> <default-sink>` |
| USB interface nodes present but **no ports**, loopbacks unlinked, `--fix` cannot link | WirePlumber wedged on the device after a USB reset/re-enumeration | `systemctl --user restart wireplumber` (apps keep their connections; NOT a PipeWire restart), then relaunch the DAW |

## Rules

- Never restart PipeWire or `pipewire-pulse` while the user has apps open: it stales their audio. If a restart is unavoidable, run `whatis --audio` first and tell the user which apps to reopen.
- Never raise device or sink volume without asking (ears, speakers).
- Never send write, erase, or unknown vendor USB commands to an audio interface.
