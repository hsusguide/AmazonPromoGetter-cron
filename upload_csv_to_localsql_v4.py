#!/usr/bin/env python3
"""
upload_csv_to_localsql_v4.py

A CLI tool to bulk-upload CSV data into a LOCAL MySQL table,
mirroring the data handling strategies of upload_csv_to_mysql_v2.py.
- Uses LOCAL_ prefixed variables from .env for DB configuration.
- Parses 'start_date'/'end_date' from human-readable text into SQL DATETIME format.
- Cleans 'price_original' from text like "$4.00" into a decimal string.
- Preprocesses 'rating_stars' and 'reviews_count', setting 'N/A' to NULL.
- Skips rows if 'asin_signature', 'title', or 'price_original' are N/A or empty.
- Logs skipped rows to a 'skipped_rows_local_YYYYMMDD_HHMMSS.csv' file.

Top-tier practices:
- Config via .env/.env.local
- Parameterized SQL
- Chunked inserts with fallback
- Logging and dry-run support
"""
import os
import csv
import sys
import logging
import argparse
import re
from pathlib import Path
from dotenv import load_dotenv
from decimal import Decimal, InvalidOperation
from datetime import datetime # No timezone needed here as per upload_csv_to_mysql_v2.py
import mysql.connector
from mysql.connector import pooling, Error

# Configure logging
def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

# Parse CLI arguments
def parse_args():
    parser = argparse.ArgumentParser(
        description='Bulk upload CSV data to a LOCAL MySQL table.'
    )
    parser.add_argument('--csv-file', '-c', type=Path, required=True,
                        help='Path to the source CSV file')
    parser.add_argument('--table', '-t', required=True,
                        help='MySQL table name to insert into')
    parser.add_argument('--chunk-size', '-n', type=int, default=1000,
                        help='Rows per batch insert')
    parser.add_argument('--dry-run', action='store_true',
                        help="Parse and report only, don't write to DB")
    return parser.parse_args()

# Load DB credentials from .env.local, then fallback to .env
def load_db_config():
    """Loads database configuration for LOCAL DB from .env.local or .env file."""
    current_script_dir = Path(__file__).parent.resolve()
    env_local_path = current_script_dir / ".env.local"
    env_path = current_script_dir / ".env"

    dotenv_path_to_load = None
    if env_local_path.exists():
        dotenv_path_to_load = env_local_path
        logging.info(f"Found .env.local at {env_local_path}. Loading environment variables for Local DB.")
    elif env_path.exists():
        dotenv_path_to_load = env_path
        logging.info(f"Found .env at {env_path}. Loading environment variables for Local DB.")
    else:
        logging.warning(".env.local or .env not found in script directory. Relying on system environment variables for Local DB.")

    if dotenv_path_to_load:
        load_dotenv(dotenv_path=dotenv_path_to_load)
    
    # Use LOCAL_ prefixed variables
    db_password = os.getenv('LOCAL_PASS') # Using LOCAL_PASS as per user's .env
    config = {
        'host': os.getenv('LOCAL_HOST'),
        'port': int(os.getenv('LOCAL_PORT', 3306)),
        'user': os.getenv('LOCAL_USER'),
        'password': db_password,
        'database': os.getenv('LOCAL_DB') # Using LOCAL_DB as per user's .env
    }
    # Check for essential missing config keys
    essential_missing = [k for k in ['host', 'user', 'database'] if not config[k]]
    if essential_missing:
        logging.error(f"Missing essential Local DB config keys: {essential_missing} (checked for LOCAL_HOST, LOCAL_USER, LOCAL_DB in .env files)")
        sys.exit(1)
    
    if config['user'] == 'root' and not config['password']:
        logging.warning("Connecting to Local DB as 'root' (LOCAL_USER) with no password (from LOCAL_PASS). This is insecure for production.")
    elif not config['password'] and config['user'] != 'root':
         logging.warning(f"LOCAL_PASS for user '{config['user']}' is not set. This might be an issue unless the Local DB user has no password.")

    logging.info(f"Local DB Config loaded: Host={config['host']}, User={config['user']}, DB={config['database']}, Port={config['port']}")
    return config

# Create a connection pool
def create_pool(db_config, pool_name='localpool', pool_size=3): # Changed pool_name
    try:
        return mysql.connector.pooling.MySQLConnectionPool(
            pool_name=pool_name,
            pool_size=pool_size,
            **db_config
        )
    except Error as e:
        logging.error(f"Error creating connection pool for Local DB: {e}")
        sys.exit(1)

# Bulk-insert CSV into MySQL with preprocessing and skipping rows
def bulk_insert_csv(pool, csv_path: Path, table: str, chunk_size: int, dry_run: bool, script_dir: Path):
    inserted_count = 0
    db_skipped_count = 0 
    critically_skipped_count = 0 
    total_rows_read = 0

    critical_fields = ['asin_signature', 'title', 'price_original']

    logs_dir = script_dir / 'LOGS'
    logs_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    skipped_log_filename = logs_dir / f'skipped_rows_local_{timestamp}.csv' # Differentiated log name
    
    skipped_log_file = None
    skipped_log_writer = None

    try:
        with csv_path.open(newline='', encoding='utf-8-sig') as csvfile: # utf-8-sig to handle potential BOM
            reader = csv.DictReader(csvfile)
            original_columns = reader.fieldnames
            if not original_columns:
                logging.error(f"CSV file '{csv_path}' has no header row or is empty.")
                return

            # Ensure critical fields are in the CSV header
            for crit_field in critical_fields:
                if crit_field not in original_columns:
                    logging.error(f"Critical column '{crit_field}' not found in CSV header. CSV columns: {original_columns}")
                    return

            skipped_log_fieldnames = original_columns + ['skip_reason']
            skipped_log_file = skipped_log_filename.open('w', newline='', encoding='utf-8')
            skipped_log_writer = csv.DictWriter(skipped_log_file, fieldnames=skipped_log_fieldnames)
            skipped_log_writer.writeheader()

            # Construct SQL based on CSV headers (original_columns)
            # This assumes CSV headers match DB column names.
            # Enclose column names in backticks for safety.
            column_list = ','.join([f"`{col}`" for col in original_columns])
            placeholders = ','.join(['%s'] * len(original_columns))
            sql = f"INSERT INTO `{table}` ({column_list}) VALUES ({placeholders})"

            batch = []
            for i, row_from_csv in enumerate(reader):
                total_rows_read += 1
                current_row_data = dict(row_from_csv) # Work with a mutable copy

                # --- Start of Preprocessing and Validation (mirrors upload_csv_to_mysql_v2.py) ---
                skip_this_row = False
                missing_critical_info_list = []

                # Check critical fields for presence and not being 'N/A'
                asin_sig_val = current_row_data.get('asin_signature', '').strip()
                if not asin_sig_val or asin_sig_val.upper() == 'N/A':
                    skip_this_row = True
                    missing_critical_info_list.append("asin_signature")

                title_val = current_row_data.get('title', '').strip()
                if not title_val or title_val.upper() == 'N/A':
                    skip_this_row = True
                    missing_critical_info_list.append("title")
                
                price_orig_raw_val = current_row_data.get('price_original', '').strip()
                if not price_orig_raw_val or price_orig_raw_val.upper() == 'N/A':
                    skip_this_row = True
                    missing_critical_info_list.append("price_original")
                # --- End of initial critical field check ---

                if skip_this_row:
                    critically_skipped_count += 1
                    skip_reason_str = f"Missing/N/A: {', '.join(missing_critical_info_list)}"
                    logging.info(f"Row {i+1}: Skipped (Local DB). Reason: {skip_reason_str}.")
                    
                    row_to_log = dict(row_from_csv) # Log the original row from CSV
                    row_to_log['skip_reason'] = skip_reason_str
                    skipped_log_writer.writerow(row_to_log)
                    continue 

                # If row is not skipped based on initial critical checks, proceed with detailed preprocessing
                try:
                    # Date preprocessing for 'start_date' and 'end_date'
                    for dt_field in ('start_date', 'end_date'): # Assuming CSV headers are 'start_date', 'end_date'
                        if dt_field in current_row_data: # Check if field exists in current row
                            raw_date = current_row_data.get(dt_field, '').strip()
                            if raw_date and raw_date.upper() != 'N/A':
                                # Specific date parsing from upload_csv_to_mysql_v2.py
                                tmp_date = re.sub(r"\s+[A-Z]{3}$", '', raw_date) # Remove timezone like EST
                                tmp_date = tmp_date.replace(' at ', ' ')        # Replace " at "
                                try:
                                    dt_obj = datetime.strptime(tmp_date, '%B %d, %Y %I:%M %p') # "Month Day, Year Hour:Minute AM/PM"
                                    current_row_data[dt_field] = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                                except ValueError as ve:
                                    logging.debug(f"Row {i+1}: Date parsing error for '{dt_field}': '{raw_date}' -> {ve}. Setting to NULL.")
                                    current_row_data[dt_field] = None
                            else:
                                current_row_data[dt_field] = None # If 'N/A' or empty
                    
                    # Price preprocessing (already checked for not empty/NA above)
                    price_clean = price_orig_raw_val.replace('$', '').replace(',', '')
                    try:
                        # Convert to Decimal for validation, then to string for SQL
                        current_row_data['price_original'] = str(Decimal(price_clean)) 
                    except InvalidOperation:
                        logging.debug(f"Row {i+1}: Price conversion error for '{price_orig_raw_val}' (cleaned: '{price_clean}'). Setting to NULL.")
                        current_row_data['price_original'] = None # This should ideally not happen if initial check passed and cleaning is sufficient
                                                                   # but as a safeguard. If it's None, the critical check below might catch it again if logic changes.
                    
                    # Rating stars preprocessing
                    if 'rating_stars' in current_row_data:
                        rating_raw = current_row_data.get('rating_stars', '').strip()
                        if rating_raw and rating_raw.upper() != 'N/A':
                            try:
                                current_row_data['rating_stars'] = str(Decimal(rating_raw)) 
                            except InvalidOperation:
                                logging.debug(f"Row {i+1}: Rating conversion error for '{rating_raw}'. Setting to NULL.")
                                current_row_data['rating_stars'] = None
                        else:
                            current_row_data['rating_stars'] = None

                    # Reviews count preprocessing
                    if 'reviews_count' in current_row_data:
                        reviews_raw = current_row_data.get('reviews_count', '').strip().replace(',', '')
                        if reviews_raw and reviews_raw.isdigit():
                            current_row_data['reviews_count'] = int(reviews_raw)
                        else:
                            if reviews_raw.upper() != 'N/A' and reviews_raw != '': # Only log if it was something other than N/A/empty
                                 logging.debug(f"Row {i+1}: Reviews count '{reviews_raw}' is not a valid integer. Setting to NULL.")
                            current_row_data['reviews_count'] = None
                    
                    # Final check on critical fields after all preprocessing
                    # This is a bit redundant if the first check is comprehensive, but acts as a safeguard
                    # if preprocessing turns a valid-looking field into None (e.g. price conversion error).
                    if current_row_data.get('price_original') is None: # price_original is the most likely to become None after cleaning
                        critically_skipped_count += 1
                        skip_reason_str = f"Invalid/Unconvertible critical field after preprocessing: price_original was '{price_orig_raw_val}'"
                        logging.info(f"Row {i+1}: Skipped (Local DB). Reason: {skip_reason_str}.")
                        row_to_log = dict(row_from_csv)
                        row_to_log['skip_reason'] = skip_reason_str
                        skipped_log_writer.writerow(row_to_log)
                        continue

                    # Prepare values in the order of original_columns from CSV for SQL
                    final_values_for_sql = [current_row_data.get(col_header) for col_header in original_columns]
                    batch.append(tuple(final_values_for_sql)) # Convert list to tuple for executemany

                except Exception as e_prep: 
                    # Catch-all for any other unexpected error during a row's preprocessing
                    logging.error(f"Row {i+1}: Unexpected error during preprocessing: {e_prep}. Row data: {current_row_data}. Skipping this row for DB.")
                    critically_skipped_count +=1 
                    row_to_log_error = dict(row_from_csv) # Log original row
                    row_to_log_error['skip_reason'] = f"Unexpected Preprocessing Error: {e_prep}"
                    skipped_log_writer.writerow(row_to_log_error)
                    continue
                # --- End of Preprocessing ---

                if len(batch) >= chunk_size:
                    if not dry_run:
                        ins, skp = execute_batch(pool, sql, batch, original_columns, skipped_log_writer)
                        inserted_count += ins
                        db_skipped_count += skp
                        logging.info(f"Batch processed (Local DB). Inserted: {ins}, DB Skipped/Logged: {skp}")
                    else:
                        logging.info(f"Dry run: Would attempt to insert {len(batch)} rows (Local DB).")
                        # In dry run, assume all would be "skipped" from DB perspective for summary
                        # Or, more accurately, these are rows that *would have been attempted*.
                        # Let's adjust summary for dry_run later.
                    batch.clear()

            # Process any remaining rows in the last batch
            if batch:
                if not dry_run:
                    ins, skp = execute_batch(pool, sql, batch, original_columns, skipped_log_writer)
                    inserted_count += ins
                    db_skipped_count += skp
                    logging.info(f"Final batch processed (Local DB). Inserted: {ins}, DB Skipped/Logged: {skp}")
                else:
                    logging.info(f"Dry run: Would attempt to insert {len(batch)} rows (final batch, Local DB).")
        
    finally:
        if skipped_log_file: # Check if file was opened
            skipped_log_file.close()
            logging.info(f"Skipped rows log (Local DB) saved to: {skipped_log_filename}")
            # Check if only header was written and delete if so
            # This check is simplified; a more robust one would read the file.
            if skipped_log_filename.exists():
                is_empty_log = False
                try:
                    with skipped_log_filename.open('r', encoding='utf-8') as f_check:
                        f_check.readline() # Read header
                        if not f_check.readline(): # No more lines after header
                            is_empty_log = True
                    if is_empty_log and critically_skipped_count == 0 and db_skipped_count == 0 : # Only delete if truly no rows were logged as skipped
                        logging.info(f"No rows were skipped for Local DB. Deleting empty log file: {skipped_log_filename}")
                        skipped_log_filename.unlink() # Delete the file
                except Exception as e_del:
                    logging.warning(f"Could not check or delete empty skipped log file (Local DB): {e_del}")


    logging.info("--- Local DB Upload Summary ---")
    logging.info(f"Total rows read from CSV: {total_rows_read}")
    logging.info(f"Rows skipped due to missing/invalid critical data (logged to file): {critically_skipped_count}")
    if not dry_run:
        logging.info(f"Rows successfully inserted into Local DB: {inserted_count}")
        logging.info(f"Rows skipped by Local DB (duplicates/errors during insert, also logged): {db_skipped_count}")
    else:
        # For dry run, count rows that passed critical checks as "would be attempted"
        would_attempt_count = total_rows_read - critically_skipped_count
        logging.info(f"Rows that would have been attempted for Local DB insertion (dry run): {would_attempt_count}")

# Execute batch with fallback for individual row errors
def execute_batch(pool, sql: str, data_batch: list, original_columns: list, skipped_log_writer: csv.DictWriter):
    conn = None
    cursor = None
    inserted_this_batch = 0
    skipped_this_batch = 0
    try:
        conn = pool.get_connection()
        cursor = conn.cursor()
        conn.start_transaction() # Explicitly start transaction
        cursor.executemany(sql, data_batch)
        inserted_this_batch = cursor.rowcount if cursor.rowcount is not None and cursor.rowcount > -1 else len(data_batch)
        conn.commit()
    except Error as batch_err:
        logging.warning(f"Batch insert error (Local DB): {batch_err}. Attempting row-by-row fallback.")
        if conn: conn.rollback() # Rollback the failed batch transaction
        
        # For fallback, ensure cursor and connection are valid
        if cursor: cursor.close() # Close previous cursor
        if conn and conn.is_connected():
             cursor = conn.cursor() # Get new cursor from existing good connection
        else: # If connection was lost or bad
            if conn: conn.close()
            logging.error("Connection lost before fallback (Local DB). Attempting to get new connection.")
            try:
                conn = pool.get_connection()
                cursor = conn.cursor()
            except Error as conn_err_fallback:
                logging.error(f"Could not re-establish connection for fallback (Local DB): {conn_err_fallback}. Skipping this batch.")
                # Log all rows in this failed batch
                for i, row_values_tuple in enumerate(data_batch):
                    row_dict_log = dict(zip(original_columns, row_values_tuple))
                    row_dict_log['skip_reason'] = f"Local DB Batch Error (No Connection for Fallback): {batch_err}"
                    skipped_log_writer.writerow(row_dict_log)
                return 0, len(data_batch) # 0 inserted, all skipped

        # Proceed with row-by-row if connection and cursor are good for fallback
        temp_inserted_fallback = 0
        temp_skipped_fallback = 0
        for i, individual_row_values_tuple in enumerate(data_batch):
            try:
                cursor.execute(sql, individual_row_values_tuple) # SQL uses tuple of values
                conn.commit() 
                temp_inserted_fallback += 1
            except Error as row_err:
                logging.debug(f"Row insert error (Local DB fallback): {row_err}. Skipping and logging row.")
                if conn: conn.rollback() # Rollback this single row transaction
                temp_skipped_fallback += 1
                
                # Reconstruct original dict for logging
                row_dict_skipped_fallback = dict(zip(original_columns, individual_row_values_tuple))
                row_dict_skipped_fallback['skip_reason'] = f"Local DB Row Error (Fallback): {row_err}"
                skipped_log_writer.writerow(row_dict_skipped_fallback)
        
        inserted_this_batch = temp_inserted_fallback
        skipped_this_batch = temp_skipped_fallback
    finally:
        if cursor: cursor.close()
        if conn: conn.close()
    return inserted_this_batch, skipped_this_batch

if __name__ == '__main__':
    setup_logging()
    args = parse_args()
    
    current_script_dir = Path(__file__).parent.resolve()

    if not args.csv_file.is_file():
        logging.error(f"CSV file not found: {args.csv_file}")
        sys.exit(1)
        
    db_connection_config = load_db_config()
    db_pool = create_pool(db_connection_config) 
        
    bulk_insert_csv(db_pool, args.csv_file, args.table, args.chunk_size, args.dry_run, current_script_dir)
    logging.info("Script for Local DB upload finished.")

