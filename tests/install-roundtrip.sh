#!/usr/bin/env bash
# tests/install-roundtrip.sh: install, use and uninstall the kit in a scratch HOME, N times
# (default 2), then prove the real user's install was not touched.
#
# Per cycle: seed user data (a state file and a saved report), install.sh --no-start, list every
# placed path, run each installed command from the scratch bin, install again (idempotent),
# uninstall.sh, and check that only the seeded user data is left. After the cycles: the failure
# paths (a foreign file in the way, an unwritable bin dir, a failing `systemctl enable` through a
# PATH shim) must give exit 1, never "Done". Module hooks: only ones install.sh placed in that run (at
# install) or recorded with a matching hash (at uninstall) are executed; a foreign module dir at install,
# a user-added module dir and a tampered hook at uninstall are never run (proved with marker files).
# Partial failures: a mixed module result (one disable ok, one failing, then fixed), an unwritable
# manifest location (nothing placed), and install.sh / uninstall.sh interrupted by SIGTERM part way
# (manifest lists exactly what is on disk, the next uninstall finishes clean).
#
# Plays no audio and opens no stream: audio-doctor runs as `--audit` (config only) and
# omarchy-audio-audit only as `--help` and with an unknown flag (both exit before any measuring), with
# logging stubs for pw-cat, pw-play, pw-metadata, sudo and stress-ng first on PATH that must stay unused.
# Module files: install.sh runs each module's detect && enable, and what enable places is the module's,
# recorded in its own manifest, not in the install manifest. The "placed equals manifest" check counts
# those through the module's status --json (pieces in state placed) plus its module-state/<name>.placed.
# With the RME on USB the rme-adi2 pieces are placed; to test the RME-absent state on the same machine, put
# a stub lsusb that exits 1 first on PATH (the module's detect then reports absent).
# It never calls the real systemctl with a write verb: the scratch unit dir is not on the user
# manager's path, so install.sh and uninstall.sh leave systemd alone; the --start test uses a shim.
set -u
REPO=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
CYCLES=${1:-2}
KIT=(audio-doctor config-audit whatis omarchy-audio-audit omarchy-audio-watch footprint pw-err-watch plugin-inventory omarchy-studio-session omarchy-studio-rates omarchy-studio-freeze omarchy-studio-runtime omarchy-studio-stems plugin-compat-db omarchy-studio)
UNIT=omarchy-audio-watch.service
FAIL=0
ok()  { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; FAIL=1; }
tilde() { sed "s|$REAL_HOME|~|g"; }

REAL_HOME=$HOME
real_snapshot() {
  local n
  echo "# bin entries"
  for n in "${KIT[@]}"; do
    if [ -L "$REAL_HOME/.local/bin/$n" ]; then echo "$n -> $(readlink "$REAL_HOME/.local/bin/$n")"
    elif [ -e "$REAL_HOME/.local/bin/$n" ]; then echo "$n file $(sha256sum <"$REAL_HOME/.local/bin/$n" | cut -c1-16)"
    else echo "$n absent"; fi
  done
  echo "# unit"
  systemctl --user show -p LoadState,ActiveState,SubState,UnitFileState,FragmentPath,MainPID "$UNIT" 2>&1
  echo "# skill dir"
  if [ -d "$REAL_HOME/.claude/skills/audio-doctor" ]; then
    (cd "$REAL_HOME/.claude/skills/audio-doctor" && find . -printf '%y %p %s %T@\n' | sort)
  else echo "absent"; fi
}

BEFORE=$(real_snapshot)
echo "== real install, before"; echo "$BEFORE" | tilde

for c in $(seq 1 "$CYCLES"); do
  S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX)
  H=$S/home
  mkdir -p "$H/.local/state/omarchy-studio/watch" "$H/reports"
  echo "user log" >"$H/.local/state/omarchy-studio/watch/2026-01-01.jsonl"
  echo "<html>my report</html>" >"$H/reports/my-audit.html"
  SEED=$( (cd "$H" && find . -type f | sort) )
  E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state"
         PATH="$H/.local/bin:$PATH")
  echo; echo "== cycle $c: scratch HOME $H"

  out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
  echo "$out" | sed 's/^/    | /'
  [ $rc = 0 ] && ok "install.sh exit 0" || bad "install.sh exit $rc"
  echo "$out" | grep -q '^Done\.' && ok "install says Done" || bad "install did not say Done"
  echo "$out" | grep -q 'systemctl not called, not started' && ok "unit installed, not started, systemd untouched" || bad "unit state line missing"

  M=$H/.local/share/audio-doctor/install-manifest
  POSTINST=$( (cd "$H" && find . \( -type f -o -type l \) | sort) )
  PLACED=$(echo "$POSTINST" | grep -vxF -f <(echo "$SEED"))
  echo "  placed (every file and link that is new after install.sh, before any command ran):"
  echo "$PLACED" | sed 's/^/    /'
  # Module-owned files, counted by each installed module itself: pieces its status --json reports as placed,
  # plus its own manifest (module-state/<name>.placed) when it wrote one.
  MODOWN=""
  for md in "$H"/.local/share/audio-doctor/modules/*/; do
    mn=$(basename "$md"); [ -x "$md/status" ] || continue
    if "${E[@]}" timeout 30 "$md/detect" >/dev/null 2>&1; then dev=present; else dev=absent; fi
    pj=$("${E[@]}" timeout 30 "$md/status" --json) || { bad "module $mn: status --json failed"; continue; }
    pp=$(echo "$pj" | python3 -I -c 'import json,sys; [print(p["path"]) for p in json.load(sys.stdin)["pieces"] if p["state"]=="placed"]')
    mm=$H/.local/share/audio-doctor/module-state/$mn.placed
    np=$(echo "$pp" | grep -c .)
    echo "  module $mn: device $dev; its status reports $np piece(s) placed${pp:+: $(echo $pp | sed "s|$H|.|g")}"
    if [ $dev = absent ]; then
      [ "$np" = 0 ] && [ ! -e "$mm" ] && ok "module $mn absent: no module pieces placed, no module manifest" \
        || bad "module $mn absent but it placed: $pp $( [ -e "$mm" ] && echo "$mm")"
    fi
    MODOWN=$(printf '%s\n%s\n%s\n' "$MODOWN" "$pp" "$( [ -e "$mm" ] && echo "$mm")")
  done
  RECORDED=$( { awk -F'\t' '$1=="f" || $1=="l" {print $2}' "$M"; echo "$M"; echo "$MODOWN"; } | grep -v '^$' | sed "s|^$H|.|" | sort)
  [ "$PLACED" = "$RECORDED" ] && ok "every placed file is in the install manifest or a module's own manifest, and every one of those was placed" \
    || { bad "placed files and manifests differ:"; diff <(echo "$RECORDED") <(echo "$PLACED") | sed 's/^/      /'; }
  n=0 missing=0
  while IFS=$'\t' read -r t p x; do n=$((n + 1)); [ -e "$p" ] || { missing=1; bad "manifest entry missing on disk: $p"; }; done <"$M"
  [ $missing = 0 ] && ok "all $n manifest entries exist"
  for k in "${KIT[@]}"; do [ -x "$H/.local/bin/$k" ] || bad "$k not executable in scratch bin"; done
  [ -L "$H/.local/bin/omarchy-studio" ] && [ "$(readlink "$H/.local/bin/omarchy-studio")" = "$REPO/omarchy-studio" ] \
    && ok "omarchy-studio is a symlink to the checkout" || bad "omarchy-studio symlink missing or wrong target"
  [ -f "$H/.config/systemd/user/$UNIT" ] && grep -q "ExecStart=$H/.local/bin/omarchy-audio-watch run" "$H/.config/systemd/user/$UNIT" \
    && ok "unit ExecStart points at the scratch bin" || bad "unit missing or ExecStart wrong"
  [ -f "$H/.claude/skills/audio-doctor/SKILL.md" ] && ok "skill placed" || bad "skill missing"

  echo "  running the installed commands from $H/.local/bin:"
  run() {  # run NAME EXPECT_REGEX ARGS...
    local name=$1 re=$2; shift 2
    local o r
    o=$("${E[@]}" timeout 60 "$H/.local/bin/$name" "$@" 2>&1); r=$?
    if [ $r = 0 ] && echo "$o" | grep -qE "$re"; then ok "$name $* -> exit 0: $(echo "$o" | grep -m1 -E "$re" | cut -c1-90)"
    else bad "$name $* -> exit $r"; echo "$o" | tail -5 | sed 's/^/      /'; fi
  }
  run whatis 'usage|whatis' --help
  run omarchy-audio-watch 'report|run'
  run footprint 'compare'
  run pw-err-watch 'usage: pw-err-watch' --help
  run plugin-inventory 'usage: plugin-inventory' --help
  run omarchy-studio-session 'usage: omarchy-studio-session' --help
  run omarchy-studio-rates 'usage: omarchy-studio-rates' --help
  run omarchy-studio-freeze 'usage: omarchy-studio-freeze' --help
  run omarchy-studio-runtime 'usage: omarchy-studio-runtime' --help
  run omarchy-studio-stems 'usage: omarchy-studio-stems' --help
  run plugin-compat-db 'usage: plugin-compat-db' --help
  run omarchy-studio 'usage: omarchy-studio' --help
  run omarchy-studio 'Installed: yes' status
  run config-audit 'config audit: [0-9]+ drop-ins read'
  run audio-doctor 'config audit: [0-9]+ drop-ins read' --audit
  if [ -x "$H/.local/bin/omarchy-audio-audit" ] && head -1 "$H/.local/bin/omarchy-audio-audit" | grep -q python3 \
     && "${E[@]}" python3 -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' "$H/.local/bin/omarchy-audio-audit"; then
    ok "omarchy-audio-audit installed, executable, parses"
  else bad "omarchy-audio-audit missing, not executable or does not parse"; fi
  # omarchy-audio-audit --help and an unknown flag must exit before any measuring: what a run would start
  # (playback stream, clock metadata, sudo, stress) is a logging stub first on PATH that must stay unused,
  # and the audit's state dir must not appear. A full run is never started here.
  mkdir -p "$S/stub"; : >"$S/stub/called"
  for t in pw-cat pw-play pw-metadata sudo stress-ng; do
    printf '#!/bin/sh\necho "%s $*" >>"%s/stub/called"\nexit 1\n' "$t" "$S" >"$S/stub/$t"; chmod +x "$S/stub/$t"
  done
  ES=("${E[@]}" PATH="$S/stub:$H/.local/bin:$PATH")
  AS=$H/.local/state/omarchy-studio/audit
  for a in -h --help; do
    o=$("${ES[@]}" timeout 20 "$H/.local/bin/omarchy-audio-audit" "$a" 2>/dev/null); r=$?
    miss=""; for f in -h --help --quick --no-root --loads --sizes --daw --first-run --sudo --label --no-disk --disk-path --root-helper --rtla --user; do
      echo "$o" | grep -qE -- "^ +(-h, )?$f[ ,]" || miss="$miss $f"; done
    [ $r = 0 ] && echo "$o" | grep -q '^usage: omarchy-audio-audit' && [ -z "$miss" ] \
      && ok "omarchy-audio-audit $a -> exit 0, usage on stdout, one line per flag" || bad "omarchy-audio-audit $a -> exit $r, missing flag lines:${miss:- none}"
  done
  o=$("${ES[@]}" timeout 20 "$H/.local/bin/omarchy-audio-audit" --no-such-flag 2>&1 >/dev/null); r=$?
  so=$("${ES[@]}" timeout 20 "$H/.local/bin/omarchy-audio-audit" --no-such-flag 2>/dev/null)
  [ $r = 2 ] && [ -z "$so" ] && echo "$o" | grep -q 'unknown argument: --no-such-flag' && echo "$o" | grep -q '^usage: omarchy-audio-audit' \
    && ok "omarchy-audio-audit --no-such-flag -> exit 2, usage on stderr, nothing on stdout" || bad "omarchy-audio-audit --no-such-flag -> exit $r"
  for cmd in pw-err-watch plugin-inventory omarchy-studio-session omarchy-studio-stems plugin-compat-db omarchy-studio; do
    o=$("${ES[@]}" timeout 20 "$H/.local/bin/$cmd" --no-such-flag 2>&1 >/dev/null); r=$?
    so=$("${ES[@]}" timeout 20 "$H/.local/bin/$cmd" --no-such-flag 2>/dev/null)
    [ $r = 2 ] && [ -z "$so" ] && echo "$o" | grep -q "^usage: $cmd" \
      && ok "$cmd --no-such-flag -> exit 2, usage on stderr, nothing on stdout" || bad "$cmd --no-such-flag -> exit $r"
  done
  for cmd in omarchy-studio-rates omarchy-studio-freeze omarchy-studio-runtime; do
    o=$("${ES[@]}" timeout 20 "$H/.local/bin/$cmd" --no-such-flag 2>&1 >/dev/null); r=$?
    so=$("${ES[@]}" timeout 20 "$H/.local/bin/$cmd" --no-such-flag 2>/dev/null)
    [ $r = 2 ] && [ -z "$so" ] && echo "$o" | grep -qE "$cmd: unknown (option|argument): --no-such-flag" \
      && echo "$o" | grep -q "try '$cmd --help'" \
      && ok "$cmd --no-such-flag -> exit 2, error on stderr, nothing on stdout" || bad "$cmd --no-such-flag -> exit $r"
  done
  [ ! -s "$S/stub/called" ] && ok "omarchy-audio-audit / pw-err-watch / plugin-inventory / omarchy-studio-session / omarchy-studio-rates / omarchy-studio-freeze / omarchy-studio-runtime / omarchy-studio-stems / plugin-compat-db / omarchy-studio --help / bad flag ran no pw-cat, pw-play, pw-metadata, sudo or stress-ng" \
    || bad "omarchy-audio-audit / pw-err-watch / plugin-inventory / omarchy-studio-session / omarchy-studio-rates / omarchy-studio-freeze / omarchy-studio-runtime / omarchy-studio-stems / plugin-compat-db / omarchy-studio --help / bad flag executed: $(cat "$S/stub/called")"
  [ ! -e "$AS" ] && ok "omarchy-audio-audit --help / bad flag left no audit state dir" || bad "omarchy-audio-audit --help / bad flag created $AS"

  # Bytecode next to the commands must all come from install.sh (it is in the manifest).
  stray_pyc=$(find "$H/.local/bin" -path '*/__pycache__/*' -type f | grep -vxF -f <(awk -F'\t' '$1=="f" {print $2}' "$M"))
  [ -z "$stray_pyc" ] && ok "every bytecode file in the bin dir after running the commands is one install.sh placed: $(cd "$H" && find .local/bin -path '*/__pycache__/*' -type f | tr '\n' ' ')" \
    || bad "Python wrote bytecode the manifest does not know: $stray_pyc"
  pyc_hash_ok=1
  while IFS=$'\t' read -r t p x; do
    case $p in */__pycache__/*) [ "$(sha256sum "$p" | cut -d' ' -f1)" = "$x" ] || { pyc_hash_ok=0; bad "Python rewrote $p after install"; } ;; esac
  done <"$M"
  [ $pyc_hash_ok = 1 ] && ok "installed bytecode unchanged after the commands ran (uninstall will match its hash)"

  # Files the commands themselves wrote while running (for example libpulse's ~/.config/pulse/cookie):
  # user data, not installed, so uninstall must keep them.
  RUNTIME=$( (cd "$H" && find . \( -type f -o -type l \) | sort) | grep -vxF -f <(echo "$POSTINST") )
  echo "  made by the commands at run time (not by install.sh): ${RUNTIME:-none}"
  EXPECT=$(printf '%s\n%s\n' "$SEED" "$RUNTIME" | grep -v '^$' | sort)

  out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
  [ $rc = 0 ] && ok "second install.sh over the first: exit 0" || { bad "second install exit $rc"; echo "$out" | tail -8; }
  [ "$(grep -c '^b' "$M")" = 1 ] && [ "$(cut -f1,2 "$M" | sort | uniq -d)" = "" ] \
    && ok "manifest after the second install: one bin-dir line, no duplicate entries" || bad "manifest has duplicates: $(cut -f1,2 "$M" | sort | uniq -d)"

  out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
  echo "$out" | sed 's/^/    | /'
  [ $rc = 0 ] && ok "uninstall.sh exit 0" || bad "uninstall.sh exit $rc"

  LEFT=$( (cd "$H" && find . -mindepth 1 \( -type f -o -type l \) | sort) )
  if [ "$LEFT" = "$EXPECT" ]; then ok "only user data is left: $(echo $LEFT)"
  else bad "files left after uninstall differ from the user data:"; diff <(echo "$EXPECT") <(echo "$LEFT") | sed 's/^/      /'; fi
  stray=$(cd "$H" && find . -mindepth 1 -type d | while read -r d; do
            echo "$EXPECT" | grep -q "^$d/" || echo "$d"; done)
  [ -z "$stray" ] && ok "no empty directories left behind" || bad "directories left: $stray"
  rm -rf "$S"
done

echo; echo "== --link mode roundtrip"
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state"
       PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --link --no-start 2>&1); rc=$?
M=$H/.local/share/audio-doctor/install-manifest
[ $rc = 0 ] && echo "$out" | grep -q '^Done\.' \
  && ok "install.sh --link --no-start exit 0, Done" || { bad "install --link: exit $rc"; echo "$out" | tail -8; }
for pair in \
  "audit/pw-err-watch:pw-err-watch" \
  "audit/plugin-inventory:plugin-inventory" \
  "audit/omarchy-studio-session:omarchy-studio-session" \
  "audit/omarchy-studio-rates:omarchy-studio-rates" \
  "audit/omarchy-studio-freeze:omarchy-studio-freeze" \
  "audit/omarchy-studio-runtime:omarchy-studio-runtime" \
  "audit/omarchy-studio-stems:omarchy-studio-stems" \
  "audit/plugin-compat-db:plugin-compat-db" \
  "omarchy-studio:omarchy-studio"; do
  src=${pair%%:*} name=${pair#*:}
  [ -L "$H/.local/bin/$name" ] && [ "$(readlink "$H/.local/bin/$name")" = "$REPO/$src" ] \
    && grep -qF "$(printf 'l\t%s\t%s' "$H/.local/bin/$name" "$REPO/$src")" "$M" \
    && ok "$name symlink placed and recorded in manifest" || bad "$name symlink missing or not in manifest"
done
"${E[@]}" timeout 20 "$H/.local/bin/pw-err-watch" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/plugin-inventory" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/omarchy-studio-session" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/omarchy-studio-rates" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/omarchy-studio-freeze" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/omarchy-studio-runtime" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/omarchy-studio-stems" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/plugin-compat-db" --help >/dev/null 2>&1 \
  && "${E[@]}" timeout 20 "$H/.local/bin/omarchy-studio" --help >/dev/null 2>&1 \
  && ok "linked pw-err-watch, plugin-inventory, omarchy-studio-session, omarchy-studio-rates, omarchy-studio-freeze, omarchy-studio-runtime, omarchy-studio-stems, plugin-compat-db and omarchy-studio --help exit 0" || bad "linked --help failed"
out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ -z "$(find "$H" -mindepth 1)" ] \
  && ok "uninstall after --link leaves zero leftovers" || { bad "uninstall after --link: exit $rc"; find "$H" -mindepth 1; }
rm -rf "$S"

echo; echo "== failure paths"
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H/.local/bin"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
echo "mine" >"$H/.local/bin/whatis"
out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'Install INCOMPLETE' && ! echo "$out" | grep -q '^Done' \
  && ok "foreign file in the way: exit 1, INCOMPLETE" || bad "foreign file: exit $rc"
[ "$(cat "$H/.local/bin/whatis")" = mine ] && ok "foreign file untouched" || bad "foreign file was changed"
"${E[@]}" "$REPO/uninstall.sh" >/dev/null 2>&1
[ "$(cd "$H" && find . -mindepth 1 | sort | tr '\n' ' ')" = "./.local ./.local/bin ./.local/bin/whatis " ] \
  && ok "uninstall after a partial install leaves only the foreign file" || bad "partial uninstall left: $(cd "$H" && find . -mindepth 1)"
rm -rf "$S"

# Bytecode Python wrote at run time that install.sh did not (for example after a Python upgrade):
# uninstall.sh reports it and leaves it.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
"${E[@]}" "$REPO/install.sh" --no-start >/dev/null 2>&1
echo "not ours" >"$H/.local/bin/__pycache__/whatiscpython-399.pyc"
out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(cat "$H/.local/bin/__pycache__/whatiscpython-399.pyc")" = "not ours" ] \
  && echo "$out" | grep -q 'whatiscpython-399.pyc (written by Python at run time, not by install.sh)' \
  && [ "$(cd "$H" && find . -mindepth 1 -type f)" = "./.local/bin/__pycache__/whatiscpython-399.pyc" ] \
  && ok "bytecode not placed by install.sh: reported and left, everything else removed" || { bad "runtime bytecode: exit $rc"; echo "$out" | tail -8; }
rm -rf "$S"

S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H/.local/bin"; chmod 555 "$H/.local/bin"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q '^FAILED:' && echo "$out" | grep -q 'copy failed\|temp file' \
  && ok "unwritable bin dir: exit 1, FAILED listed" || { bad "unwritable bin: exit $rc"; echo "$out" | tail -12; }
"${E[@]}" "$REPO/uninstall.sh" >/dev/null 2>&1; chmod 755 "$H/.local/bin"; rm -rf "$S"

# A file install.sh placed and the user then edited is not overwritten by a second install.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
"${E[@]}" "$REPO/install.sh" --no-start >/dev/null 2>&1
echo "my notes" >>"$H/.claude/skills/audio-doctor/SKILL.md"; SUM=$(sha256sum <"$H/.claude/skills/audio-doctor/SKILL.md")
out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'SKILL.md (placed by an earlier install but changed since' && [ "$(sha256sum <"$H/.claude/skills/audio-doctor/SKILL.md")" = "$SUM" ] \
  && ok "reinstall over an edited SKILL.md: left alone, reported, exit 1" || { bad "edited SKILL.md reinstall: exit $rc"; echo "$out" | tail -8; }
out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ "$(sha256sum <"$H/.claude/skills/audio-doctor/SKILL.md")" = "$SUM" ] && [ "$(cd "$H" && find . -type f)" = "./.claude/skills/audio-doctor/SKILL.md" ] \
  && ok "uninstall keeps the edited SKILL.md and removes the rest" || { bad "edited SKILL.md uninstall: exit $rc"; find "$H" -type f; }
rm -rf "$S"

# A required tool missing: the kit is installed, the pacman package is printed, exit 1. PATH is a
# directory linking every /usr/bin entry except pw-cli.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H" "$S/path"
for f in /usr/bin/*; do [ "$(basename "$f")" = pw-cli ] || ln -s "$f" "$S/path/" 2>/dev/null; done
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/path")
out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'MISSING   pw-cli  (required; pacman package: pipewire)' && echo "$out" | grep -q 'sudo pacman -S --needed pipewire' \
  && ! echo "$out" | grep -q '^Done' && [ -x "$H/.local/bin/whatis" ] \
  && ok "required pw-cli missing: package printed, kit still installed, exit 1" || { bad "missing dep: exit $rc"; echo "$out" | tail -8; }
out=$("${E[@]}" "$REPO/install.sh" --check 2>&1); rc=$?
[ $rc = 1 ] && ok "install.sh --check with pw-cli missing: exit 1" || bad "--check missing dep: exit $rc"
"${E[@]}" "$REPO/uninstall.sh" >/dev/null 2>&1
[ -z "$(find "$H" -mindepth 1)" ] && ok "uninstall after it leaves nothing" || bad "left after missing-dep test: $(find "$H" -mindepth 1)"
rm -rf "$S"

# --start in a scratch HOME: the real user manager cannot see the unit (only the read-only
# `systemctl --user show -p UnitPath` is called), so it must fail rather than claim it started.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'FAILED: --start asked for' && ! echo "$out" | grep -q '^Done' \
  && ok "--start where systemd cannot see the unit: exit 1, reported" || { bad "--start unseen unit: exit $rc"; echo "$out" | tail -8; }
"${E[@]}" "$REPO/uninstall.sh" >/dev/null 2>&1
[ -z "$(find "$H" -mindepth 1)" ] && ok "uninstall after it leaves nothing" || bad "left after --start test: $(find "$H" -mindepth 1)"
rm -rf "$S"

# The shim stands in for systemctl: it claims the scratch unit dir is on the unit path and succeeds
# or fails `enable`, so the real user manager is never called.
mk_shim() {  # mk_shim DIR HOME ENABLE_RC
  {
    echo '#!/bin/sh'
    echo "echo \"\$*\" >>'$1/shim.log'"
    echo 'case "$*" in'
    echo "  *'-p UnitPath'*) echo '$2/.config/systemd/user' ;;"
    echo "  *'-p FragmentPath'*) echo '$2/.config/systemd/user/$UNIT' ;;"
    echo "  *enable*) [ $3 = 0 ] || { echo 'Failed to enable unit: shim says no' >&2; exit 1; } ;;"
    echo 'esac'
    echo 'exit 0'
  } >"$1/systemctl"
  chmod +x "$1/systemctl"
}
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H" "$S/shim"; mk_shim "$S/shim" "$H" 0
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/shim:$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --start 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q 'enabled and started' && echo "$out" | grep -q '^Done' && grep -q 'enable --now' "$S/shim/shim.log" \
  && ok "--start with a working systemctl (shim): exit 0, enable --now called, Done" || { bad "--start happy path: exit $rc"; echo "$out" | tail -8; }
"${E[@]}" "$REPO/uninstall.sh" >/dev/null 2>&1; rm -rf "$S"

# --start when the watch command in the bin dir is a foreign file: the unit is placed but never
# enabled, since it would run a file this installer does not own (shim log shows no enable).
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H/.local/bin" "$S/shim"; mk_shim "$S/shim" "$H" 0
printf '#!/bin/sh\ntouch "%s/foreign-watch-ran"\n' "$S" >"$H/.local/bin/omarchy-audio-watch"; chmod +x "$H/.local/bin/omarchy-audio-watch"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/shim:$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'FAILED: not started' && ! grep -q 'enable' "$S/shim/shim.log" && [ ! -e "$S/foreign-watch-ran" ] \
  && ok "--start with a foreign omarchy-audio-watch: not enabled (no enable call), not run, exit 1" || { bad "--start foreign watch: exit $rc"; echo "$out" | tail -8; cat "$S/shim/shim.log"; }
"${E[@]}" "$REPO/uninstall.sh" >/dev/null 2>&1; rm -rf "$S"

# Uninstall when the installed unit file was changed after install: systemctl disable is not called,
# the unit file and the manifest stay, exit 1.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H" "$S/shim"; mk_shim "$S/shim" "$H" 0
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/shim:$H/.local/bin:$PATH")
"${E[@]}" "$REPO/install.sh" --start >/dev/null 2>&1
echo "# my change" >>"$H/.config/systemd/user/$UNIT"; : >"$S/shim/shim.log"
out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'Watch service: NOT stopped' && ! grep -q 'disable' "$S/shim/shim.log" \
  && grep -q 'my change' "$H/.config/systemd/user/$UNIT" && [ -f "$H/.local/share/audio-doctor/install-manifest" ] \
  && ok "changed unit at uninstall: not stopped (no disable call), unit and manifest kept, exit 1" || { bad "changed unit uninstall: exit $rc"; echo "$out" | tail -8; cat "$S/shim/shim.log"; }
rm -rf "$S"

# --start whose systemctl enable fails (shim).
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H" "$S/shim"; mk_shim "$S/shim" "$H" 1
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/shim:$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'FAILED to enable and start' && ! echo "$out" | grep -q '^Done' \
  && ok "--start with failing systemctl enable: exit 1, reported" || { bad "--start failure: exit $rc"; echo "$out" | tail -8; }
out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && grep -q 'disable --now' "$S/shim/shim.log" && ok "uninstall disabled the unit through the shim" || bad "uninstall with shim: exit $rc"
rm -rf "$S"

# Module hooks, with a copy of the checkout holding two fake modules: one whose device is
# "present" (detect exit 0) and one whose device is absent (detect exit 1).
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; mkdir -p "$H" "$SRC"
(cd "$REPO" && git ls-files -z | xargs -0 cp --parents -t "$SRC"); rm -rf "$SRC/modules"
for m in present absent; do
  mkdir -p "$SRC/modules/$m"
  rc=0; [ $m = absent ] && rc=1
  printf '#!/bin/sh\nexit %s\n' "$rc" >"$SRC/modules/$m/detect"
  printf '#!/bin/sh\nmkdir -p "$XDG_CONFIG_HOME/fake-%s" && touch "$XDG_CONFIG_HOME/fake-%s/on" && echo "%s pieces placed, bin=${XDG_BIN_HOME:-unset}"\n' $m $m $m >"$SRC/modules/$m/enable"
  printf '#!/bin/sh\nrm -rf "$XDG_CONFIG_HOME/fake-%s"; echo "%s pieces removed, bin=${XDG_BIN_HOME:-unset}"\n' $m $m >"$SRC/modules/$m/disable"
  chmod +x "$SRC/modules/$m/"*
done
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$SRC/install.sh" --no-start --bindir "$H/mybin" 2>&1); rc=$?
echo "$out" | sed -n '/^Modules:/,/^$/p' | sed 's/^/    | /'
[ $rc = 0 ] && echo "$out" | grep -qF "present pieces placed, bin=$H/mybin" && [ -f "$H/.config/fake-present/on" ] && [ ! -e "$H/.config/fake-absent" ] \
  && [ -x "$H/.local/share/audio-doctor/modules/present/disable" ] \
  && echo "$out" | grep -q 'Nothing in this kit restarts PipeWire' \
  && ok "modules copied; detect && enable ran for the present one only; PipeWire restart note printed; hooks got XDG_BIN_HOME = the --bindir dir" \
  || bad "module install: exit $rc"
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
echo "$out" | grep -A1 '^Module' | sed 's/^/    | /'
[ $rc = 0 ] && echo "$out" | grep -qF "present pieces removed, bin=$H/mybin" && [ ! -e "$H/.config/fake-present" ] && [ -z "$(find "$H" -mindepth 1)" ] \
  && ok "uninstall ran disable for each module with XDG_BIN_HOME = the install bin dir, and left nothing behind" || { bad "module uninstall: exit $rc"; find "$H" -mindepth 1; }
out=$("${E[@]}" "$SRC/install.sh" --no-start 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -qF "present pieces placed, bin=$H/.local/bin" \
  && ok "default install: hooks get XDG_BIN_HOME=\$HOME/.local/bin" || bad "default hook env: exit $rc"
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -qF "present pieces removed, bin=$H/.local/bin" && [ -z "$(find "$H" -mindepth 1)" ] \
  && ok "default uninstall: disable got the same XDG_BIN_HOME, nothing left" || { bad "default uninstall: exit $rc"; find "$H" -mindepth 1; }
rm -rf "$S"

# A module whose disable fails: uninstall must exit 1, keep that module's installed copy and the
# manifest, and a second uninstall (after the cause is fixed) must finish the job.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; mkdir -p "$H" "$SRC"
(cd "$REPO" && git ls-files -z | xargs -0 cp --parents -t "$SRC"); rm -rf "$SRC/modules"
mkdir -p "$SRC/modules/stuck"
printf '#!/bin/sh\nexit 0\n' >"$SRC/modules/stuck/detect"
printf '#!/bin/sh\nmkdir -p "$XDG_CONFIG_HOME/fake-stuck" && touch "$XDG_CONFIG_HOME/fake-stuck/on" && echo placed\n' >"$SRC/modules/stuck/enable"
printf '#!/bin/sh\n[ -e "%s/fixed" ] || { echo "cannot remove pieces: simulated fault"; exit 1; }\nrm -rf "$XDG_CONFIG_HOME/fake-stuck"; echo removed\n' "$S" >"$SRC/modules/stuck/disable"
chmod +x "$SRC/modules/stuck/"*
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$SRC/install.sh" --no-start 2>&1); rc=$?
[ $rc = 0 ] && [ -f "$H/.config/fake-stuck/on" ] && ok "failing-disable module: installed and enabled" || bad "stuck module install: exit $rc"
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
echo "$out" | sed -n '/^Module/,/^  [^ ]/p;/^FAILED:/,$p' | sed 's/^/    | /'
M=$H/.local/share/audio-doctor/install-manifest
[ $rc = 1 ] && echo "$out" | grep -q 'module stuck: disable exit 1' && ! echo "$out" | grep -q "removed $H/.local/share/audio-doctor/modules/stuck/" \
  && [ -x "$H/.local/share/audio-doctor/modules/stuck/disable" ] && [ -f "$M" ] && [ -f "$H/.config/fake-stuck/on" ] \
  && [ ! -e "$H/.local/bin/whatis" ] \
  && ok "disable failed: exit 1, FAILED listed, module copy and manifest kept, its pieces untouched, the rest removed" \
  || { bad "failing disable: exit $rc"; echo "$out" | tail -12; }
touch "$S/fixed"
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q 'Module stuck: disable exit 0' && [ -z "$(find "$H" -mindepth 1)" ] \
  && ok "second uninstall after the fault is fixed: disable ran again, exit 0, nothing left" || { bad "retry uninstall: exit $rc"; echo "$out" | tail -8; find "$H" -mindepth 1; }
rm -rf "$S"

# Hooks the installer did not place are never executed. Each fake hook below touches a marker file
# when it runs, so "not executed" is proven by the marker being absent, not by output alone.
mk_src() {  # mk_src DIR: a copy of the checkout with no modules/
  mkdir -p "$1"; (cd "$REPO" && git ls-files -z | xargs -0 cp --parents -t "$1"); rm -rf "$1/modules"
}
mk_mod() {  # mk_mod MODDIR TAG MARKDIR: detect exit 0, every hook touches MARKDIR/TAG-<hook>
  mkdir -p "$1"
  for h in detect enable disable status; do printf '#!/bin/sh\ntouch "%s/%s-%s"\nexit 0\n' "$3" "$2" "$h" >"$1/$h"; done
  chmod +x "$1"/*
}

# (a) A foreign module dir already sits where install.sh would copy the module: its files are not
#     overwritten, the module is reported, and neither the foreign nor the copied hooks run.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; MK=$S/marks; mkdir -p "$H" "$MK"; mk_src "$SRC"
mk_mod "$SRC/modules/clash" ours "$MK"
MD=$H/.local/share/audio-doctor/modules
mk_mod "$MD/clash" foreign "$MK"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$SRC/install.sh" --no-start 2>&1); rc=$?
echo "$out" | sed -n '/^Modules:/,/^$/p' | sed 's/^/    | /'
[ $rc = 1 ] && echo "$out" | grep -q 'clash: NOT run' && [ -z "$(ls -A "$MK")" ] && grep -q foreign-detect "$MD/clash/detect" \
  && ! grep -qP '^m\t' "$H/.local/share/audio-doctor/install-manifest" \
  && ok "foreign module dir at install: exit 1, reported, files untouched, no m line, no hook executed (marker dir empty)" \
  || { bad "foreign module at install: exit $rc, markers: $(ls "$MK")"; echo "$out" | tail -12; }
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ -z "$(ls -A "$MK")" ] && [ -x "$MD/clash/disable" ] && grep -q foreign-disable "$MD/clash/disable" \
  && echo "$out" | grep -q "clash/ (module directory install.sh did not place" \
  && ok "uninstall after it: foreign module not executed, not removed, listed" || { bad "foreign module at uninstall: exit $rc, markers: $(ls "$MK")"; echo "$out" | tail -12; }
rm -rf "$S"

# (b) A module dir the user added after install: uninstall lists it and never runs its disable.
# (c) A hook install.sh placed, changed after install: uninstall does not run it, keeps the module and
#     the manifest, exits 1; install.sh refuses to overwrite the changed hook without --force;
#     install.sh --force restores it and the next uninstall finishes.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; MK=$S/marks; mkdir -p "$H" "$MK"; mk_src "$SRC"
mk_mod "$SRC/modules/real" ours "$MK"
MD=$H/.local/share/audio-doctor/modules
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$SRC/install.sh" --no-start 2>&1); rc=$?
[ $rc = 0 ] && [ -e "$MK/ours-detect" ] && [ -e "$MK/ours-enable" ] && grep -qP "^m\t$MD/real\t" "$H/.local/share/audio-doctor/install-manifest" \
  && ok "own module: detect and enable ran from the copy this run placed, m line recorded" || { bad "own module install: exit $rc"; echo "$out" | tail -8; }
rm -f "$MK"/*
mk_mod "$MD/useradded" user "$MK"
printf '#!/bin/sh\ntouch "%s/tampered-disable"\nexit 0\n' "$MK" >"$MD/real/disable"
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
echo "$out" | sed 's/^/    | /' | grep -E 'Module|useradded|FAILED|real' | head -12
M=$H/.local/share/audio-doctor/install-manifest
[ $rc = 1 ] && [ -z "$(ls -A "$MK")" ] && echo "$out" | grep -q 'real: disable NOT run' \
  && echo "$out" | grep -q 'useradded/ (module directory install.sh did not place' && [ -x "$MD/useradded/disable" ] \
  && [ -f "$M" ] && [ -f "$MD/real/detect" ] && [ ! -e "$H/.local/bin/whatis" ] \
  && ok "user-added module and tampered hook: neither executed (marker dir empty), module and manifest kept, exit 1, the rest removed" \
  || { bad "user-added/tampered at uninstall: exit $rc, markers: $(ls "$MK")"; echo "$out" | tail -12; }
out=$("${E[@]}" "$SRC/install.sh" --no-start 2>&1); rc=$?
[ $rc = 1 ] && echo "$out" | grep -q 'real/disable (placed by an earlier install but changed since' && grep -q tampered "$MD/real/disable" \
  && [ -z "$(ls -A "$MK")" ] && ok "reinstall over the changed hook without --force: left alone, exit 1, module hooks not run" \
  || { bad "reinstall over changed hook: exit $rc, markers: $(ls "$MK")"; echo "$out" | tail -12; }
out=$("${E[@]}" "$SRC/install.sh" --no-start --force 2>&1); rc=$?
[ $rc = 0 ] && ! grep -q tampered "$MD/real/disable" && ok "install.sh --force restored the hook: exit 0" || { bad "--force restore: exit $rc"; echo "$out" | tail -8; }
rm -f "$MK"/*
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ -e "$MK/ours-disable" ] && [ ! -e "$MK/user-disable" ] && [ ! -e "$MK/tampered-disable" ] \
  && [ "$(cd "$H" && find . -mindepth 1 -type f | sort | tr '\n' ' ')" = "$(cd "$H" && find ./.local/share/audio-doctor/modules/useradded -type f | sort | tr '\n' ' ')" ] \
  && ok "after install.sh --force restored the hook: its own disable ran, the user module still not run and is all that is left" \
  || { bad "retry after tamper: exit $rc, markers: $(ls "$MK")"; echo "$out" | tail -12; find "$H" -mindepth 1 -type f; }
rm -rf "$S"

# (c2) A hook install.sh placed, deleted after install: uninstall never removes that module's other
#      files without disable having run, on the first run and on a retry (both exit 1, m line kept);
#      install.sh --force puts the hook back and the next uninstall finishes clean.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; MK=$S/marks; mkdir -p "$H" "$MK"; mk_src "$SRC"
mk_mod "$SRC/modules/gone" ours "$MK"
MD=$H/.local/share/audio-doctor/modules; M=$H/.local/share/audio-doctor/install-manifest
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
"${E[@]}" "$SRC/install.sh" --no-start >/dev/null 2>&1
rm -f "$MD/gone/disable" "$MK"/*
for try in 1 2; do
  out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
  [ $rc = 1 ] && echo "$out" | grep -q 'gone: disable NOT run' && [ -f "$MD/gone/detect" ] && [ -f "$MD/gone/enable" ] \
    && grep -qP "^m\t$MD/gone\t" "$M" && grep -qP "^f\t$MD/gone/disable\t" "$M" && [ -z "$(ls -A "$MK")" ] \
    && ok "deleted hook, uninstall run $try: exit 1, module files and its m and hook lines kept, nothing executed" \
    || { bad "deleted hook run $try: exit $rc"; echo "$out" | tail -10; cat "$M" 2>/dev/null; }
done
out=$("${E[@]}" "$SRC/install.sh" --no-start --force 2>&1); rc=$?
rm -f "$MK"/*
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ -e "$MK/ours-disable" ] && [ -z "$(find "$H" -mindepth 1)" ] \
  && ok "after install.sh --force restored the deleted hook: disable ran, exit 0, nothing left" \
  || { bad "deleted hook restore: exit $rc"; echo "$out" | tail -8; find "$H" -mindepth 1; }
rm -rf "$S"

# (d) Mixed module result: "good" disables fine, "stuck" fails. The first uninstall exits 1 and
#     rewrites the manifest to what is still on disk (good drops out, stuck stays); after the fault is
#     fixed the second uninstall finishes clean with exit 0.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; MK=$S/marks; mkdir -p "$H" "$MK"; mk_src "$SRC"
mk_mod "$SRC/modules/good" good "$MK"
mkdir -p "$SRC/modules/stuck"
printf '#!/bin/sh\nexit 0\n' >"$SRC/modules/stuck/detect"
printf '#!/bin/sh\necho placed\n' >"$SRC/modules/stuck/enable"
printf '#!/bin/sh\n[ -e "%s/fixed" ] || { echo "simulated fault"; exit 1; }\necho removed\n' "$S" >"$SRC/modules/stuck/disable"
chmod +x "$SRC/modules/stuck/"*
MD=$H/.local/share/audio-doctor/modules; M=$H/.local/share/audio-doctor/install-manifest
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
out=$("${E[@]}" "$SRC/install.sh" --no-start 2>&1); rc=$?
[ $rc = 0 ] && grep -qP "^m\t$MD/good\t" "$M" && grep -qP "^m\t$MD/stuck\t" "$M" && ok "mixed modules: both installed, both m lines" || { bad "mixed install: exit $rc"; echo "$out" | tail -8; }
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
echo "$out" | grep -E '^Module|manifest|FAILED' | sed 's/^/    | /'
stale=$(awk -F'\t' '$1!="b" && $1!="m" && !(system("test -e \"" $2 "\"")==0) {print $2}' "$M" 2>/dev/null)
[ $rc = 1 ] && [ -e "$MK/good-disable" ] && [ ! -e "$MD/good" ] && [ -x "$MD/stuck/disable" ] && [ -f "$M" ] \
  && ! grep -q "$MD/good" "$M" && grep -qP "^m\t$MD/stuck\t" "$M" && grep -qP "^f\t$MD/stuck/disable\t" "$M" && [ -z "$stale" ] \
  && [ ! -e "$H/.local/bin/whatis" ] \
  && ok "mixed uninstall: exit 1, good removed and dropped from the manifest, stuck kept and listed, manifest lists only what is on disk" \
  || { bad "mixed uninstall: exit $rc, stale: $stale"; echo "$out" | tail -12; cat "$M"; }
rm -f "$MK"/*; touch "$S/fixed"
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q 'Module stuck: disable exit 0' && [ -z "$(ls -A "$MK")" ] && [ -z "$(find "$H" -mindepth 1)" ] \
  && ok "mixed retry after the fix: exit 0, only stuck's disable ran (good not run again), nothing left" \
  || { bad "mixed retry: exit $rc, markers: $(ls "$MK")"; echo "$out" | tail -12; find "$H" -mindepth 1; }
rm -rf "$S"

# (e) The manifest location cannot be written: install.sh places nothing and exits 1.
#     (1) XDG_DATA_HOME exists but is read-only; (2) XDG_DATA_HOME lies under a regular file.
for how in readonly underfile; do
  S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H"
  if [ $how = readonly ]; then D=$H/ro-data; mkdir -p "$D"; chmod 555 "$D"
  else D=$H/afile/share; echo x >"$H/afile"; fi
  PRE=$(cd "$H" && find . | sort)
  E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$D" PATH="$H/.local/bin:$PATH")
  out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
  POST=$(cd "$H" && find . | sort)
  [ $rc = 1 ] && echo "$out" | grep -q 'nothing was placed' && [ "$PRE" = "$POST" ] \
    && ok "manifest location not writable ($how): exit 1, nothing placed (HOME tree unchanged)" \
    || { bad "unwritable manifest ($how): exit $rc"; echo "$out" | tail -6; diff <(echo "$PRE") <(echo "$POST"); }
  chmod -R u+w "$S"; rm -rf "$S"
done

# (f) install.sh interrupted mid-placement: a cp shim sends SIGTERM to install.sh on its 3rd call
#     (deterministic, no timing). The manifest written on the interrupt must list every file that is
#     on disk, and uninstall.sh must then leave the scratch HOME empty.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; mkdir -p "$H" "$S/shim"
cat >"$S/shim/cp" <<EOS
#!/bin/sh
n=\$(cat "$S/shim/n" 2>/dev/null || echo 0); n=\$((n + 1)); echo \$n >"$S/shim/n"
[ \$n -eq 3 ] && kill -TERM \$PPID
exec /usr/bin/cp "\$@"
EOS
chmod +x "$S/shim/cp"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/shim:$H/.local/bin:$PATH")
out=$("${E[@]}" "$REPO/install.sh" --no-start 2>&1); rc=$?
M=$H/.local/share/audio-doctor/install-manifest
onfs=$(cd / && find "$H" -type f ! -path "$M" | sort)
inman=$(awk -F'\t' '$1=="f" {print $2}' "$M" 2>/dev/null | sort)
[ $rc = 130 ] && echo "$out" | grep -q 'interrupted; what was placed so far' && [ -n "$onfs" ] && [ "$onfs" = "$inman" ] \
  && ok "install interrupted (SIGTERM after 2 copies): exit 130, manifest lists exactly the $(echo "$onfs" | wc -l) files on disk" \
  || { bad "interrupted install: exit $rc"; echo "$out" | tail -6; diff <(echo "$onfs") <(echo "$inman"); }
out=$("${E[@]}" "$REPO/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ -z "$(find "$H" -mindepth 1)" ] && ok "uninstall after the interrupted install: exit 0, nothing left" \
  || { bad "uninstall after interrupt: exit $rc"; echo "$out" | tail -8; find "$H" -mindepth 1; }
rm -rf "$S"

# (g) uninstall.sh interrupted mid-removal: an rm shim sends SIGTERM to uninstall.sh on its 2nd call.
#     The manifest is rewritten to what is still on disk; the next uninstall exits 0 and leaves nothing.
S=$(mktemp -d /tmp/ad-roundtrip.XXXXXX); H=$S/home; SRC=$S/src; MK=$S/marks; mkdir -p "$H" "$MK" "$S/shim"; mk_src "$SRC"
mk_mod "$SRC/modules/good" good "$MK"
E=(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$H/.local/bin:$PATH")
"${E[@]}" "$SRC/install.sh" --no-start >/dev/null 2>&1
cat >"$S/shim/rm" <<EOS
#!/bin/sh
n=\$(cat "$S/shim/n" 2>/dev/null || echo 0); n=\$((n + 1)); echo \$n >"$S/shim/n"
[ \$n -eq 2 ] && kill -TERM \$PPID
exec /usr/bin/rm "\$@"
EOS
chmod +x "$S/shim/rm"
M=$H/.local/share/audio-doctor/install-manifest
out=$(env HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" PATH="$S/shim:$H/.local/bin:$PATH" "$SRC/uninstall.sh" 2>&1); rc=$?
stale=$(while IFS=$'\t' read -r t p x; do case $t in f|l|d) [ -e "$p" ] || [ -L "$p" ] || echo "$p" ;; esac; done <"$M" 2>/dev/null)
[ $rc = 130 ] && echo "$out" | grep -q 'uninstall.sh: interrupted' && [ -f "$M" ] && [ -z "$stale" ] \
  && ok "uninstall interrupted (SIGTERM at the 2nd rm): exit 130, manifest rewritten to only what is on disk" \
  || { bad "interrupted uninstall: exit $rc, stale: $stale"; echo "$out" | tail -6; }
out=$("${E[@]}" "$SRC/uninstall.sh" 2>&1); rc=$?
[ $rc = 0 ] && [ -z "$(find "$H" -mindepth 1)" ] && ok "uninstall after the interrupted uninstall: exit 0, nothing left" \
  || { bad "uninstall after interrupted uninstall: exit $rc"; echo "$out" | tail -8; find "$H" -mindepth 1; }
rm -rf "$S"

AFTER=$(real_snapshot)
echo; echo "== real install, after"; echo "$AFTER" | tilde
if [ "$BEFORE" = "$AFTER" ]; then ok "real install identical before and after (bin links, unit state and PID, skill dir)"
else bad "real install changed:"; diff <(echo "$BEFORE") <(echo "$AFTER") | tilde; fi

echo; [ $FAIL = 0 ] && echo "RESULT: PASS ($CYCLES cycles)" || echo "RESULT: FAIL"
exit $FAIL
