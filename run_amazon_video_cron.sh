#!/bin/bash
echo "Cron ran at $(date)" >> /tmp/cron_ran_marker.log

# Define the full path to your Python script
# Based on your previous output, the script is in /Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/
SCRIPT_PATH="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/cron/create_amazon_hourly_video_v3.py"

# Define the full path to your virtual environment's Python interpreter
# Based on your previous 'which python3' output, your venv is 'venv_new'
PYTHON_EXEC="/Volumes/Crucial4T/Hsusguide.com/AmazonPromoGetter/venv_new/bin/python3"

# Define the directory where your script and .env file are located
SCRIPT_DIR=$(dirname "$SCRIPT_PATH")

# Add Homebrew's bin directory to PATH for cron environment
# This helps ensure FFmpeg and other tools are found.
export PATH="/opt/homebrew/bin:$PATH"

# --- Check for FFmpeg ---
if ! command -v ffmpeg &> /dev/null
then
    echo "ffmpeg could not be found, please install it." >> "${SCRIPT_DIR}/cron_error.log"
    exit 1
fi

# Define a log file for the cron job's output
# This will capture all print statements and errors from your Python script
LOG_FILE="${SCRIPT_DIR}/cron_output.log"

# Define a separate file for immediate script execution errors (e.g., if python itself isn't found)
ERROR_FILE="${SCRIPT_DIR}/cron_error.log"

# --- IMPORTANT: Navigate to the script's directory ---
# This ensures that:
# 1. The .env file is found by load_dotenv()
# 2. Any relative paths used within your Python script work correctly
cd "$SCRIPT_DIR" || { echo "Failed to change directory to $SCRIPT_DIR" >&2; exit 1; }

# --- Execute the Python script ---
# Use the full path to the Python interpreter inside your virtual environment.
# Redirect both standard output (stdout) and standard error (stderr)
# to the log file. Errors from the shell script itself will go to ERROR_FILE.
"$PYTHON_EXEC" "$SCRIPT_PATH" >> "$LOG_FILE" 2>> "$ERROR_FILE"

# Capture the exit code of the Python script
PYTHON_EXIT_CODE=$?

# Optional: Add a timestamp to the log file for easier tracking
echo "Cron job finished at $(date) with exit code $PYTHON_EXIT_CODE" >> "$LOG_FILE"

# If the Python script itself exited with an error, log it to the error file
if [ $PYTHON_EXIT_CODE -ne 0 ]; then
  echo "Python script exited with error code $PYTHON_EXIT_CODE at $(date)" >> "$ERROR_FILE"
  echo "Please check $LOG_FILE and $ERROR_FILE for more details." >&2
  exit $PYTHON_EXIT_CODE # Propagate the error code to cron
fi
