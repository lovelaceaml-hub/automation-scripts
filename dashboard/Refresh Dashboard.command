#!/bin/bash
# Double-clickable: show the true current state of every scheduled job on this Mac.
#
# The old HTML dashboard that used to live here was retired on July 27, 2026.
# It showed a snapshot frozen at July 6 and only ever checked a hard-coded list
# of five jobs — one of which no longer existed — while this Mac runs 23. A
# dashboard that looks authoritative and is three weeks wrong is worse than
# none, so it now defers to the Watchman, which reads the real state live.
# The old files are in _retired/ if they are ever needed.

echo "Checking every scheduled job, service and repo on this Mac..."
echo
/usr/bin/python3 "$HOME/Projects/watchman/watchman.py" --dry-run --report
echo
echo "----------------------------------------------------------------"
echo "This is the same check that runs by itself at 3:00 and 8:00 every morning."
echo "On a normal morning it stays silent; it only messages your phone"
echo "when something needs you."
echo
echo "Press Return to close this window."
read -r _
