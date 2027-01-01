# dark-factory-manager

**Keeps the dark factory running. Calls you only when something's on fire.**

A small tmux supervisor for running several AI coding agents unattended (lights-out operation). One Python 3 file, standard library only.

## What it does in 60 seconds

Every pass, for each configured tmux pane, `babysitter` captures the bottom of the screen and classifies it:

| state | meaning | action |
|---|---|---|
| idle | agent is at its prompt | pop the first line of that pane's queue file and send it |
| busy | agent is working | nothing |
| errored | error pattern on screen | twice in a row: pause the pane, `ALERT` |
| stalled | screen unchanged for N checks while not idle | `ALERT` (once) |
| waiting | permission prompt on screen | `ALERT`. It never answers. |
| starving | idle with an empty queue for `idle_alert_checks` checks (off by default) | `ALERT` (once) |

It prints **only** `ALERT ...` lines (add `-v` for per-pane state, `--timestamps` to stamp each alert for a log file). Quiet by default. Set `notify_cmd` in the config to also run a program of your choice on each alert; the alert text is appended as its last argument and no shell is involved.

```sh
tmux -L factory new-session -d -s factory   # agents live on a dedicated socket
./babysitter --config babysitter.toml --check-config         # do the targets and queues exist?
./babysitter --config babysitter.toml --once --dry-run -v   # look, don't touch
./babysitter --config babysitter.toml --interval 30         # keep watching
./babysitter --config babysitter.toml --health              # is the watcher itself alive?
./babysitter --config babysitter.toml --status              # last known state of every pane
./babysitter --config babysitter.toml --explain worker-a    # which patterns decide that pane right now
```

Relative `state_dir`, `socket_path` and `queue` paths are read relative to the config file, so it behaves the same from cron as from your shell. Queue files are one task per line; blank lines and `#` comments are skipped. A paused pane resumes with `./babysitter --config babysitter.toml --resume NAME` (or by deleting `<state_dir>/<name>.paused`; `--resume` also clears the error streak).

## Config

See `babysitter.toml`. Each `[[panes]]` entry has a `name`, an explicit tmux `target`, an agent `kind` and a `queue` file. A *kind* is four lists of regexes: `idle`, `busy`, `error`, `permission`, plus an optional `ignore` list of patterns (timers, spinners) that are blanked out before the "screen unchanged" check, so an agent whose elapsed-time counter ticks can still be caught when it hangs. The built-in `generic` defaults and the commented examples are **starting points to tune** against what your own agents actually print. They are not matched to any specific product's screen.

`examples/three-kinds.toml` is a worked config with three kinds of pane (a chat-style agent, a REPL-style agent and a build loop), covered by the unit tests.

To tune a kind, run `--explain NAME` against a live pane, or save a screen to a file and pass `--screen FILE`: it prints which regex matched in each category and why the state came out as it did. It only reads.

Python 3.11+ reads the config with `tomllib`; older Pythons use a small built-in parser that handles the subset the sample uses (tables, `[[panes]]`, single-line strings, numbers, booleans and string arrays).

## Tuning a kind

1. Capture what the pane shows in each state you care about (`tmux -L factory capture-pane -p -t factory:0.0 > idle.txt`, then again while busy, at a permission prompt and after an error).
2. Run `./babysitter --config babysitter.toml --explain NAME --screen idle.txt` for each file. It says which regex decided, or that none did.
3. Fix the regexes until every saved screen gives the state you expect. Order matters: permission beats busy, busy beats error, and idle is judged only on the last non-blank line.
4. Put anything that ticks while nothing happens (timers, spinners, percentages) under `ignore`.
5. Finish with `--once --dry-run -v` against the live panes.

See `examples/three-kinds.toml` for three worked kinds.

## Safety

- **It never approves permission prompts.** A permission prompt raises an ALERT and nothing is typed.
- **No default tmux server.** The config must name a socket (`socket` for `tmux -L`, or `socket_path` for `tmux -S`) and every pane needs an explicit target. Otherwise it refuses to start, so it can't wander into your personal sessions.
- `--dry-run` shows decisions and sends nothing, pops nothing, writes nothing.
- `test.sh` runs only against a private tmux server on its own socket and kills only that server.

## Things we learned the hard way

- Send text with `tmux send-keys -l`, then send Enter in a separate call after a short sleep. Doing both at once races.
- Never nudge the same pane twice in a row unless its output changed in between.
- A pane whose output is unchanged for N checks is stalled, even if it claims to be busy.
- After repeated errored turns, pause the queue. Don't retry forever.
- A watcher must itself be re-armed. A silent watcher that expired once cost us 9 hours overnight, so this one writes a heartbeat each pass (`--health` checks it; run that from cron or another watcher) and prints an ALERT if it is stopped or crashes.
- Quiet by default: if it talks all the time, nobody reads it.

## Honest limits

- Screen-scraping is heuristic. Bad regexes give wrong states; tune them and use `--dry-run -v` first.
- Queue entries are single lines; one line is sent per idle moment.
- "Idle" can't tell whether the last task succeeded, only that the prompt is back.
- If the watcher dies hard (`kill -9`, machine sleep) it can't alert about itself. Something else must run `--health`.
- Tested on tmux 3.x only.

## Test

```sh
./test.sh
```

MIT licensed. Part of [github.com/aion-llm](https://github.com/aion-llm).
