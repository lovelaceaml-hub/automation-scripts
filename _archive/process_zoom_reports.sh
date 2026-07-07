#!/bin/bash

# process_zoom_reports.sh
# Prototype to automate organization of Zoom CSV reports in Google Drive.
# This script scans the source directory for CSV files, identifies Zoom reports 
# by checking for specific headers, and moves them to a date-organized directory.

# Configuration
SOURCE_DIR="/Users/anthony/Google Drive/My Drive"
TARGET_BASE_DIR="/Users/anthony/Google Drive/My Drive/Processed_Reports"
LOG_FILE="/Users/anthony/zoom_processing.log"

# Create log file if it doesn't exist
touch "$LOG_FILE"

echo "$(date): Starting Zoom report processing..." | tee -a "$LOG_FILE"

# Ensure target base directory exists
mkdir -p "$TARGET_BASE_DIR"

# Loop through CSV files in the source directory
# We look for files that likely contain Zoom data
find "$SOURCE_DIR" -maxdepth 1 -name "*.csv" -type f | while read -r file; do
    filename=$(basename "$file")
    
    # Check if the file is a Zoom report by looking for specific headers
    # Zoom reports often start with "Meeting Details" or contain "Topic,Meeting ID"
    if grep -q "Meeting ID" "$file"; then
        echo "Processing Zoom report: $filename" | tee -a "$LOG_FILE"
        
        # Determine date for organization (using file modification date for prototype)
        # Using BSD date format for macOS compatibility
        year_month=$(date -r "$file" "+%Y-%m")
        target_dir="$TARGET_BASE_DIR/$year_month"
        
        # Create organized target directory if it doesn't exist
        mkdir -p "$target_dir"
        
        # Move the file to the organized directory
        # Using mv to move the file from source to target
        mv "$file" "$target_dir/"
        echo "Moved $filename to $target_dir/" | tee -a "$LOG_FILE"
    else
        # If the CSV doesn't match the Zoom header, log it as skipped
        echo "Skipping non-Zoom CSV: $filename" | tee -a "$LOG_FILE"
    fi
done

echo "$(date): Processing complete." | tee -a "$LOG_FILE"