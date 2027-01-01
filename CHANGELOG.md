# Changelog

## Unreleased
- New commands: `--status`, `--resume NAME`, `--check-config`.
- New options: `--timestamps`; settings `notify_cmd` and `idle_alert_checks`.
- Per-kind `ignore` patterns, so a ticking timer can't hide a stalled agent.
- `--explain NAME` (with `--screen FILE`) shows which patterns decided a pane's state.
- `examples/three-kinds.toml`: a documented config for three kinds of pane.
- Relative paths in the config resolve against the config file.
- A bad regex is rejected at startup.
- Unit tests that need no tmux, bash and zsh completions, a man page,
  systemd and cron examples, CI.

## Initial release
- Classify panes, feed idle ones from a queue, alert on stalls, errors and
  permission prompts. Never answers a prompt.
