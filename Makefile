PYTHON ?= python3

.PHONY: check
check:
	$(PYTHON) -m pip check
	$(PYTHON) -m ruff check --isolated --select E4,E7,E9,F,I zoom_participant_reports.py launchers session-log-archive wmc-academy tests bin/claude-run
	$(PYTHON) -m unittest discover -s tests
	PYTHON="$(PYTHON)" node --test 'attendance-ingest/**/*.test.js'
	$(PYTHON) -m compileall -q zoom_participant_reports.py launchers session-log-archive wmc-academy
	$(PYTHON) -c 'import py_compile; py_compile.compile("bin/claude-run", doraise=True)'
	$(PYTHON) -c 'import plistlib; from pathlib import Path; [plistlib.loads(path.read_bytes()) for path in Path(".").glob("*/*.plist")]'
	@for script in launchers/* dashboard/*.command; do \
		test -f "$$script" || continue; \
		case "$$script" in *.py) continue ;; esac; \
		bash -n "$$script" || exit; \
	done
