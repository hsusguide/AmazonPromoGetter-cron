#!/usr/bin/env bash
# Filename: run_promo_cycle_v2.sh

# Set log file and paths
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
HTML_PATH="$CRON_DIR/cron_promo_page.html"
CSV_PATH="$CRON_DIR/cron_promo_page.csv"

# Function to log messages
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" >> "$LOG_FILE"
}

# Start log entry
log_message "Starting promo cycle execution"

# Check if the mounted volume is accessible
if [ ! -d "$CRON_DIR" ]; then
    log_message "ERROR: Volume not mounted or directory not accessible"
    exit 1
fi

# 1) Fetch the HTML
log_message "Running AppleScript to fetch HTML"
osascript "$CRON_DIR/amazon_promo_cron.scpt"
SCRIPT_STATUS=$?

if [ $SCRIPT_STATUS -ne 0 ]; then
    log_message "ERROR: AppleScript failed with status $SCRIPT_STATUS"
    exit 1
fi

# 2) Wait for write and check if file exists
log_message "Waiting for HTML file to be written"
sleep 30

if [ ! -f "$HTML_PATH" ]; then
    log_message "ERROR: HTML file not found at $HTML_PATH after waiting"
    exit 1
fi

log_message "HTML file found, proceeding to parse"

# 3) Parse using your venv's python
log_message "Running parse_promo_html_v2.py"
"/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" \
  "$CRON_DIR/parse_promo_html_v2.py"
PARSE_STATUS=$?

if [ $PARSE_STATUS -ne 0 ]; then
    log_message "ERROR: parse_promo_html_v2.py failed with status $PARSE_STATUS"
    exit 1
fi

# 4) Wait 10 seconds and check if CSV exists
log_message "Waiting for CSV file to be written"
sleep 10

if [ ! -f "$CSV_PATH" ]; then
    log_message "ERROR: CSV file not found at $CSV_PATH after waiting"
    exit 1
fi

log_message "CSV file found, proceeding to scrape"

# 5) Run the scrape_promos_to_csv_v9.py script with debug logging
log_message "Running scrape_promos_to_csv_v9.py"
"/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" \
  "$CRON_DIR/scrape_promos_to_csv_v9.py" >> "$LOG_FILE" 2>&1
SCRAPE_STATUS=$?

if [ $SCRAPE_STATUS -ne 0 ]; then
    log_message "ERROR: scrape_promos_to_csv_v9.py failed with status $SCRAPE_STATUS"
    exit 1
fi

log_message "Scrape completed successfully"

# 6) Upload the latest scraped CSV into remote MySQL
log_message "Finding latest scraped CSV"
latest=$(ls -1t "$CRON_DIR/CSV_OUTPUT"/scraped_promos_page_*.csv | head -1)

if [ -z "$latest" ]; then
    log_message "ERROR: No CSV files found in CSV_OUTPUT"
    exit 1
fi

log_message "Uploading to remote MySQL: $latest"
"/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" \
  "$CRON_DIR/upload_csv_to_mysql.py" \
  --csv-file "$latest" \
  --table amazon_promos \
  --chunk-size 500 >> "$LOG_FILE" 2>&1
UPLOAD_STATUS=$?

if [ $UPLOAD_STATUS -ne 0 ]; then
    log_message "ERROR: upload_csv_to_mysql.py failed with status $UPLOAD_STATUS"
    exit 1
fi

log_message "Remote upload completed successfully"

# 7) Upload the same CSV into local MySQL
log_message "Uploading to local MySQL: $latest"
"/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" \
  "$CRON_DIR/upload_csv_to_localsql.py" \
  --csv-file "$latest" \
  --table amazon_promos >> "$LOG_FILE" 2>&1
LOCAL_UPLOAD_STATUS=$?

if [ $LOCAL_UPLOAD_STATUS -ne 0 ]; then
    log_message "ERROR: upload_csv_to_localsql.py failed with status $LOCAL_UPLOAD_STATUS"
    exit 1
fi

log_message "Local upload completed successfully"

log_message "Promo cycle completed successfully"
