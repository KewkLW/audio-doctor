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

`omarchy-studio` (symlinked into `~/.local/bin/omarchy-studio` by `install.sh`) wraps install, undo, status, hardware detection, first-run baseline, doctor, and update. Pass `--json` in any position for JSON on stdout.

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
omarchy-studio help | -h | --help                                # usage without running
```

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
