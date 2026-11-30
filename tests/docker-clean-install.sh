#!/usr/bin/env bash
# tests/docker-clean-install.sh: clean-install test of the committed checkout in a fresh archlinux:latest
# container with no RME ADI-2 Pro visible. Opt-in and standalone: the merge gate runs every tests/*.sh with no
# arguments, so without DOCKER_CLEAN_INSTALL=1 this prints SKIP and exits 0 before touching docker.
#
#   DOCKER_CLEAN_INSTALL=1 tests/docker-clean-install.sh     (needs docker and network for pacman)
#
# What it does:
#   host       git bundle of HEAD (committed state only; a dirty tree is reported), one container with a unique
#              name, removed by a trap on EXIT/INT/TERM and explicitly at the end, then proved gone.
#   root       one 'pacman -Syu --needed' for git and the kit's required packages (the same table as install.sh
#              check_deps), and a non-root user (install.sh and uninstall.sh refuse root).
#   non-RME    /sys/bus/usb and /sys/class/sound are masked with an empty tmpfs (docker already masks
#              /proc/asound); the run aborts unless modules/rme-adi2/detect says absent and no 2a39:3fd2 is seen.
#   user       git clone of the bundle, then
#                ./omarchy-studio install --first-run --no-audio            exit 0, Done, first-run report
#                omarchy-studio status --json                               installed, every command ok, no rme-adi2 row
#                omarchy-studio first-run --no-audio --json                 no_audio true, plays_audio false
#                omarchy-studio update --json                               no pending migrations
#                <cmd> --help (exit 0) and <cmd> --bogus-flag (exit 2)      for every installed command
#                python3 -I tests/test_*.py                                 the unit suites, from the clone
#                ./omarchy-studio undo                                      exit 0
#              and asserts 0 leftovers (HOME after undo equals HOME before install) and 0 RME errors.
#
# Plays no audio: no /dev/snd, no PipeWire socket, no XDG_RUNTIME_DIR, no --device is given to the container,
# and the PipeWire tools are installed but no daemon runs. Exit 0 all checks passed, 1 a check failed or the
# environment (docker, image, network) is missing when opted in.
set -u

if [ "${1:-}" = "--inner-root" ] || [ "${1:-}" = "--inner-user" ]; then :
elif [ "${DOCKER_CLEAN_INSTALL:-0}" != 1 ]; then
  echo "SKIP docker-clean-install: opt-in, run with DOCKER_CLEAN_INSTALL=1 $0"
  exit 0
fi

IMAGE=${DOCKER_CLEAN_INSTALL_IMAGE:-archlinux:latest}
TUSER=tester
SRC=/work/audio-doctor
KIT=(audio-doctor config-audit whatis omarchy-audio-audit omarchy-audio-watch footprint pw-err-watch plugin-inventory omarchy-studio-session omarchy-studio-rates omarchy-studio-freeze omarchy-studio-runtime omarchy-studio-stems plugin-compat-db omarchy-studio)
PKGS=(git python pipewire pipewire-audio wireplumber libpulse usbutils rt-tests)
RME_ID=2a39:3fd2

# ------------------------------------------------------------------ inside the container, as root
if [ "${1:-}" = "--inner-root" ]; then
  echo "== container: $(. /etc/os-release && echo "$PRETTY_NAME"), kernel $(uname -r)"
  echo "== pacman -Syu --needed ${PKGS[*]}"
  pacman -Syu --noconfirm --needed "${PKGS[@]}" >/tmp/pacman.log 2>&1 || { tail -30 /tmp/pacman.log; echo "FAIL pacman"; exit 1; }
  tail -3 /tmp/pacman.log
  useradd -m -s /bin/bash "$TUSER" || { echo "FAIL useradd"; exit 1; }
  mkdir -p /work && chown "$TUSER:" /work
  TH=$(getent passwd "$TUSER" | cut -d: -f6)
  exec runuser -u "$TUSER" -- env -i HOME="$TH" USER="$TUSER" LOGNAME="$TUSER" LANG=C.UTF-8 \
    PATH="$TH/.local/bin:/usr/local/bin:/usr/bin" bash /t/docker-clean-install.sh --inner-user
fi

# ------------------------------------------------------------------ inside the container, as the test user
if [ "${1:-}" = "--inner-user" ]; then
  FAIL=0 RMEERR=0
  ok()  { echo "  ok    $*"; }
  bad() { echo "  FAIL  $*"; FAIL=1; }
  rmebad() { echo "  FAIL  RME: $*"; FAIL=1; RMEERR=$((RMEERR + 1)); }
  LOGS=/tmp/logs; mkdir -p "$LOGS"
  # capture NAME CMD...: stdout to $LOGS/NAME.out, stderr to $LOGS/NAME.err, exit code in $RC
  capture() { local n=$1; shift; "$@" >"$LOGS/$n.out" 2>"$LOGS/$n.err"; RC=$?; }
  jq_py() { local code=$1; shift; python3 -I -c "import json,sys; d=json.load(open(sys.argv[1])); $code" "$@"; }

  echo "== user $(id -un) (uid $(id -u)), HOME $HOME"
  git clone -q /t/repo.bundle "$SRC" || { echo "FAIL git clone"; exit 1; }
  cd "$SRC" || exit 1
  echo "== cloned $(git rev-parse HEAD) into $SRC"

  echo "== non-RME precheck"
  if modules/rme-adi2/detect >/dev/null 2>&1; then echo "ABORT: modules/rme-adi2/detect says the RME is here: container is not non-RME"; exit 1; fi
  if lsusb -d "$RME_ID" >/dev/null 2>&1 || grep -rqs 2a39 /sys/bus/usb/devices/*/idVendor /proc/asound/card*/usbid; then
    echo "ABORT: $RME_ID visible in the container: container is not non-RME"; exit 1
  fi
  ok "rme-adi2 detect exits 1, no $RME_ID on lsusb, /sys/bus/usb or /proc/asound"

  snap() { (cd "$HOME" && find . -mindepth 1 -printf '%y %p\n' | sort); }
  BEFORE=$(snap)
  echo "== HOME before install: $(echo "$BEFORE" | grep -c .) entries"; echo "$BEFORE" | sed 's/^/    /'

  echo "== ./omarchy-studio install --first-run --no-audio"
  capture install ./omarchy-studio install --first-run --no-audio
  sed 's/^/    | /' "$LOGS/install.out" "$LOGS/install.err"
  [ $RC = 0 ] && ok "install exit 0" || bad "install exit $RC"
  grep -q '^Done\.' "$LOGS/install.out" && ok "install says Done" || bad "install did not say Done"
  grep -qi 'baseline\|recommend' "$LOGS/install.out" && ok "first-run report printed after the install" || bad "no first-run report in the install output"
  M=$HOME/.local/share/audio-doctor/install-manifest
  [ -f "$M" ] && ok "install manifest: $(wc -l <"$M") entries" || bad "no install manifest at $M"
  for k in "${KIT[@]}"; do [ -x "$HOME/.local/bin/$k" ] || bad "$k not installed in ~/.local/bin"; done
  [ $FAIL = 0 ] && ok "all ${#KIT[@]} commands installed: ${KIT[*]}"
  [ ! -e "$HOME/.local/share/audio-doctor/module-state/rme-adi2.placed" ] && ok "rme-adi2 placed nothing (no module manifest)" \
    || rmebad "rme-adi2 module manifest written on a non-RME machine"
  for f in .config/wireplumber/wireplumber.conf.d/50-rme-adi2.conf .config/pipewire/pipewire.conf.d/50-rme-adi2-stereo.conf .local/bin/studio-keepalive; do
    [ ! -e "$HOME/$f" ] || rmebad "rme-adi2 piece placed: ~/$f"
  done

  echo "== omarchy-studio status --json"
  capture status omarchy-studio status --json
  [ $RC = 0 ] && ok "status --json exit 0" || bad "status --json exit $RC"
  if out=$(jq_py '
i=d["install"]; h=d["hardware"]; kit=sys.argv[2].split()
assert d["command"]=="status", "command"
assert i["installed"] is True, "installed is not true"
cmds={c["name"]: c["state"] for c in i["commands"]}
miss=[k for k in kit if cmds.get(k)!="ok"]
assert not miss, "commands not ok: %r" % {k: cmds.get(k) for k in miss}
assert not any(m["name"]=="rme-adi2" for m in i["modules"]), "rme-adi2 row on a non-RME machine: %r" % i["modules"]
assert not any(c.get("usb_id")=="2a39:3fd2" or c.get("vendor")=="RME" for c in h["audio"]), "RME card in hardware.audio"
assert "2a39:3fd2" not in json.dumps(d), "RME usb id in status"
print("version", d["version"], "| installed | %d commands ok | modules %r | %d audio cards" % (len(cmds), [m["name"] for m in i["modules"]], len(h["audio"])))
' "$LOGS/status.out" "${KIT[*]}" 2>&1); then ok "status --json: $out"; else bad "status --json: $out"; fi
  # As the verify skill's no-audio tier: once detect says absent, no RME specific command runs (no module status,
  # no studio-keepalive); the placed-pieces checks above read the files only.
  echo "  skip  rme-adi2 status / studio-keepalive: detect reports the device absent"

  echo "== omarchy-studio first-run --no-audio --json"
  capture first-run omarchy-studio first-run --no-audio --json
  [ $RC = 0 ] || [ $RC = 1 ] && ok "first-run --no-audio --json exit $RC (0 ok, 1 a finding)" || bad "first-run --no-audio --json exit $RC"
  if out=$(jq_py '
assert d["no_audio"] is True, "no_audio"; assert d["plays_audio"] is False, "plays_audio"
assert "2a39:3fd2" not in json.dumps(d), "RME usb id in first-run"
print("no_audio true, plays_audio false,", len(d.get("recommendations", [])), "recommendations")
' "$LOGS/first-run.out" 2>&1); then ok "first-run json: $out"; else bad "first-run json: $out"; fi

  echo "== omarchy-studio update --json"
  capture update omarchy-studio update --json
  [ $RC = 0 ] && ok "update --json exit 0" || bad "update --json exit $RC"
  if out=$(jq_py '
assert d["command"]=="update", "command"
mg=d["migrations"]; pend=mg.get("pending") if isinstance(mg, dict) else None
assert pend is not None, "no migrations.pending in %r" % (mg,)
assert not pend, "pending migrations after a fresh install: %r" % (pend,)
print("version", d.get("version"), "| migrations pending: none")
' "$LOGS/update.out" 2>&1); then ok "update json: $out"; else bad "update json: $out"; fi

  echo "== --help and an unknown flag, every installed command"
  for k in "${KIT[@]}"; do
    capture "help-$k" timeout 60 "$HOME/.local/bin/$k" --help
    [ $RC = 0 ] && [ -s "$LOGS/help-$k.out" ] && ok "$k --help -> exit 0: $(head -1 "$LOGS/help-$k.out" | cut -c1-80)" \
      || { bad "$k --help -> exit $RC"; tail -3 "$LOGS/help-$k.out" "$LOGS/help-$k.err" | sed 's/^/      /'; }
    capture "bogus-$k" timeout 60 "$HOME/.local/bin/$k" --bogus-flag
    [ $RC = 2 ] && ok "$k --bogus-flag -> exit 2: $(head -1 "$LOGS/bogus-$k.err" | cut -c1-80)" \
      || { bad "$k --bogus-flag -> exit $RC (want 2)"; tail -3 "$LOGS/bogus-$k.out" "$LOGS/bogus-$k.err" | sed 's/^/      /'; }
  done

  echo "== unit test suites (python3 -I tests/test_*.py, from the clone)"
  for t in tests/test_*.py; do
    capture "unit-$(basename "$t" .py)" timeout 600 python3 -I "$t"
    tl=$(tail -1 "$LOGS/unit-$(basename "$t" .py).err")
    [ $RC = 0 ] && ok "$t: $(grep -m1 '^Ran ' "$LOGS/unit-$(basename "$t" .py).err") $tl" \
      || { bad "$t exit $RC"; tail -15 "$LOGS/unit-$(basename "$t" .py).err" | sed 's/^/      /'; }
  done

  echo "== ./omarchy-studio undo"
  capture undo ./omarchy-studio undo
  sed 's/^/    | /' "$LOGS/undo.out" "$LOGS/undo.err"
  [ $RC = 0 ] && ok "undo exit 0" || bad "undo exit $RC"
  AFTER=$(snap)
  LEFT=$(comm -13 <(echo "$BEFORE") <(echo "$AFTER") | grep -c .)
  GONE=$(comm -23 <(echo "$BEFORE") <(echo "$AFTER") | grep -c .)
  if [ "$LEFT" = 0 ] && [ "$GONE" = 0 ]; then ok "0 leftovers: HOME after undo equals HOME before install ($(echo "$AFTER" | grep -c .) entries)"
  else bad "$LEFT leftover(s), $GONE pre-existing entr(ies) removed:"; diff <(echo "$BEFORE") <(echo "$AFTER") | sed 's/^/      /'; fi
  [ ! -e "$HOME/.local/bin/omarchy-studio" ] && ok "omarchy-studio link removed" || bad "omarchy-studio still in ~/.local/bin"

  echo "== RME errors in every captured output"
  hits=$(grep -iE 'rme|adi-?2' "$LOGS"/*.out "$LOGS"/*.err 2>/dev/null | grep -iE 'error|fail|traceback|exception|denied' \
         | grep -v '^/tmp/logs/unit-' || true)
  if [ -n "$hits" ]; then echo "$hits" | sed 's/^/      /'; RMEERR=$((RMEERR + $(echo "$hits" | grep -c .))); FAIL=1; fi
  [ "$RMEERR" = 0 ] && ok "0 RME errors (no rme-adi2 piece placed, no $RME_ID anywhere, no RME error line)" || bad "$RMEERR RME error(s)"
  echo "RESULT leftovers=$LEFT rme_errors=$RMEERR fail=$FAIL"
  exit $FAIL
fi

# ------------------------------------------------------------------ on the host
REPO=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
command -v docker >/dev/null || { echo "FAIL docker-clean-install: docker not found"; exit 1; }
docker info >/dev/null 2>&1 || { echo "FAIL docker-clean-install: docker daemon not reachable"; exit 1; }
SHA=$(git -C "$REPO" rev-parse HEAD) || { echo "FAIL docker-clean-install: $REPO is not a git checkout"; exit 1; }
DIRTY=$(git -C "$REPO" status --porcelain | grep -c .)
[ "$DIRTY" = 0 ] || echo "WARN: $DIRTY uncommitted change(s) in the checkout are NOT tested (only HEAD is bundled)"
T=$(mktemp -d /tmp/docker-clean-install.XXXXXX)
NAME=omarchy-clean-install-$$-$RANDOM
cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1
  rm -rf "$T"
}
trap cleanup EXIT
trap 'echo "INTERRUPTED: removing container $NAME"; exit 130' INT TERM

echo "== docker-clean-install: commit $SHA, image $IMAGE, container $NAME"
git -C "$REPO" bundle create "$T/repo.bundle" HEAD >/dev/null 2>&1 || { echo "FAIL git bundle"; exit 1; }
cp "$REPO/tests/docker-clean-install.sh" "$T/" && chmod 755 "$T" "$T/docker-clean-install.sh" && chmod 644 "$T/repo.bundle"
docker pull -q "$IMAGE" >/dev/null || { echo "FAIL docker pull $IMAGE"; exit 1; }
echo "== image $(docker image inspect -f '{{.Id}}' "$IMAGE" | cut -c1-19)"

docker run --name "$NAME" --pull never \
  --mount type=bind,source="$T",target=/t,readonly \
  --mount type=tmpfs,destination=/sys/bus/usb \
  --mount type=tmpfs,destination=/sys/class/sound \
  "$IMAGE" bash /t/docker-clean-install.sh --inner-root &
# In the background with wait, so INT/TERM reach the traps at once (bash defers them while a foreground child
# runs) and cleanup's docker rm -f stops the container part way.
wait $!
rc=$?

docker rm -f "$NAME" >/dev/null 2>&1
if [ -z "$(docker ps -aq --filter "name=^${NAME}\$")" ]; then echo "  ok    container $NAME removed (docker ps -a: none)"
else echo "  FAIL  container $NAME still present"; rc=1; fi
if [ $rc = 0 ]; then echo "PASS docker-clean-install: commit $SHA on $IMAGE"; else echo "FAIL docker-clean-install: exit $rc"; fi
exit $rc
