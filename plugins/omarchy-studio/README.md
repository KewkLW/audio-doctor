# Omarchy Studio Shell Plugin (`omarchy.studio`)

Native Omarchy shell bar widget and popup card for live PipeWire audio graph telemetry, Session Mode control, and Paused Background Apps management.

## Files

- `manifest.json`: Omarchy shell plugin manifest (`schemaVersion: 1`, id `omarchy.studio`, kind `bar-widget`).
- `BarWidget.qml`: Bar button (`BarWidget` + `WidgetButton` + `Translations`) and background process polling.
- `StudioPopup.qml`: `PopupCard` UI with Session Mode toggle, PipeWire graph metrics, Paused Background Apps list, and Whitelisted (Never Pause) list.
- `StudioModel.js`: Pure JS JSON parsing, telemetry merging, identifier validation, and plain text sanitization.
- `PlainText.qml`: Shared `Text` element pinned to `Text.PlainText`.
- `i18n/en.json`: English translation catalog read via `Translations`.

## Data Sources and Commands

All commands run via `Quickshell.Io.Process` using direct argument arrays (no shell interpolation):

1. Live PipeWire graph telemetry:
   - `omarchy-studio status --graph --json` (`graph.quantum`, `graph.rate`, `graph.latency_ms`, `graph.dsp_load`)
   - `pw-err-watch --once --json` (`driver.quantum`, `driver.rate`, `driver.latency_ms`, `driver.dsp_load`, `driver.xruns`, `total_errors`)
2. Session Mode and Paused Background Apps (`omarchy-studio.session.v1`):
   - `omarchy-studio-session status --json` (`state`, `paused` list of `{id, label, since, active_state, freezer_state}`, `whitelisted` list of `{id, label}`)
   - `omarchy-studio-session on` / `omarchy-studio-session off`
   - `omarchy-studio-session unpause <id>`
   - `omarchy-studio-session whitelist add <id>`
   - `omarchy-studio-session whitelist remove <id>`

## Installation and Verification

This directory is staged in the repository with first-party id `omarchy.studio` and does not modify `~/.config/omarchy/plugins/` automatically. Note that `omarchy plugin validate` reserves the `omarchy.*` namespace for first-party plugins in `$OMARCHY_PATH/shell/plugins/`. To preview in the Omarchy shell without touching the live bar:

```bash
omarchy agent look plugin ./plugins/omarchy-studio
```

Left click the bar widget to open or close the popup card. Right click to refresh telemetry immediately.

## UI Safety

- Every plugin text element uses `PlainText` (`textFormat: Text.PlainText`).
- Dynamic values passed into Omarchy tooltip sinks are stripped of control characters and angle brackets and clamped to bounded lengths.
- Action item identifiers are validated before execution (non-empty, bounded length, no control characters, no leading hyphen).
- Collections are capped to 64 items and JSON responses to 128 KiB.
