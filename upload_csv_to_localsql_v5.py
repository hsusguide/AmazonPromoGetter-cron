#!/usr/bin/env python3
"""
upload_csv_to_localsql_v5.py

A CLI tool to bulk-upload CSV data into a LOCAL MySQL table.
- Handles new 'price_discounted' column.
- Uses 'ON DUPLICATE KEY UPDATE' (upsert) strategy based on a unique key (e.g., asin_signature).
- Uses LOCAL_ prefixed variables from .env for DB configuration.
- Parses 'start_date'/'end_date' from human-readable text into SQL DATETIME format.
  (Corrected to handle abbreviated month names like 'Jun' for '%b').
- Cleans 'price_original' from text like "$4.00" into a decimal string.
- Preprocesses 'rating_stars', 'reviews_count', and 'price_discounted', setting 'N/A' to NULL.
- Skips rows if 'asin_signature', 'title', or 'price_original' are N/A or empty before attempting upsert.
- Logs skipped rows to a 'skipped_rows_local_YYYYMMDD_HHMMSS.csv' file.

Top-tier practices:
- Config via .env/.env.local
- Parameterized SQL
- Chunked upserts with fallback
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
from datetime import datetime
import mysql.connector
from mysql.connector import pooling, Error

# Configure logging
def setup_logging():
    logging.basicConfig(
        level=logging.INFO, # Set to logging.DEBUG to see date parsing attempts
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

# Parse CLI arguments
def parse_args():
    parser = argparse.ArgumentParser(
        description='Bulk upload/update CSV data to a LOCAL MySQL table using upsert.'
    )
    parser.add_argument('--csv-file', '-c', type=Path, required=True,
                        help='Path to the source CSV file')
    parser.add_argument('--table', '-t', required=True,
                        help='MySQL table name to insert/update into (e.g., amazon_promos)')
    parser.add_argument('--unique-key', '-uk', type=str, default='asin_signature',
                        help='The column name in the table that has a unique constraint, used for ON DUPLICATE KEY UPDATE. Defaults to "asin_signature".')
    parser.add_argument('--chunk-size', '-n', type=int, default=1000,
                        help='Rows per batch operation')
    parser.add_argument('--dry-run', action='store_true',
                        help="Parse and report only, don't write to DB")
    return parser.parse_args()

# Load DB credentials
def load_db_config():
    current_script_dir = Path(__file__).parent.resolve()
    env_local_path = current_script_dir / ".env.local"
    env_path = current_script_dir / ".env"
    dotenv_path_to_load = None
    if env_local_path.exists(): dotenv_path_to_load = env_local_path
    elif env_path.exists(): dotenv_path_to_load = env_path
    if dotenv_path_to_load: load_dotenv(dotenv_path=dotenv_path_to_load)
    
    db_password = os.getenv('LOCAL_PASS')
    config = {
        'host': os.getenv('LOCAL_HOST'), 'port': int(os.getenv('LOCAL_PORT', 3306)),
        'user': os.getenv('LOCAL_USER'), 'password': db_password,
        'database': os.getenv('LOCAL_DB')
    }
    if not all(config[k] for k in ['host', 'user', 'database']):
        logging.error(f"Missing essential Local DB config keys (LOCAL_HOST, LOCAL_USER, LOCAL_DB).")
        sys.exit(1)
    logging.info(f"Local DB Config: Host={config['host']}, User={config['user']}, DB={config['database']}")
    return config

# Create a connection pool
def create_pool(db_config, pool_name='localpool_v5_upsert_datefix', pool_size=3): # Updated pool name slightly
    try:
        return mysql.connector.pooling.MySQLConnectionPool(pool_name=pool_name, pool_size=pool_size, **db_config)
    except Error as e:
        logging.error(f"Error creating connection pool for Local DB: {e}")
        sys.exit(1)

# Bulk-upsert CSV into MySQL
def bulk_upsert_csv(pool, csv_path: Path, table: str, unique_key_column: str, chunk_size: int, dry_run: bool, script_dir: Path):
    operated_count = 0 
    skipped_due_to_db_error_count = 0
    critically_skipped_count = 0 
    total_rows_read = 0
    updated_count = 0 

    critical_fields = ['asin_signature', 'title', 'price_original']

    logs_dir = script_dir / 'LOGS'; logs_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    skipped_log_filename = logs_dir / f'skipped_rows_local_v5_datefix_{timestamp}.csv' # Updated log filename
    
    skipped_log_file = None
    skipped_log_writer = None
    skipped_log_fieldnames = None 

    try:
        with csv_path.open(newline='', encoding='utf-8-sig') as csvfile:
            reader = csv.DictReader(csvfile)
            csv_columns = reader.fieldnames
            if not csv_columns:
                logging.error(f"CSV file '{csv_path}' has no header or is empty.")
                return 

            for crit_field in critical_fields:
                if crit_field not in csv_columns:
                    logging.error(f"Critical column '{crit_field}' not found in CSV. Columns: {csv_columns}")
                    return 
            
            if 'price_discounted' not in csv_columns:
                logging.warning("'price_discounted' column not found in CSV. Will attempt to insert NULL if DB column exists.")

            db_columns_for_insert = list(csv_columns)
            if 'price_discounted' not in db_columns_for_insert:
                db_columns_for_insert.append('price_discounted')

            skipped_log_fieldnames = db_columns_for_insert + ['skip_reason', 'operation_type']
            skipped_log_file = skipped_log_filename.open('w', newline='', encoding='utf-8')
            skipped_log_writer = csv.DictWriter(skipped_log_file, fieldnames=skipped_log_fieldnames)
            skipped_log_writer.writeheader()

            column_list_sql = ','.join([f"`{col}`" for col in db_columns_for_insert])
            placeholders_sql = ','.join(['%s'] * len(db_columns_for_insert))
            
            update_clause_parts = [f"`{col}`=VALUES(`{col}`)" for col in db_columns_for_insert if col != unique_key_column]
            update_clause_sql = ', '.join(update_clause_parts)

            if not update_clause_parts: 
                logging.error(f"Cannot build UPDATE clause. Is '{unique_key_column}' the only column?")
                return

            sql = f"INSERT INTO `{table}` ({column_list_sql}) VALUES ({placeholders_sql}) ON DUPLICATE KEY UPDATE {update_clause_sql}"
            logging.info(f"SQL Upsert template: {sql}")

            batch = []
            for i, row_from_csv in enumerate(reader):
                total_rows_read += 1
                current_row_data = dict(row_from_csv) 

                skip_this_row = False; missing_critical_info_list = []
                for crit_field in critical_fields:
                    val = current_row_data.get(crit_field, '').strip()
                    if not val or val.upper() == 'N/A':
                        skip_this_row = True; missing_critical_info_list.append(crit_field)
                
                if skip_this_row:
                    critically_skipped_count += 1
                    reason = f"Missing/N/A critical: {', '.join(missing_critical_info_list)}"
                    logging.info(f"Row {i+1}: Skipped before DB. Reason: {reason}.")
                    log_entry = {col: row_from_csv.get(col, '') for col in db_columns_for_insert}
                    log_entry.update({'skip_reason': reason, 'operation_type': 'Skipped (Pre-DB)'})
                    skipped_log_writer.writerow(log_entry)
                    continue 

                try:
                    # Date preprocessing
                    for dt_field in ('start_date', 'end_date'):
                        raw_date = current_row_data.get(dt_field, '').strip()
                        if raw_date and raw_date.upper() != 'N/A':
                            tmp_date = re.sub(r"\s+[A-Z]{3,4}$", '', raw_date).replace(' at ', ' ') # Adjusted regex for 3 or 4 letter TZs
                            try: 
                                # --- MODIFIED LINE: Changed %B to %b ---
                                dt_obj = datetime.strptime(tmp_date, '%b %d, %Y %I:%M %p') 
                                current_row_data[dt_field] = dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                            except ValueError: 
                                logging.debug(f"Row {i+1}: Date parsing error for '{dt_field}': '{raw_date}' (cleaned to '{tmp_date}'). Setting to NULL.")
                                current_row_data[dt_field] = None
                        else: current_row_data[dt_field] = None
                    
                    price_orig_raw_val = current_row_data.get('price_original', '') 
                    try: current_row_data['price_original'] = str(Decimal(price_orig_raw_val.replace('$', '').replace(',', '')))
                    except InvalidOperation: current_row_data['price_original'] = None
                    
                    price_disc_raw_val = current_row_data.get('price_discounted', '').strip() 
                    if price_disc_raw_val and price_disc_raw_val.upper() != 'N/A':
                        try: current_row_data['price_discounted'] = str(Decimal(price_disc_raw_val.replace('$', '').replace(',', '')))
                        except InvalidOperation: current_row_data['price_discounted'] = None
                    elif 'price_discounted' not in current_row_data: 
                        current_row_data['price_discounted'] = None
                    else: 
                        current_row_data['price_discounted'] = None

                    for field, key in [('rating_stars', 'rating_stars'), ('reviews_count', 'reviews_count')]:
                        if key in current_row_data:
                            raw_val = current_row_data.get(key, '').strip()
                            if raw_val and raw_val.upper() != 'N/A':
                                try:
                                    if key == 'reviews_count': current_row_data[key] = int(raw_val.replace(',', ''))
                                    else: current_row_data[key] = str(Decimal(raw_val))
                                except (ValueError, InvalidOperation): current_row_data[key] = None
                            else: current_row_data[key] = None
                    
                    final_values_for_sql = [current_row_data.get(col) for col in db_columns_for_insert]
                    batch.append(tuple(final_values_for_sql))

                except Exception as e_prep: 
                    logging.error(f"Row {i+1}: Preprocessing error: {e_prep}. Skipping.")
                    critically_skipped_count +=1 
                    log_entry = {col: row_from_csv.get(col, '') for col in db_columns_for_insert}
                    log_entry.update({'skip_reason': f"Preprocessing Error: {e_prep}", 'operation_type': 'Skipped (Pre-DB)'})
                    skipped_log_writer.writerow(log_entry)
                    continue

                if len(batch) >= chunk_size:
                    if not dry_run:
                        op_count, upd_count, skp_count = execute_upsert_batch(pool, sql, batch, db_columns_for_insert, skipped_log_writer, "Local DB")
                        operated_count += op_count
                        updated_count += upd_count
                        skipped_due_to_db_error_count += skp_count
                        logging.info(f"Batch processed. Operated: {op_count} (Updated: {upd_count}), DB Skipped: {skp_count}")
                    else:
                        logging.info(f"Dry run: Would attempt to upsert {len(batch)} rows.")
                    batch.clear()

            if batch: 
                if not dry_run:
                    op_count, upd_count, skp_count = execute_upsert_batch(pool, sql, batch, db_columns_for_insert, skipped_log_writer, "Local DB")
                    operated_count += op_count
                    updated_count += upd_count
                    skipped_due_to_db_error_count += skp_count
                    logging.info(f"Final batch processed. Operated: {op_count} (Updated: {upd_count}), DB Skipped: {skp_count}")
                else:
                    logging.info(f"Dry run: Would attempt to upsert {len(batch)} rows (final batch).")
        
    finally:
        if skipped_log_file:
            skipped_log_file.close()
            logging.info(f"Skipped rows log saved to: {skipped_log_filename}")
            if skipped_log_fieldnames and skipped_log_filename.exists() and \
               critically_skipped_count == 0 and skipped_due_to_db_error_count == 0:
                try:
                    with skipped_log_filename.open('r', encoding='utf-8') as f_check:
                        header_line = f_check.readline().strip()
                        second_line = f_check.readline() 
                        expected_header = ','.join(skipped_log_fieldnames)
                        if header_line == expected_header and not second_line:
                             logging.info(f"No rows were logged as skipped. Deleting empty log file: {skipped_log_filename}")
                             skipped_log_filename.unlink()
                except Exception as e_del:
                    logging.warning(f"Could not check or delete empty skipped log file: {e_del}")

    logging.info("--- Local DB Upsert Summary (v5 with date fix) ---") # Updated summary log
    logging.info(f"Total rows read from CSV: {total_rows_read}")
    logging.info(f"Rows skipped (critical data issue before DB): {critically_skipped_count}")
    if not dry_run:
        inserted_count = operated_count - updated_count
        logging.info(f"Rows successfully inserted: {inserted_count}")
        logging.info(f"Rows successfully updated: {updated_count}")
        logging.info(f"Total rows affected in DB (inserted + updated): {operated_count}")
        logging.info(f"Rows skipped by DB (upsert error, logged): {skipped_due_to_db_error_count}")
    else:
        would_attempt_count = total_rows_read - critically_skipped_count
        logging.info(f"Rows that would be attempted for DB upsert (dry run): {would_attempt_count}")

# Execute batch with ON DUPLICATE KEY UPDATE
def execute_upsert_batch(pool, sql: str, data_batch: list, db_columns_for_insert: list, skipped_log_writer: csv.DictWriter, db_label: str):
    conn = None
    cursor = None
    operated_this_batch = 0 
    updated_this_batch = 0
    skipped_this_batch = 0
    try:
        conn = pool.get_connection()
        cursor = conn.cursor()
        conn.start_transaction()
        
        for row_data_tuple in data_batch:
            try:
                cursor.execute(sql, row_data_tuple)
                if cursor.rowcount == 1: 
                    operated_this_batch += 1
                elif cursor.rowcount == 2: 
                    operated_this_batch += 1
                    updated_this_batch +=1
            except Error as row_err:
                logging.debug(f"Row upsert error ({db_label}): {row_err}. Skipping and logging row.")
                if conn: conn.rollback() 
                conn.start_transaction() 
                skipped_this_batch += 1
                row_dict_skipped = dict(zip(db_columns_for_insert, row_data_tuple))
                row_dict_skipped['skip_reason'] = f"{db_label} Row Upsert Error: {row_err}"
                row_dict_skipped['operation_type'] = 'Error (Upsert)'
                skipped_log_writer.writerow(row_dict_skipped)
        
        conn.commit() 

    except Error as batch_err: 
        logging.error(f"General error during batch upsert ({db_label}): {batch_err}.")
        if conn: conn.rollback()
        for row_values_tuple in data_batch[operated_this_batch + updated_this_batch + skipped_this_batch:]: 
            row_dict_log = dict(zip(db_columns_for_insert, row_values_tuple))
            row_dict_log['skip_reason'] = f"{db_label} Batch Upsert Error (General): {batch_err}"
            row_dict_log['operation_type'] = 'Skipped (Batch Error)'
            skipped_log_writer.writerow(row_dict_log)
        skipped_this_batch = len(data_batch) - operated_this_batch - updated_this_batch 
            
    finally:
        if cursor: cursor.close()
        if conn: conn.close()
    return operated_this_batch, updated_this_batch, skipped_this_batch


if __name__ == '__main__':
    setup_logging()
    args = parse_args()
    
    current_script_dir = Path(__file__).parent.resolve()

    if not args.csv_file.is_file():
        logging.error(f"CSV file not found: {args.csv_file}")
        sys.exit(1)
        
    db_connection_config = load_db_config()
    db_pool = create_pool(db_connection_config) 
        
    bulk_upsert_csv(db_pool, args.csv_file, args.table, args.unique_key, args.chunk_size, args.dry_run, current_script_dir)
    logging.info("Script for Local DB upsert (v5 with date fix) finished.")
