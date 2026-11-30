# Phase 1 plan: realtime and latency foundation

Status: blueprint with Wave 6 components now implemented on master. On master today:
- Read-only telemetry in section 4.1 (`omarchy-studio status --graph` and `pw-err-watch` `driver`) and the read-only checks in section 6.
- `audit/omarchy-studio-session` (section 1.7): opt-in Paused Background Apps backend via cgroup freezer (`status`, `on`, `off`, `unpause`, `whitelist`) with XDG config/state paths.
- `audit/omarchy-studio-rates` (section 2.5): passive PipeWire resampling audit (`status`), generic `10-studio-rates.conf` renderer (`render`), and manifest-backed `apply`/`undo`.
- `plugins/omarchy-studio/` (section 4.4): Omarchy shell QML bar widget and popup card with Paused Background Apps Unpause/Whitelist controls (staged in-repo; see G54 on plugin id).
- `audit/plugin-compat-db` (section 8): Phase 3 read-only SQLite plugin compatibility database, pre-switch grader, runtime diff, and HTML export.

The remaining items below (full `omarchy-studio session` preset orchestration for quantum/rate/power/DMA hold/DND, live `pw-metadata` apply in `install rates`, and section 3 realtime pieces) remain blueprint for later work.

Phase 1 turns a stock Omarchy install into a low-latency audio workstation with one command, and takes
it back with one command. It has five parts:

1. Session mode: `omarchy-studio session on|off|status`, a reversible toggle between a tracking preset
   and a mixing preset.
2. Sample rates: generic PipeWire and WirePlumber drop-ins that allow 44.1 to 192 kHz, so material
   plays at its own rate instead of being resampled to 48 kHz. They load without a PipeWire restart.
3. Realtime system pieces: the `threadirqs` boot parameter, rtirq for the audio interface's USB
   controller, and a cgroup cpuset that keeps background agents on the E-cores of a hybrid CPU.
   Each one has a one-command revert.
4. A bar widget contract built on the `--json` output the kit already has.
5. A before/after measurement checklist, plus the open decisions that wait on the user.

## 0. Rules every Phase 1 piece follows

- Ships through the one command: `omarchy-studio install <piece>` and `omarchy-studio undo <piece>`,
  where `<piece>` is `session`, `rates` or `realtime`. `undo` removes exactly what `install` placed,
  driven by a manifest, like the kit's `install.sh`/`uninstall.sh`.
- Never restarts, stops or kills `pipewire` or `pipewire-pulse`. Live changes go through the PipeWire
  `settings` metadata (`pw-metadata -n settings 0 <key> <value>`). New config files take effect at
  the next PipeWire start, and the tool says so.
- Never raises a volume and never plays a sound.
- At most one sudo prompt per `install` or `undo` run. Session mode itself never uses sudo.
- Records the old value before it writes a new one. A failed restore keeps its manifest entry, exits 1
  and names what is left (REVIEW.md rule 3).
- Device gating: nothing names a specific interface unless its module's `detect` says it is present.
  The interface is "the detected interface" everywhere below.
- Every value that depends on the machine (core lists, IRQ numbers, card names) is read at run time.
  Nothing is hard-coded.

## 1. Session mode: `omarchy-studio session on|off|status`

### 1.1 Commands

```
omarchy-studio session on [--tracking | --mixing] [--rate HZ] [--force]
omarchy-studio session off
omarchy-studio session status
omarchy-studio --json session status
```

- `on` defaults to `--tracking`. Running `on --mixing` while a tracking session is on switches the
  preset only. The manifest keeps the state from before the first `on`, so `off` always goes back to
  the pre-session machine, not to the previous preset.
- `--rate HZ` pins `clock.force-rate` for the session (one of the allowed rates). Without it the
  session leaves the rate alone, and the rate follows the streams (section 2).
- A quantum change while a DAW holds a JACK or native PipeWire connection can stop the DAW's engine
  (the audit's buffer sweep refuses for the same reason). `on`, a preset switch and `off` refuse in
  that case and print "start the session before opening the DAW, or pass --force".
- Exit codes match the kit: 0 ok, 1 a step failed (named on stderr), 2 bad usage (nothing changed).

### 1.2 Presets

| Preset | `clock.force-quantum` | Latency at 48 kHz | Use |
|---|---|---|---|
| tracking | 128 (64 as an option) | 2.7 ms (1.3 ms) | recording, live monitoring, playing instruments |
| mixing | 1024 (512 as an option) | 21.3 ms (10.7 ms) | many plugins, no live input |

Latency here is one quantum: `quantum / rate * 1000` ms. The final values are an open decision
(section 7). Both presets stay inside PipeWire's default `clock.min-quantum` 32 and
`clock.max-quantum` 2048.

### 1.3 What `on` changes, in order

Each step reads the current value, writes it to the manifest, then applies the change. A step whose
tool is missing is skipped and listed under `skipped` with the reason. A skip does not fail the run.

| # | Item | Read | Apply | Restore on `off` |
|---|---|---|---|---|
| 1 | Graph quantum | `pw-metadata -n settings 0` key `clock.force-quantum` | `pw-metadata -n settings 0 clock.force-quantum 128` | write the recorded value back (usually `0`) |
| 2 | Graph rate (only with `--rate`) | key `clock.force-rate` | `pw-metadata -n settings 0 clock.force-rate HZ` | write the recorded value back |
| 3 | Power profile and governor | `powerprofilesctl get`, `/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor` | `powerprofilesctl set performance` | `powerprofilesctl set <recorded>` |
| 4 | CPU wake latency hold | `ls -l /dev/cpu_dma_latency` (needs group write, see below) | start the holder unit (below) | stop the holder unit |
| 5 | Idle lock and screensaver | `omarchy-toggle-idle --status` (JSON, `enabled` is the stay-awake state) | `omarchy-toggle-idle stay-awake` | `omarchy-toggle-idle allow-idle`, only if step 5 changed it |
| 6 | Do not disturb | current DND state from the Omarchy shell | turn DND on, only if it was off | turn it off, only if step 6 turned it on |
| 7 | Quiet park | `systemctl --user is-active <unit>` for each unit in `~/.config/omarchy-studio/session-park.list` | `systemctl --user stop <unit>` for each active one | `systemctl --user start` exactly the units this step stopped |

Notes:

- Step 3: the governor is read for the record and for `status`. Session mode does not write sysfs
  (that needs root). Without power-profiles-daemon the step is skipped.
- Step 4, the holder: a transient user unit,
  `systemd-run --user --unit=omarchy-studio-session-hold --property=Type=exec <holder>`. The holder
  is a small script that opens `/dev/cpu_dma_latency`, writes a 32-bit latency target in
  microseconds, and sleeps until it is stopped. The kernel keeps the limit only while the file is
  open, so stopping the unit (or a crash, or a reboot) releases it with nothing to clean up. The same
  holder runs under `systemd-inhibit --what=idle:sleep --why="omarchy-studio session"`, so the
  machine does not suspend mid-take. On Arch, `realtime-privileges` installs a udev rule that makes
  the device group `realtime`, mode 0660; a user outside that group gets a skip with that reason.
  The target value (0 or a measured small value) is an open decision.
- Step 6: `omarchy-toggle-notification-silencing` only toggles. Session mode needs a read of the
  current DND state first, so it toggles only when the state differs. Which shell call returns that
  state is verified during implementation (section 7).
- Step 7: the park list is empty by default. Studio never decides on its own what to stop. The
  shipped example file lists candidates as comments only.

### 1.4 The session manifest

Path: `~/.local/state/omarchy-studio/session.json`. It is written before the first change. `off`
removes it only after every restore succeeded. Example (synthetic values):

```json
{
  "schema": 1,
  "started": "2026-01-01T20:00:00",
  "boot_id": "<boot id>",
  "preset": "tracking",
  "applied": {
    "force_quantum": {"before": 0, "now": 128},
    "force_rate": null,
    "power_profile": {"before": "balanced", "now": "performance"},
    "governor_before": "powersave",
    "dma_latency_hold": {"unit": "omarchy-studio-session-hold.service", "target_us": 0},
    "stay_awake": {"before": false, "changed": true},
    "dnd": {"before": false, "changed": true},
    "parked_units": ["example-sync.service"]
  },
  "skipped": [{"item": "dnd", "reason": "omarchy-shell not found"}]
}
```

`force_rate` is `null` when `--rate` was not given, so `off` does not touch the rate.

### 1.5 `off`, stale sessions and failures

- `off` restores in reverse order (7 to 1). Each restore is checked. A failed one stays in the
  manifest, the rest continue, and the run exits 1 with the failed items named. A second `off`
  retries only what is left.
- `off` with no manifest prints "no session is on" and exits 0. It changes nothing.
- Stale session: the manifest's `boot_id` differs from `/proc/sys/kernel/random/boot_id`. After a
  reboot the metadata keys, the hold and the inhibitor are gone already. `status` reports `stale`,
  and `off` restores only what outlives a reboot (power profile, idle state, DND, parked units),
  then removes the manifest.

### 1.6 `status --json` (new in Phase 1)

```json
{
  "command": "session status",
  "state": "on",
  "preset": "tracking",
  "since": "2026-01-01T20:00:00",
  "live": {
    "force_quantum": 128,
    "force_rate": 0,
    "power_profile": "performance",
    "governor": "performance",
    "dma_latency_hold": "active",
    "stay_awake": true,
    "dnd": true
  },
  "drift": [],
  "manifest": "~/.local/state/omarchy-studio/session.json"
}
```

`state` is `on`, `off` or `stale`. `drift` lists items whose live value no longer matches what the
session applied (for example someone ran `pw-metadata` by hand). `status` only reads.

### 1.7 Implemented on master (Wave 6): `audit/omarchy-studio-session`

The Paused Background Apps backend (step 7 above) is implemented on master as `audit/omarchy-studio-session`. Instead of stopping units, it uses the cgroup freezer (`systemctl --user freeze` / `thaw`), so paused apps keep their memory and open files and nothing is stopped or killed.

```
audit/omarchy-studio-session [--json] [--dry-run] <command> [args]
  status                    paused items, whitelisted items and candidates
  on [--dry-run]            pause every eligible candidate
  off [--dry-run]           resume every item this tool paused
  unpause <id> [--dry-run]  resume one paused item now and update the state
  whitelist list            items that are never paused
  whitelist add <id>        never pause <id>; resumes it now if it is paused
  whitelist remove <id>     allow <id> to be paused again
```

- Options: `-h` / `--help`, `--json` (strict RFC 8259 JSON, schema `omarchy-studio.session.v1`), `--dry-run`. Exit codes: `0` ok, `1` step failed, `2` bad usage.
- XDG paths:
  - Opt-in park list: `$XDG_CONFIG_HOME/omarchy-studio/session-park.list` (one systemd user unit per line, `#` comment; empty by default; bare names default to `<name>.service`).
  - Whitelist: `$XDG_CONFIG_HOME/omarchy-studio/session-whitelist.json`.
  - State: `$XDG_STATE_HOME/omarchy-studio/session.state.json`.
- Safety: protected units (sound servers, safety watchers, agents, desktop shell, and the current session's own unit) are checked at pause time and never paused. Never uses sudo and never touches PipeWire.
- `status --json` emits `{schema, command, ok, state, since, paused, whitelisted, candidates}` (`state` is `on`, `off`, or `stale`). Steps 1 to 6 of section 1.3 remain blueprint.

## 2. Sample rates and quantum: generic drop-in templates

Goal: 44.1, 48, 88.2, 96, 176.4 and 192 kHz material reaches the interface at its own rate. A forced
48 kHz resamples everything else behind the user's back.

### 2.1 PipeWire: `~/.config/pipewire/pipewire.conf.d/10-studio-rates.conf`

```
# omarchy-studio: allow the common studio rates (44.1 to 192 kHz).
# The graph switches to a stream's rate when the driver is idle or every
# follower agrees; otherwise it resamples to the current rate.
context.properties = {
    default.clock.rate          = 48000
    default.clock.allowed-rates = [ 44100 48000 88200 96000 176400 192000 ]
    default.clock.min-quantum   = 32
    default.clock.max-quantum   = 2048
}
```

It is generic: no device names, nothing interface specific. It extends PipeWire's own example
`/usr/share/pipewire/pipewire.conf.avail/10-rates.conf` (which stops at 96 kHz).

### 2.2 Restart-free apply

`context.properties` in `pipewire.conf.d` is read only when PipeWire starts. So `install rates` does
two things:

1. Writes the file above, for the next PipeWire start (next login or reboot).
2. Applies the same values to the running graph through the `settings` metadata, which PipeWire
   honours live:

```
pw-metadata -n settings 0 clock.allowed-rates '[ 44100, 48000, 88200, 96000, 176400, 192000 ]'
pw-metadata -n settings 0 clock.force-rate 0
```

The previous `clock.allowed-rates` and `clock.force-rate` values go into
`~/.local/state/omarchy-studio/rates.json` first. `clock.force-rate 0` removes a runtime rate pin, if
one is set. If the old value was not 0 the tool prints it, so the user sees what was pinned.

Limits that stay true after the change:

- The interface must support the rate. For a USB interface, `/proc/asound/card<N>/stream0` lists
  its rates. Rates it lacks are resampled, as before.
- Bluetooth outputs run at their codec's rate. Rates there are out of scope.
- Two streams at different rates on one driver: one of them is still resampled. That is how PipeWire
  works, not a Studio bug.

### 2.3 WirePlumber: optional per-device rule

The global list above is enough for most interfaces. A device that misbehaves at some rate gets a
narrower list through a WirePlumber 0.5 rule. The property is `audio.allowed-rates` (it appears in
WirePlumber's example `alsa.conf`). The template is shipped commented out and is only enabled per
device:

```
# ~/.config/wireplumber/wireplumber.conf.d/10-studio-rates.conf
monitor.alsa.rules = [
  {
    matches = [ { node.name = "~alsa_output.usb-<vendor>_<product>*" } ]
    actions = { update-props = { audio.allowed-rates = [ 44100 48000 88200 96000 ] } }
  }
]
```

WirePlumber applies node rules when it creates the node, so this rule takes effect at the next
WirePlumber start or device replug. Session mode and `install rates` never restart WirePlumber.
The tool tells the user when a replug or WirePlumber restart is needed.

### 2.4 Revert, one command

```
omarchy-studio undo rates
```

What it runs:

```
rm ~/.config/pipewire/pipewire.conf.d/10-studio-rates.conf && pw-metadata -n settings 0 clock.allowed-rates '<recorded value>'
```

It runs `pw-metadata -n settings 0 clock.force-rate <recorded value>` too, only if
`install rates` changed it. It also removes the WirePlumber rule if `install rates` placed it.

### 2.5 Implemented on master (Wave 6): `audit/omarchy-studio-rates`

The resampling audit and generic `10-studio-rates.conf` drop-in manager are implemented on master as `audit/omarchy-studio-rates`:

```
audit/omarchy-studio-rates [--json] COMMAND [options]
  status             passively read clock.force-rate and clock.allowed-rates via
                     'pw-metadata -n settings 0' (read-only), warn if force-rate
                     is forcing resampling, and report drop-in state
  render             print the generic 10-studio-rates.conf PipeWire drop-in
                     (44100/48000/88200/96000/176400/192000 Hz, no force-rate)
  apply [--dry-run]  write $XDG_CONFIG_HOME/pipewire/pipewire.conf.d/10-studio-rates.conf
                     with a backup manifest; never restarts PipeWire
  undo [--dry-run]   restore or remove 10-studio-rates.conf using the backup manifest;
                     never restarts PipeWire
```

- Options: `--json` (any position, schema `omarchy-studio.rates.v1`), `--dry-run`, `-h` / `--help` (any position). Exit codes: `0` ok, `1` error, `2` bad usage.
- Paths: drop-in at `$XDG_CONFIG_HOME/pipewire/pipewire.conf.d/10-studio-rates.conf`, backup manifest at `$XDG_STATE_HOME/omarchy-studio/rates-manifest.json`.
- `status` degrades cleanly with `null` clock fields when PipeWire is absent. `apply` and `undo` never restart PipeWire and never write live PipeWire metadata (changes take effect at the next PipeWire start; live `pw-metadata` apply from section 2.2 and optional WirePlumber per-device rules from section 2.3 remain blueprint).

## 3. Boot `threadirqs`, rtirq and the E-core cpuset

`omarchy-studio install realtime` applies all three with one sudo prompt. `undo realtime` reverts all
three with one sudo prompt. Each piece also has its own one-command revert, listed below, for the
case where only one of them causes trouble. All system files are recorded in
`~/.local/state/omarchy-studio/realtime.json` with their prior state (absent, or a backup path).

### 3.1 `threadirqs`

Why: with threaded interrupts each IRQ handler runs in a kernel thread (`irq/<n>-<name>`) that can
get a realtime priority. Without it, rtirq has nothing to raise. `omarchy-studio first-run` already
reports this row (Kernel, threaded interrupts).

Apply, on systems that boot with `limine-entry-tool` (Omarchy's default; `limine-update` is in
`limine-mkinitcpio-hook`):

```
sudo sh -c 'printf "%s\n" "KERNEL_CMDLINE[default]+=\" threadirqs\"" > /etc/limine-entry-tool.d/50-omarchy-studio.conf && limine-update'
```

This file sits beside Omarchy's own drop-ins in `/etc/limine-entry-tool.d/`. It does not edit
`/etc/default/limine`. On other boot loaders the tool changes nothing and prints the manual step.
Omarchy's snapper boot snapshots stay the safety net: an older entry boots without the change.

Check after the reboot: `grep -qw threadirqs /proc/cmdline && echo on`.

Revert, one command (takes effect at the next boot):

```
sudo sh -c 'rm -f /etc/limine-entry-tool.d/50-omarchy-studio.conf && limine-update'
```

### 3.2 rtirq

`rtirq` (the `rtirq` package, `rtirq.service`, config `/etc/rtirq.conf`) raises IRQ threads whose
names match `RTIRQ_NAME_LIST`. A USB audio interface does not have an IRQ of its own: its data
arrives on the USB host controller's IRQ, named `xhci_hcd`. So the name list must start with
`xhci_hcd` for a USB interface, and with `snd` for a PCI or onboard one.

Apply:

1. Copy `/etc/rtirq.conf` to `/etc/rtirq.conf.omarchy-studio.bak`, and record whether
   `rtirq.service` was enabled.
2. Set `RTIRQ_NAME_LIST="xhci_hcd snd"` (USB interface detected) or `"snd"` (otherwise). Leave the
   other settings as the package ships them.
3. `systemctl enable --now rtirq`. This restarts no audio service.

Caveat: every device on that USB controller gets the same priority. Pinning only the interface's own
controller IRQ (found through the interface's sysfs path) is an open decision (section 7).

Check: `ps -eo pid,cls,rtprio,comm | grep -E 'irq/[0-9]+-(xhci_hcd|snd)'` shows class `FF` and the
rtirq priority.

Revert, one command (restores the file, and the enabled state recorded in step 1; shown for the case
where rtirq was disabled before):

```
sudo sh -c 'mv /etc/rtirq.conf.omarchy-studio.bak /etc/rtirq.conf && systemctl disable --now rtirq'
```

If rtirq was enabled before, the second half is `systemctl restart rtirq` instead.
`omarchy-studio undo realtime` picks the right one from `realtime.json`.

### 3.3 E-core cpuset for background agents

Goal: long-running background work (coding agents, builds, indexers) stays on the E-cores of a
hybrid CPU, so it cannot take a P-core away from the audio thread or the DAW. Audio and the DAW are
not restricted. They keep every core, and the P-cores have no background load on them.

Inputs come from the kit, not from hard-coded lists. `omarchy-studio --json status` already reports
`hardware.cpu.hybrid` and `hardware.cpu.groups[]` with `type` `"P-core"` or `"E-core"` and `cpus`
as a kernel cpulist string. When `hybrid` is `false` (one group of type `"core"`), this piece is
skipped with "no E-cores on this CPU".

Two parts:

1. Delegate the `cpuset` controller to the user manager. A stock systemd user manager gets `cpu`,
   `memory` and `pids` only (check:
   `cat /sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/cgroup.controllers`).
   Without `cpuset` there, `AllowedCPUs=` on a user slice does nothing. One system drop-in fixes it:

   ```
   # /etc/systemd/system/user@.service.d/50-omarchy-studio-cpuset.conf
   [Service]
   Delegate=cpu cpuset io memory pids
   ```

   It takes effect when the user manager starts again: a reboot, or the next login when no session
   or linger keeps it alive. The check above then lists `cpuset`.

2. A user slice for agents, `~/.config/systemd/user/omarchy-studio-agents.slice`:

   ```
   [Unit]
   Description=omarchy-studio: background agents on the E-cores

   [Slice]
   AllowedCPUs=<E-core cpus from status --json>
   ```

   Agents start in it with `systemd-run --user --slice=omarchy-studio-agents.slice --scope <command>`.
   Agent launchers that already make their own systemd units get `Slice=omarchy-studio-agents.slice`
   instead. Which launchers to move is an open decision.

Check: `cat /sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/omarchy-studio-agents.slice/cpuset.cpus.effective`
equals the E-core list, and `taskset -cp <agent pid>` shows the same list.

Revert, one command. It frees the running agents right away, then removes the slice file:

```
systemctl --user set-property --runtime omarchy-studio-agents.slice AllowedCPUs= && rm ~/.config/systemd/user/omarchy-studio-agents.slice && systemctl --user daemon-reload
```

An empty `AllowedCPUs=` resets the limit: on a live slice, `set-property --runtime <slice> AllowedCPUs=0-1`
then `set-property --runtime <slice> AllowedCPUs=` takes `systemctl --user show -p AllowedCPUs` from
`0-1` back to empty. `--runtime` keeps its drop-in under `$XDG_RUNTIME_DIR`, which is gone at the next
boot.

The delegation drop-in has its own revert (one sudo, takes effect when the user manager starts
again):

```
sudo sh -c 'rm -f /etc/systemd/system/user@.service.d/50-omarchy-studio-cpuset.conf && systemctl daemon-reload'
```

## 4. Bar widget JSON contract

The widget is an Omarchy shell plugin (QML) that shows, in one small item: session on or off with
the preset, the current latency, an xrun counter, DSP load, and a dot for the last `audio-doctor`
verdict. Left click toggles session mode, right click runs `audio-doctor` and shows its findings.

It reads three sources. Section 4.1 is what the commands on master print today. Section 4.2 is what
Phase 1 adds. The widget must not read any key that is not in one of the two lists.

### 4.1 What the sources print today (master)

All three print JSON on stdout with `allow_nan=False`, so a missing measurement is `null`, never
`NaN` or `-Infinity`.

**`audio-doctor --json`** (about 1.5 s, because it meters every sink and stream). One object:

| Key | Type | Widget use |
|---|---|---|
| `ok` | bool | `false` when any finding is a `BREAK`. Drives the verdict dot. |
| `verdict` | string | tooltip text |
| `findings` | list of `{severity, hop, message, fix}` | right-click list. `severity` is `BREAK`, `WARN`, `INFO` or `OK`, sorted in that order. `fix` is a string, empty when there is none. Findings that come from `config-audit` also carry `check` and `file` (a string, empty when none). The widget reads only the four common keys. |
| `issues` | list | the same list as `findings` (alias). The widget reads `findings`. |
| `took_s` | number | shown in the tooltip |
| `rme_module` | `"on"` or `"off"` | not used |
| `default_sink` | string or `null` | not used |
| `services`, `hardware`, `sinks` | objects | not used |
| `streams`, `apps` | lists | not used |
| `rme` | object or `null` | not used. It is `null` unless the RME module's `detect` says present and `adi2` answers. |

Measured values in `sinks` and `streams` (`level`) are a number or `null`. Exit status is 0 after a
run, broken chain or not, and 2 on bad usage. The widget keys on `ok`, never on the exit status.
Cadence: on demand (right click) and at most once a minute in the background, never in a tight loop.

**`pw-err-watch --json`** has two shapes. The widget must not mix them.

Streaming, no `--count` (the widget's mode). One JSON object per line, one line per poll (wrapped
here for reading):

```json
{"poll": 3, "ts": "2026-01-01T20:00:06", "nodes": {"<node name>#<id>": 0},
 "deltas": {}, "delta_total": 0, "total_errors": 0,
 "added": [], "vanished": [], "rebaselined": [],
 "driver": {"name": "<driver node>", "id": 50, "quantum": 1024, "rate": 48000,
            "latency_ms": 21.33, "dsp_load": 0.0, "busy_over_quantum": 0.0, "xruns": 0}}
```

| Key | Type | Meaning |
|---|---|---|
| `poll` | int | poll number, from 1 |
| `ts` | string | local time, `YYYY-MM-DDTHH:MM:SS` |
| `nodes` | object | `"<node name>#<id>"` to that node's cumulative `pw-top` ERR counter |
| `deltas` | object | the same keys, only nodes whose counter grew since the last poll |
| `delta_total` | int | sum of `deltas` |
| `total_errors` | int | sum of all deltas since the watcher started |
| `added`, `vanished`, `rebaselined` | lists of keys | nodes that appeared (baselined at their current counter, so earlier errors are not counted), disappeared, or whose counter went down (re-baselined, no delta) |
| `driver` | object (optional) | active graph driver from the last measured `pw-top` frame, omitted when no measured driver is present (RME rows gated on `modules/rme-adi2/detect`). Keys: `name` (string), `id` (int), `quantum` (int), `rate` (int), `latency_ms` (number, `round(quantum / rate * 1000, 2)`), `dsp_load` (number or `null`, `B/Q`), `busy_over_quantum` (same value as `dsp_load`), `xruns` (int or `null`, driver `ERR` counter). |

The first poll is the baseline: its `delta_total` is 0 by construction. The xrun counter is
`total_errors` of the latest line, counted from when the widget started the watcher. "xruns in the
last minute" is the sum of `delta_total` over the lines whose `ts` is in the last 60 s. The widget
runs `pw-err-watch --json --interval 2` as one long-lived child and stops it by PID when it unloads.

Counted, `--count N` (N >= 1) or `--once`. One object, printed at the end:

| Key | Type |
|---|---|
| `rme_module` | `"on"` or `"off"` |
| `polls` | int |
| `total_errors` | int |
| `totals` | object, node key to its summed deltas |
| `nodes` | object, node key to the last ERR counter |
| `samples` | list of poll objects, each with the streaming keys above |
| `driver` | object (optional), the last poll's `driver` object; omitted when the last poll had no measured driver |

`--once` is a single baseline poll, so its `total_errors` is always 0. The widget does not use it
to count xruns.

**`omarchy-studio --json status [--graph] [--no-audio]`** (about 50 ms plain; about 1 s with `--graph`). One object:

| Key | Type | Widget use |
|---|---|---|
| `command` | `"status"` | sanity check |
| `version` | string | tooltip |
| `install.installed` | bool | tooltip note only. It is `false` when no `install.sh` manifest exists, for example on a hand-linked setup where the tools still work, so the widget does not stop on it |
| `install.manifest`, `install.source`, `install.data_dir` | string | not used |
| `install.data_dir_exists` | bool | not used |
| `install.commands` | list of `{name, kind, state}` | not used. `kind` is `link` or `copy`, `state` is `ok`, `changed` or `missing` |
| `install.unit` | `null` or `{path, state, active, ...}` | the watch service state, tooltip only |
| `install.modules` | list of `{name, present}` | not used (absent modules are not listed at all) |
| `install.bindir` | string, only when installed | not used |
| `hardware.cpu.governor` | string, may be absent | tooltip |
| `hardware.cpu.hybrid` | bool | used by section 3.3, not by the widget |
| `hardware.cpu.groups` | list of `{type, cpus, logical, physical_cores, max_mhz}` | used by section 3.3. `max_mhz` may be absent |
| `hardware.audio`, `hardware.gpu`, `hardware.notes` | lists | not used |
| `graph` | object (`{quantum, rate, force_quantum, force_rate, allowed_rates, latency_ms, dsp_load}`) | always present as an object (never `null`). Plain `status` and `--no-audio` run no PipeWire tool and set every `graph` value to `null` (`--no-audio` wins over `--graph`). With `--graph` (and without `--no-audio`), one passive `pw-metadata -n settings 0` and one `pw-top -b -n 2` populate it: `quantum` and `rate` are effective values (a non-zero `force_*` wins over plain `clock.*`), `force_quantum` and `force_rate` are ints or `null`, `allowed_rates` is a list of ints or `null`, `latency_ms` is `round(quantum / rate * 1000, 2)` or `null`, and `dsp_load` is the measured driver's `B/Q` or `null`. Any value PipeWire does not give stays `null`. |

Cadence: every 10 s.

### 4.2 What Phase 1 adds (proposed, additive)

`graph` in `omarchy-studio status --graph` and `driver` in `pw-err-watch` are already implemented on
master (section 4.1). No source today reports session state. Phase 1 adds it without renaming or
removing any existing key:

1. `omarchy-studio --json status` gains `session` (section 1.6, without `command`).

### 4.3 Widget model

What the widget computes, from the keys above only:

```json
{
  "session": "on",
  "preset": "tracking",
  "latency_ms": 2.67,
  "rate": 48000,
  "quantum": 128,
  "xruns_total": 0,
  "xruns_last_min": 0,
  "dsp_load": 0.31,
  "doctor_ok": true,
  "doctor_checked": "2026-01-01T20:00:00"
}
```

Display rules:

- Red: `doctor_ok` is `false`, or `xruns_last_min` > 0 while `session` is `on`.
- Amber: `session` is `stale`, `drift` is not empty, or `dsp_load` > 0.8.
- Normal otherwise. Text: `<preset> <latency_ms> ms` when on, `off` when off.
- A source that fails or prints no JSON leaves its fields as a dash. The widget never guesses.

### 4.4 Implemented on master (Wave 6): `plugins/omarchy-studio/`

The native Omarchy shell QML bar widget and popup card are implemented on master in `plugins/omarchy-studio/` (`manifest.json`, `BarWidget.qml`, `StudioPopup.qml`, `StudioModel.js`, `PlainText.qml`, `i18n/en.json`).

- Live data sources (run via `Quickshell.Io.Process` argument arrays, no shell interpolation):
  - `omarchy-studio status --graph --json` (`graph.quantum`, `graph.rate`, `graph.latency_ms`, `graph.dsp_load`)
  - `pw-err-watch --once --json` (`driver.quantum`, `driver.rate`, `driver.latency_ms`, `driver.dsp_load`, `driver.xruns`, `total_errors`)
  - `omarchy-studio-session status --json` (`state`, `paused`, `whitelisted`)
- Popup controls: Session Mode toggle (`omarchy-studio-session on` / `off`) and Paused Background Apps management (`omarchy-studio-session unpause <id>`, `whitelist add <id>`, `whitelist remove <id>`). Left click opens or closes the popup card; right click refreshes telemetry immediately.
- Preview without modifying the live bar: `omarchy agent look plugin ./plugins/omarchy-studio`.
- Plugin id note (G54): `plugins/omarchy-studio/manifest.json` uses the first-party id `omarchy.studio`. `omarchy plugin validate` reserves the `omarchy.*` namespace for first-party plugins in `$OMARCHY_PATH/shell/plugins/`; user-installed plugins under `~/.config/omarchy/plugins/` require a non-reserved id. The install target (first-party vs user plugin id) is tracked as G54.

## 5. Before/after measurement checklist

Run every measurement twice, before and after, and compare both runs. One run is not a result.
Store results in `~/.local/state/omarchy-studio/` (the audit and footprint tools already write
there). Items marked **audio** start a stream (the audit's buffer sweep runs a silence stream) or
need playback: they wait for any audio hold to be lifted.

| # | What | Command | Record | Pass after Phase 1 |
|---|---|---|---|---|
| 1 | Baseline report | `omarchy-studio --json first-run --no-audio` | the JSON (rows: governor, preemption, threaded interrupts, USB power) | threaded interrupts `ok` |
| 2 | Kernel command line | `grep -ow threadirqs /proc/cmdline` | present or not | present |
| 3 | IRQ thread priorities | `ps -eo pid,cls,rtprio,comm \| grep -E 'irq/[0-9]+-(xhci_hcd\|snd)'` | class and priority per thread | the interface's controller thread is `FF` at the rtirq priority |
| 4 | cpuset delegation | `cat /sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/cgroup.controllers` | controller list | contains `cpuset` |
| 5 | Agent placement | `taskset -cp <agent pid>` for each running agent | CPU list | E-cores only |
| 6 | Graph settings | `pw-metadata -n settings 0` | `clock.*` keys | `clock.allowed-rates` holds all six rates, `clock.force-rate` 0 |
| 7 | xruns under normal load | `pw-err-watch --json --count 300 --interval 2` (10 minutes, usual agent load) | `total_errors`, `totals` | not higher than before, at the tracking preset |
| 8 | System footprint | `footprint before-p1` then `footprint after-p1`, then `footprint compare before-p1 after-p1` | CPU, temperature, clocks, graph | no regression the user notices |
| 9 | **audio** Scheduling latency, idle and stress | `omarchy-audio-audit --label before-p1` (one sudo for the root probes; `--no-root` without them; its buffer sweep is item 10) | worst latency per core class, with and without the C-state hold | P-core worst case under stress lower than before |
| 10 | **audio** xruns per buffer size | part of item 9 (buffer sweep) | interface xruns per quantum | zero at the chosen tracking quantum |
| 11 | **audio** DAW at the tracking preset | `omarchy-audio-audit --daw 60` with the user's usual project open | xruns at the current size per load | zero at idle, not more than before under stress |
| 12 | **audio** native rate | play a 96 kHz file, read `pw-top` (RATE column of the driver and of the stream) | driver rate, stream rate | the driver's rate equals the stream's 96000 |
| 13 | Session on/off round trip | `omarchy-studio --json session status`, then `session on`, `session off`, `session status` again | both status outputs | `state` is `off` and every `live` value equals the first read |
| 14 | Full revert | `omarchy-studio undo realtime`, `undo rates`, reboot, repeat items 1, 2, 4 and 6 | the JSON | identical to the "before" run |

A round-trip latency measurement through the interface's own loopback is part of Phase 1 too, but
the kit has no tool for it yet (`omarchy-audio-audit` has no round-trip mode). It is a separate task,
and it is **audio**.

## 6. Read-only facts this plan rests on

Checked on a current Omarchy install with PipeWire 1.6, WirePlumber 0.5 and systemd 262. All reads,
except the `AllowedCPUs=` probe, which used a throwaway transient slice and removed it after:

- `pw-metadata -n settings 0` lists `clock.rate`, `clock.allowed-rates`, `clock.quantum`,
  `clock.min-quantum`, `clock.max-quantum`, `clock.force-quantum` and `clock.force-rate`, so rates
  and quantum can be changed live.
- The systemd user manager is delegated `cpu memory pids` only, so the cpuset needs the system
  drop-in in 3.3.
- `/dev/cpu_dma_latency` is `root:realtime` 0660 through `40-realtime-privileges.rules`.
- `/etc/limine-entry-tool.d/` exists and already holds Omarchy's own `KERNEL_CMDLINE[default]+=`
  drop-ins.
- `rtirq.service` is a oneshot running `rtirq start` and `rtirq stop`, configured by
  `/etc/rtirq.conf`.
- On a live user slice, `systemctl --user set-property --runtime <slice> AllowedCPUs=` takes the
  property from a set list back to empty.
- `/proc/interrupts` names the USB host controller's IRQ `xhci_hcd`.
- The JSON keys in section 4.1 come from the master versions of `audio-doctor`,
  `audit/pw-err-watch` and `omarchy-studio`, read from the source and checked against real runs.

## 7. Open decisions (waiting on the user)

1. Tracking quantum: 64 or 128. Mixing quantum: 512 or 1024.
2. The `/dev/cpu_dma_latency` target: 0 (deepest idle states off, more power and heat) or a small
   measured value that keeps the shallow states. Item 9's with/without hold numbers decide it.
3. Approval for the boot parameter (`threadirqs`) and its reboot.
4. Approval for pinning agents to the E-cores (agents get slower), and which launchers move into
   the agents slice.
5. The quiet-park list: which background units session mode may stop.
6. rtirq scope: raise every `xhci_hcd` controller (simple, the default above) or only the controller
   the interface hangs off (precise, needs a small Studio unit instead of the rtirq name list).
7. Verify on a fresh VM with a UKI boot setup that `limine-update` picks up the new drop-in, and that
   the `Delegate=` drop-in gives the user manager `cpuset` after a reboot.
8. Verify which Omarchy shell call returns the DND state, so session mode can read before it
   toggles.
9. Whether `session on` should also move a DAW that is already running onto the P-cores, or leave
   process placement to the cpuset alone.

## 8. Related Wave 6 deliverable on master: `audit/plugin-compat-db`

Landed alongside the Phase 1 Wave 6 tools is the Phase 3 read-only plugin compatibility database and pre-switch grader at `audit/plugin-compat-db`:

```
audit/plugin-compat-db [--json] [--db PATH] COMMAND [options]
  init                          create the database (no-op when it exists)
  import-inventory [--file PATH]
                                import one `plugin-inventory --json` report as an
                                inventory snapshot (reads stdin when --file is
                                absent or PATH is '-')
  record --plugin ID --runtime VER --grade green|amber|red
         [--loads] [--draws] [--clicks] [--keys] [--audio]
         [--license STATE] [--note TEXT]
                                record one test result; the newest record for a
                                plugin and runtime is its current grade
  grade [--runtime VER]         green/amber/red/untested summary and breakdown
  diff VER1 VER2                grade changes from runtime VER1 to VER2
                                (regressions, improvements, unchanged, only in one)
  export-html --out PATH        write a self-contained local HTML status page
                                (diffs each runtime against the one recorded before it)
```

- Options: `-h` / `--help`, `--json` (schema `omarchy-studio.plugin-compat-db.v1`), `--db PATH` (default `$XDG_DATA_HOME/omarchy-studio/plugin-compat.db`). Exit codes: `0` ok, `1` runtime error, `2` usage error.
- Read-only toward the system: never launches Wine, never loads plugins, plays no audio. `grade`, `diff`, and `export-html` open the SQLite database read-only.
