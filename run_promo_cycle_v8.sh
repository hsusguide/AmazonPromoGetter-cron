#!/usr/bin/env bash
# Filename: run_promo_cycle_v8.sh
# Purpose: Main cron script that adapts to a hardcoded AppleScript output.
# Version 8: Renames AppleScript output and passes it as an argument to the next step.

# --- Configuration ---
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"

# Define the path for the hardcoded output from the AppleScript
HARDCODED_HTML_PATH="$CRON_DIR/cron_promo_page.html"

# Define the dynamic, timestamped paths for our new workflow
TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
FETCHED_HTML_PATH="$CRON_DIR/fetched_promo_page_${TIMESTAMP}.html"
PARSED_CSV_PATH="$CRON_DIR/parsed_promo_page_${TIMESTAMP}.csv"

# --- Helper Function for Logging ---
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# --- Main Script ---
log_message "Starting promo cycle execution (v8 - Rename Method)"

# Clean up any old hardcoded file before starting to ensure a clean run
if [ -f "$HARDCODED_HTML_PATH" ]; then
    log_message "Removing old hardcoded file: $HARDCODED_HTML_PATH"
    rm "$HARDCODED_HTML_PATH"
fi

# 1) Run the existing, working AppleScript
log_message "Running AppleScript (amazon_promo_cron.scpt)..."
osascript "$CRON_DIR/amazon_promo_cron.scpt"
SCRIPT_STATUS=$?

if [ $SCRIPT_STATUS -ne 0 ]; then
    log_message "ERROR: AppleScript (amazon_promo_cron.scpt) failed with status $SCRIPT_STATUS."
    exit 1
fi

# 2) Check if the hardcoded HTML file was created
if [ ! -s "$HARDCODED_HTML_PATH" ]; then
    log_message "ERROR: Expected HTML file '$HARDCODED_HTML_PATH' was not created or is empty. Halting."
    exit 1
fi
log_message "AppleScript created hardcoded file successfully."

# 3) Rename the hardcoded file to our new timestamped name
log_message "Renaming '$HARDCODED_HTML_PATH' to '$FETCHED_HTML_PATH'"
mv "$HARDCODED_HTML_PATH" "$FETCHED_HTML_PATH"
RENAME_STATUS=$?

if [ $RENAME_STATUS -ne 0 ]; then
    log_message "ERROR: Failed to rename the HTML file. Halting."
    exit 1
fi
log_message "File renamed successfully."

# 4) Parse the renamed HTML to an initial CSV, passing input and output paths
log_message "Running Python script to parse HTML (parse_promo_html_v3.py)"
"$PYTHON_EXEC" "$CRON_DIR/parse_promo_html_v3.py" \
  --input-file "$FETCHED_HTML_PATH" \
  --output-file "$PARSED_CSV_PATH" >> "$LOG_FILE" 2>&1
PARSE_STATUS=$?

if [ $PARSE_STATUS -ne 0 ]; then
    log_message "ERROR: parse_promo_html_v3.py failed with status $PARSE_STATUS. Check $LOG_FILE for details."
    exit 1
fi
log_message "HTML parsing completed. Output at: $PARSED_CSV_PATH"


# --- (The rest of the script will be added in the next steps) ---
log_message "Step 1 and 2 refactoring complete. Pausing here."
log_message "Promo cycle execution (v8) will continue in the next phase."

exit 0
