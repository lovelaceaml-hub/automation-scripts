#!/bin/bash
# Double-click this file in Finder to run the Zoom participant report manually.

# Zoom credentials are read from the environment (ZOOM_ACCOUNT_ID,
# ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET). If they are not set, the Python script
# falls back to the macOS Keychain service "zoom-reports". Never put the values
# in this file.

# Prompt for date
read -rp "Enter date (MM/DD/YYYY) or press Enter for yesterday: " raw_date

if [[ -z "$raw_date" ]]; then
    # Default to yesterday in Pacific time
    target_date=$(date -v-1d "+%Y-%m-%d")
    echo "Using yesterday: $target_date"
else
    # Parse MM/DD/YYYY → YYYY-MM-DD
    if [[ "$raw_date" =~ ^([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})$ ]]; then
        month="${BASH_REMATCH[1]}"
        day="${BASH_REMATCH[2]}"
        year="${BASH_REMATCH[3]}"
        target_date=$(printf "%04d-%02d-%02d" "$((10#$year))" "$((10#$month))" "$((10#$day))")
        echo "Using date: $target_date"
    else
        echo "ERROR: Invalid date format. Please use MM/DD/YYYY."
        read -rp "Press Enter to close."
        exit 1
    fi
fi

echo ""
echo "Running Zoom participant report..."
/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Users/anthony/Automation/zoom_participant_reports.py --date "$target_date"

echo ""
read -rp "Done. Press Enter to close."
