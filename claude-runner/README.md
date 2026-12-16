# Claude runner

`~/Automation/bin/claude-run` is the one way unattended jobs on this Mac ask
Claude a question. Docs Scout uses it now. Personal Plaud, Church Announcements
and My Memo follow once it has had a few good days.

## Using it

```sh
printf '%s' "$prompt" | ~/Automation/bin/claude-run --model sonnet --timeout 300 --caller docs-scout
```

- The prompt goes in on stdin. The answer comes out on stdout, nothing else.
- On failure stdout is empty and stderr has one short line. Only a recognised
  sign-in or limit message from Claude is repeated; any other output may hold
  the prompt or answer and is never shown or logged.
- Extra `claude` flags go after `--`.

| Exit code | Meaning |
| --- | --- |
| 0 | Answered |
| 2 | Bad arguments or empty prompt |
| 3 | `claude` CLI not found |
| 10 | Signed out (sign-in expired or token rejected) |
| 11 | Usage limit reached |
| 12 | Timed out (the whole process group is stopped) |
| 13 | Any other failure, including an empty answer |

Claude runs with an empty environment plus `HOME`, `USER`, `LOGNAME`, `TMPDIR`,
`LANG` and a fixed `PATH`, so API keys and Claude or Codex session variables
from the caller never leak in. It also runs isolated from Anthony's own setup:
no CLAUDE.md or skills (`--setting-sources ""`), no connectors, no tools and no
saved session.

`~/Library/Logs/claude-run/runs.log` gets one line per run: time, caller,
model, outcome, sign-in kind and seconds. Never text.

## Sign-in

In this order:

1. `CLAUDE_CODE_OAUTH_TOKEN` if the caller already set it (GitHub Actions).
2. The long-lived token in Keychain item `claude-unattended`, when it exists.
3. The normal `claude` sign-in on this Mac. This is the one that expired on
   December 10, 2026 and stopped every job at once.

To create the long-lived token (Anthony, once, in Terminal):

1. Run `claude setup-token` and copy the token it prints.
2. Run the line below and paste the token at the hidden prompt (twice if asked).
   Nothing is shown and the token is not saved in shell history.

```sh
security add-generic-password -U -a "$USER" -s claude-unattended -T /usr/bin/security -w
```

Check: `~/Automation/bin/claude-run --health` should report `"auth": "keychain-token"`.

## Daily health check

`com.anthony.claude-runner-health` runs `claude-run --health` at 7:45 every
morning (before Docs Scout at 8:20). It sends one tiny prompt to Haiku and adds
a `claude-runner-health` line to `~/Automation/heartbeats.jsonl`, which Watchman
reads (entry `claude-runner-health` in `watchman/config/expected.json`). A
signed-out or limit failure shows there the same morning.

Install or update it:

```sh
cp ~/Automation/claude-runner/com.anthony.claude-runner-health.plist ~/Library/LaunchAgents/
launchctl bootout gui/$(id -u)/com.anthony.claude-runner-health 2>/dev/null
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.anthony.claude-runner-health.plist
```

Tests: `python3 -m unittest tests.test_claude_run` (fake `claude` and fake
Keychain; no network).
