#!/bin/bash
# Double-clickable: refresh data then open the dashboard.
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
echo "Refreshing dashboard data..."
"$DIR/refresh.sh"
echo "Opening dashboard..."
open "$DIR/dashboard.html"
