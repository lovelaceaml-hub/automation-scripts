#!/bin/bash

WEBAPP_URL="https://script.google.com/macros/s/AKfycbwEYIG0MH3MNjKWd4LDrIb5a36Kzf7GkN3Bnfe7vulkOfkLUeWvLnADABtbvm5G0p-f/exec"
STATE_FILE="$HOME/.timesheet_state"
LASTSEEN_FILE="$HOME/.timesheet_lastseen"
TODAY=$(date '+%Y-%m-%d')
DAY=$(date '+%A')
TIME=$(date '+%H:%M')

CURRENT_IP=$(ipconfig getifaddr en0 2>/dev/null)
ON_WORK_NETWORK=$(echo "$CURRENT_IP" | grep -c "192.168.1.")

LAST_STATE=$(cat "$STATE_FILE" 2>/dev/null || echo "out|")
LAST_STATUS=$(echo "$LAST_STATE" | cut -d'|' -f1)
LAST_DATE=$(echo "$LAST_STATE" | cut -d'|' -f2)

if [ "$ON_WORK_NETWORK" = "1" ]; then
  echo "$TIME|$TODAY" > "$LASTSEEN_FILE"
  if [ "$LAST_STATUS" != "in" ] || [ "$LAST_DATE" != "$TODAY" ]; then
    curl -s -L -X POST "$WEBAPP_URL" \
      -H "Content-Type: application/json" \
      -d "{\"type\":\"clockin\",\"date\":\"$TODAY\",\"day\":\"$DAY\",\"time\":\"$TIME\"}"
    echo "in|$TODAY" > "$STATE_FILE"
  fi
else
  if [ "$LAST_STATUS" = "in" ] && [ "$LAST_DATE" = "$TODAY" ]; then
    LASTSEEN=$(cat "$LASTSEEN_FILE" 2>/dev/null || echo "$TIME|$TODAY")
    LASTSEEN_TIME=$(echo "$LASTSEEN" | cut -d'|' -f1)
    LASTSEEN_DATE=$(echo "$LASTSEEN" | cut -d'|' -f2)
    CLOCKOUT=$(date -j -f "%H:%M" -v+5M "$LASTSEEN_TIME" '+%H:%M' 2>/dev/null || echo "$TIME")
    curl -s -L -X POST "$WEBAPP_URL" \
      -H "Content-Type: application/json" \
      -d "{\"type\":\"clockout\",\"date\":\"$LASTSEEN_DATE\",\"day\":\"$DAY\",\"time\":\"$CLOCKOUT\"}"
    echo "out|$TODAY" > "$STATE_FILE"
  fi
fi
