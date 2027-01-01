#!/bin/sh
# Tests run ONLY on a private tmux server (separate socket). They never touch
# your real tmux sessions, and only that private server is killed afterwards.
if ! command -v tmux >/dev/null 2>&1; then echo "SKIP: tmux not installed, tests not run"; exit 0; fi
HERE=$(cd "$(dirname "$0")" && pwd)
SOCK="babysitter-test-$$"
W=$(mktemp -d)
T() { tmux -f /dev/null -L "$SOCK" "$@"; }
cleanup() { T kill-server >/dev/null 2>&1; rm -rf "$W"; }
trap cleanup EXIT
fail=0
ok()  { echo "ok   - $1"; }
bad() { echo "FAIL - $1"; fail=1; }
has() { echo "$2" | grep -q "$3" && ok "$1" || { bad "$1"; echo "$2" | sed 's/^/     | /'; }; }
lacks() { echo "$2" | grep -q "$3" && { bad "$1"; echo "$2" | sed 's/^/     | /'; } || ok "$1"; }

python3 "$HERE/test_unit.py" >/dev/null 2>&1 && ok "unit tests pass" || bad "unit tests pass"

# Imitated agents
cat > "$W/idle.sh" <<'S'
while true; do printf '> '; read l; echo "did: $l"; done
S
cat > "$W/busy.sh" <<'S'
i=0; while true; do i=$((i+1)); echo "working... step $i"; sleep 0.2; done
S
cat > "$W/err.sh" <<'S'
echo "Error: boom"; sleep 600
S
cat > "$W/perm.sh" <<'S'
echo "Allow this command? (y/n)"; sleep 600
S
cat > "$W/deaf.sh" <<'S'
stty -echo; printf '> '; sleep 600
S
cat > "$W/stall.sh" <<'S'
echo "working..."; sleep 600
S

T new-session -d -s t -x 100 -y 20 "sh $W/idle.sh"
T new-window -t t: "sh $W/busy.sh"
T new-window -t t: "sh $W/err.sh"
T new-window -t t: "sh $W/perm.sh"
T new-window -t t: "sh $W/stall.sh"
T new-window -t t: "sh $W/deaf.sh"
sleep 1

printf 'task one\ntask two\n' > "$W/q-idle.txt"
printf 'never sent\n' > "$W/q-err.txt"
printf 'first\nsecond\n' > "$W/q-deaf.txt"
cat > "$W/cfg.toml" <<EOF2
[settings]
socket = "$SOCK"
state_dir = "$W/state"
stall_checks = 3
error_limit = 2
[[panes]]
name = "idler"
target = "t:0"
queue = "$W/q-idle.txt"
[[panes]]
name = "busy"
target = "t:1"
[[panes]]
name = "err"
target = "t:2"
queue = "$W/q-err.txt"
[[panes]]
name = "perm"
target = "t:3"
[[panes]]
name = "stall"
target = "t:4"
[[panes]]
name = "deaf"
target = "t:5"
queue = "$W/q-deaf.txt"
EOF2
B="python3 $HERE/babysitter --config $W/cfg.toml"
: > "$W/all.log"

# refuses without explicit socket
printf '[[panes]]\nname="x"\ntarget="t:0"\n' > "$W/nosock.toml"
out=$(python3 "$HERE/babysitter" --config "$W/nosock.toml" --once 2>&1); [ $? -ne 0 ] && ok "refuses without explicit socket" || bad "refuses without explicit socket"

# dry run sends nothing, changes nothing
out=$($B --once --dry-run); has "dry-run reports it would send" "$out" "DRY-RUN would send"
[ "$(cat "$W/q-idle.txt" | wc -l | tr -d ' ')" = 2 ] && ok "dry-run leaves queue intact" || bad "dry-run leaves queue intact"
[ ! -d "$W/state" ] && ok "dry-run writes no state" || bad "dry-run writes no state"
lacks "dry-run sent no keys" "$(T capture-pane -p -t t:0)" "did:"

# pass 1: classification + one nudge
out=$($B --once -v | tee -a "$W/all.log"); sleep 1
has "idle pane classified idle" "$out" "\[idler\] state=idle"
has "busy pane classified busy" "$out" "\[busy\] state=busy"
has "error pane classified errored" "$out" "\[err\] state=errored"
has "permission pane classified waiting" "$out" "\[perm\] state=waiting"
has "permission alert raised" "$out" "ALERT perm: waiting for a human"
has "nudge landed" "$(T capture-pane -p -t t:0)" "did: task one"
[ "$(wc -l < "$W/q-idle.txt" | tr -d ' ')" = 1 ] && ok "queue popped once" || bad "queue popped once"

# pass 2: output changed after the nudge, so the next task may go
out=$($B --once -v | tee -a "$W/all.log"); sleep 1
has "second task sent after output changed" "$(T capture-pane -p -t t:0)" "did: task two"

# deaf pane: screen never changes after a nudge -> exactly one line consumed across passes
[ "$(wc -l < "$W/q-deaf.txt" | tr -d ' ')" = 1 ] && ok "deaf pane nudged once" || bad "deaf pane nudged once"
out=$($B --once -v | tee -a "$W/all.log")
has "no double nudge when output unchanged" "$out" "not nudging again"
[ "$(wc -l < "$W/q-deaf.txt" | tr -d ' ')" = 1 ] && ok "deaf queue not consumed again" || bad "deaf queue not consumed again"

# err pane: two checks already happened in passes 1,2 -> paused
[ -f "$W/state/err.paused" ] && ok "pane paused after repeated errors" || bad "pane paused after repeated errors"
out=$($B --once -v | tee -a "$W/all.log"); has "paused pane is skipped" "$out" "\[err\] paused"
[ "$(cat "$W/q-err.txt")" = "never sent" ] && ok "paused pane's queue untouched" || bad "paused pane's queue untouched"

grep -q "ALERT err: errored 2 checks in a row, queue paused" "$W/all.log" && ok "pause raised an ALERT" || bad "pause raised an ALERT"
# stall: pass count so far >= 3 with unchanged output
$B --once >> "$W/all.log"; $B --once >> "$W/all.log"
grep -q "ALERT stall: stalled" "$W/all.log" && ok "stall alert raised" || bad "stall alert raised"
lacks "busy spinner not stalled" "$(cat "$W/all.log")" "ALERT busy"

# quiet by default: a later pass prints nothing new for already-alerted panes
out=$($B --once); [ -z "$out" ] && ok "quiet by default (no repeat alerts)" || { bad "quiet by default"; echo "$out"; }

# health
out=$($B --health); has "health reports ok" "$out" "babysitter ok"
echo 0 > "$W/state/heartbeat"
out=$($B --health); has "stale heartbeat alerts" "$out" "ALERT babysitter"

out=$($B --status); has "status lists the paused pane" "$out" "err .*paused"
has "status lists the idle pane" "$out" "idler .*idle"

out=$($B --check-config); rc=$?
[ $rc = 0 ] && ok "check-config passes on a healthy config" || bad "check-config passes on a healthy config"
has "check-config lists the panes" "$out" "idler .*ok"
sed 's/t:3/t:9/' "$W/cfg.toml" > "$W/cfg2.toml"
out=$(python3 "$HERE/babysitter" --config "$W/cfg2.toml" --check-config); rc=$?
{ [ $rc = 1 ] && echo "$out" | grep -q "t:9 not found"; } && ok "check-config flags a missing target" || bad "check-config flags a missing target"

# completions must mention every option
for opt in $(python3 "$HERE/babysitter" --help | grep -o -- '--[a-z-]*' | sort -u); do
    grep -q -- "$opt" "$HERE/completions/babysitter.bash" && grep -q -- "$opt" "$HERE/completions/_babysitter" \
        && ok "completions know $opt" || bad "completions know $opt"
done

[ $fail = 0 ] && echo "ALL PASSED" || echo "SOME FAILED"
exit $fail
