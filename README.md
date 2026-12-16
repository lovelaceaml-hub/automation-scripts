# Automation scripts

| Job | Code and setup |
| --- | --- |
| Zoom report export | [Apps Script pull](attendance-ingest/zoom-pull/README.md) and Mac fallback `zoom_participant_reports.py` |
| Attendance sheet | [Ingest and repair](attendance-ingest/README.md) |
| Session log archive | [Mac launch agent](session-log-archive/README.md) |
| Sabbath School download | [WMC Academy setup](wmc-academy/README.md) |
| Claude for unattended jobs | [Claude runner](claude-runner/README.md) (`bin/claude-run`) and its daily health check |

`launchers/` contains Mac entry points for several jobs in other checkouts.
`dashboard/Refresh Dashboard.command` runs the separate Watchman project.

## Local checks

Use Python 3.10+, Node.js 24, and Make. From this directory, run:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
make check PYTHON=.venv/bin/python
```

CI runs the same checks. The tests use temporary directories and fake services.
Both Python and Apps Script are required for the Zoom filename and CSV parity
tests. Changes to launchd, Keychain, disk images, Drive, or deployed Apps Script
still need a smoke test in their own environment.

## Dependency upkeep

Python dependencies used by the Zoom fallback are declared in `requirements.in`
and pinned for reproducible installs in `requirements.txt`. To refresh those
pins locally, run `uv pip compile --upgrade --python-version 3.10 -o requirements.txt requirements.in`
and rerun the checks. Dependabot also groups Python and GitHub Actions updates
monthly. Keep a single scheduled Zoom writer per folder during normal operation.
