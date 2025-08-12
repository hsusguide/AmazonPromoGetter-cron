#!/usr/bin/env bash
# Filename: run_promo_cycle_v4.sh (updated from v3)

# Set log file and paths
LOG_FILE="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/promo_cycle_log.txt"
CRON_DIR="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron"
HTML_PATH="$CRON_DIR/cron_promo_page.html"
CSV_PATH="$CRON_DIR/cron_promo_page.csv" # Initial CSV from parsing HTML
CSV_OUTPUT_DIR="$CRON_DIR/CSV_OUTPUT"    # Directory for scraped CSVs

# Define the Python interpreter path from your venv
PYTHON_EXEC="/Volumes/Crucial4T/DanceWithCeech.com/Web Apps/dance-analyzer/env/bin/python3" # Make sure this is correct

# Function to log messages
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

# Start log entry
log_message "Starting promo cycle execution (v4)"

# Check if the mounted volume is accessible
if [ ! -d "$CRON_DIR" ]; then
    log_message "ERROR: Volume not mounted or directory '$CRON_DIR' not accessible"
    exit 1
fi

# 1) Fetch the HTML using AppleScript
log_message "Running AppleScript to fetch HTML (amazon_promo_cron.scpt)"
osascript "$CRON_DIR/amazon_promo_cron.scpt"
SCRIPT_STATUS=$?

if [ $SCRIPT_STATUS -ne 0 ]; then
    log_message "ERROR: AppleScript (amazon_promo_cron.scpt) failed with status $SCRIPT_STATUS"
    exit 1
fi
log_message "AppleScript completed."

# 2) Wait for the HTML file to be written and check if it exists
log_message "Waiting for HTML file '$HTML_PATH' to be written (30s)"
sleep 30 # Adjust if needed

if [ ! -f "$HTML_PATH" ]; then
    log_message "ERROR: HTML file not found at '$HTML_PATH' after waiting"
    exit 1
fi
log_message "HTML file found. Proceeding to parse."

# 3) Parse the fetched HTML to an initial CSV using your venv's python
log_message "Running Python script to parse HTML (parse_promo_html_v2.py)"
"$PYTHON_EXEC" "$CRON_DIR/parse_promo_html_v2.py"
PARSE_STATUS=$?

if [ $PARSE_STATUS -ne 0 ]; then
    log_message "ERROR: parse_promo_html_v2.py failed with status $PARSE_STATUS"
    exit 1
fi
log_message "HTML parsing completed."

# 4) Wait for the initial CSV file and check if it exists
log_message "Waiting for initial CSV file '$CSV_PATH' to be written (10s)"
sleep 10 # Adjust if needed

if [ ! -f "$CSV_PATH" ]; then
    log_message "ERROR: Initial CSV file not found at '$CSV_PATH' after waiting"
    exit 1
fi
log_message "Initial CSV file found. Proceeding to scrape individual promo URLs."

# 5) Run the scrape_promos_to_csv_v10.py script
# This script reads cron_promo_page.csv and outputs to CSV_OUTPUT/
log_message "Running Python script to scrape promo details (scrape_promos_to_csv_v10.py)"
"$PYTHON_EXEC" "$CRON_DIR/scrape_promos_to_csv_v10.py" >> "$LOG_FILE" 2>&1
SCRAPE_STATUS=$?

if [ $SCRAPE_STATUS -ne 0 ]; then
    log_message "ERROR: scrape_promos_to_csv_v10.py failed with status $SCRAPE_STATUS"
    # Additional logging from the script itself should be in LOG_FILE due to redirection
    exit 1
fi
log_message "Promo detail scraping completed successfully."

# 6) Upload the latest scraped CSV (from CSV_OUTPUT) into remote MySQL
log_message "Finding latest scraped CSV in '$CSV_OUTPUT_DIR/'"
latest_scraped_csv=$(ls -1t "$CSV_OUTPUT_DIR"/scraped_promos_page_*.csv 2>/dev/null | head -1)

if [ -z "$latest_scraped_csv" ]; then
    log_message "ERROR: No scraped CSV files found in '$CSV_OUTPUT_DIR/' matching 'scraped_promos_page_*.csv'"
    exit 1
fi
log_message "Latest scraped CSV found: $latest_scraped_csv"

log_message "Uploading to remote MySQL using upload_csv_to_mysql_v3.py: $latest_scraped_csv"
"$PYTHON_EXEC" "$CRON_DIR/upload_csv_to_mysql_v3.py" \
  --csv-file "$latest_scraped_csv" \
  --table amazon_promos \
  --unique-key asin_signature \
  --chunk-size 500 >> "$LOG_FILE" 2>&1 # Assuming v3 will also have --unique-key
UPLOAD_STATUS=$?

if [ $UPLOAD_STATUS -ne 0 ]; then
    log_message "ERROR: upload_csv_to_mysql_v3.py failed with status $UPLOAD_STATUS"
    exit 1
fi
log_message "Remote upload completed successfully."

# 7) Upload the same latest scraped CSV into local MySQL using upload_csv_to_localsql_v5.py
log_message "Uploading to local MySQL using upload_csv_to_localsql_v5.py: $latest_scraped_csv"
"$PYTHON_EXEC" "$CRON_DIR/upload_csv_to_localsql_v5.py" \
  --csv-file "$latest_scraped_csv" \
  --table amazon_promos \
  --unique-key asin_signature \
  --chunk-size 1000 >> "$LOG_FILE" 2>&1
LOCAL_UPLOAD_STATUS=$?

if [ $LOCAL_UPLOAD_STATUS -ne 0 ]; then
    log_message "ERROR: upload_csv_to_localsql_v5.py failed with status $LOCAL_UPLOAD_STATUS"
    exit 1
fi
log_message "Local upload completed successfully."

log_message "Promo cycle execution (v4) completed successfully."
exit 0
