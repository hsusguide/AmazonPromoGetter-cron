import mysql.connector
from mysql.connector import Error, IntegrityError
from mysql.connector.abstracts import MySQLConnectionAbstract
from mysql.connector.cursor import MySQLCursorDict 
import os
from dotenv import load_dotenv
import logging
import argparse
from typing import List, Dict, Any, Optional, Tuple, cast

# Setup basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def get_table_column_names(conn: MySQLConnectionAbstract, table_name: str) -> List[str]:
    """Fetches column names for a given table using its own buffered cursor."""
    temp_cursor = None
    column_names: List[str] = []
    try:
        # Use a buffered cursor for this self-contained operation
        temp_cursor = conn.cursor(buffered=True) 
        temp_cursor.execute(f"SELECT * FROM `{table_name}` LIMIT 0")
        if temp_cursor.description:
            column_names = [desc[0] for desc in temp_cursor.description]
        else:
            logging.warning(f"Cursor description is None for table {table_name}. No columns found or error in query.")
        # With buffered=True, results (if any) are fetched immediately.
        # No explicit fetchall() or reset() should be needed here to clear state for this simple query.
        return column_names
    except Error as e:
        logging.error(f"Error fetching column names for table {table_name}: {e}")
        raise 
    finally:
        if temp_cursor:
            temp_cursor.close() # Closing a buffered cursor should be cleaner

def process_duplicates(db_conn_config: Dict[str, Any]):
    """
    Identifies duplicate rows in amazon_promos based on (asin_signature, title),
    keeps the newest (latest end_date, then highest id), and archives others
    to promo_duplicates.
    """
    conn_obj: Optional[MySQLConnectionAbstract] = None 
    cursor: Optional[MySQLCursorDict] = None 
    archived_count_total = 0
    processed_groups_count = 0

    try:
        raw_conn = mysql.connector.connect(**db_conn_config)
        conn = cast(MySQLConnectionAbstract, raw_conn) 
        assert conn is not None, "Database connection failed silently." 
        conn_obj = conn 

        logging.info("Fetching column names for amazon_promos...")
        promo_column_names: List[str] = get_table_column_names(conn, "amazon_promos")
        if not promo_column_names:
            logging.error("Could not retrieve column names. Exiting.")
            if conn_obj and conn_obj.is_connected(): # Check conn_obj for safety
                conn_obj.close()
            return

        raw_cursor = conn.cursor(dictionary=True) 
        cursor = cast(MySQLCursorDict, raw_cursor) 
        assert cursor is not None, "Failed to create database cursor."

        logging.info("Identifying duplicate groups (asin_signature, title)...")
        query_find_duplicate_groups = """
            SELECT asin_signature, title, COUNT(*) as group_count
            FROM amazon_promos
            GROUP BY asin_signature, title
            HAVING COUNT(*) > 1;
        """
        cursor.execute(query_find_duplicate_groups)
        
        raw_duplicate_groups = cursor.fetchall()
        duplicate_groups: List[Dict[str, Any]] = [cast(Dict[str, Any], row) for row in raw_duplicate_groups] if raw_duplicate_groups else []

        if not duplicate_groups:
            logging.info("No duplicate groups found based on (asin_signature, title). Nothing to process.")
            return

        logging.info(f"Found {len(duplicate_groups)} duplicate groups to process.")

        for group_data in duplicate_groups:
            group: Dict[str, Any] = group_data 
            current_asin_sig: Optional[str] = group['asin_signature']
            current_title: str = group['title'] 
            processed_groups_count += 1
            
            logging.info(f"\nProcessing group {processed_groups_count}/{len(duplicate_groups)}: ASIN Sig='{current_asin_sig}', Title='{current_title}'")

            try:
                # Rely on default autocommit=False behavior; DML will start a transaction
                # conn.start_transaction() # Removed

                query_fetch_group_rows = """
                    SELECT * FROM amazon_promos
                    WHERE (asin_signature <=> %s) AND (title = %s)
                    ORDER BY end_date DESC, id DESC;
                """
                param_asin_sig_for_query: Optional[str] = str(current_asin_sig) if current_asin_sig is not None else None
                param_title_for_query: str = str(current_title) 
                
                cursor.execute(query_fetch_group_rows, (param_asin_sig_for_query, param_title_for_query))
                
                raw_rows_in_group = cursor.fetchall()
                rows_in_group: List[Dict[str, Any]] = [cast(Dict[str, Any], row) for row in raw_rows_in_group] if raw_rows_in_group else []

                if not rows_in_group or len(rows_in_group) <= 1:
                    logging.warning(f"  Skipping group ASIN Sig='{current_asin_sig}', Title='{current_title}' as it no longer appears to be a duplicate group (or has <=1 row).")
                    # No DML operations were performed, so no explicit commit/rollback needed for this group here
                    # if conn.in_transaction: conn.rollback() # Not needed if no DML started a transaction
                    continue

                row_to_keep: Dict[str, Any] = rows_in_group[0]
                row_to_keep_id: Optional[int] = row_to_keep['id'] 
                row_to_keep_end_date: Any = row_to_keep['end_date']

                logging.info(f"  Keeping row with ID: {row_to_keep_id} (end_date: {row_to_keep_end_date})")

                rows_to_archive: List[Dict[str, Any]] = rows_in_group[1:]
                archived_in_group_count = 0

                if not rows_to_archive:
                    logging.info(f"  No other rows to archive in this group besides the one kept.")
                    # No DML operations were performed
                    # if conn.in_transaction: conn.commit() # Not needed
                    continue

                cols_for_replace = ', '.join([f'`{c}`' for c in promo_column_names])
                placeholders = ', '.join(['%s'] * len(promo_column_names))
                sql_replace_into_duplicates = f"REPLACE INTO promo_duplicates ({cols_for_replace}) VALUES ({placeholders})"

                # First DML will start a transaction if autocommit is False
                for archival_row_data in rows_to_archive:
                    archival_row: Dict[str, Any] = archival_row_data 
                    
                    row_id_to_archive_any: Any = archival_row['id'] 
                    archival_row_end_date: Any = archival_row['end_date']
                    logging.info(f"    Archiving row with ID: {row_id_to_archive_any} (end_date: {archival_row_end_date})...")
                    
                    values_for_replace_list: list = []
                    for col_name in promo_column_names:
                        val: Any = archival_row[col_name] 
                        if isinstance(val, (dict, list, set)): 
                             logging.warning(f"Found complex type for {col_name} in row ID {row_id_to_archive_any}, converting to str.")
                             values_for_replace_list.append(str(val))
                        else:
                             values_for_replace_list.append(val)
                    
                    values_for_replace_tuple: Tuple = tuple(values_for_replace_list)
                    cursor.execute(sql_replace_into_duplicates, values_for_replace_tuple)
                    logging.info(f"      Row ID {row_id_to_archive_any} inserted/replaced into promo_duplicates.")

                    sql_delete_from_promos = "DELETE FROM amazon_promos WHERE id = %s"
                    
                    param_delete_id: Optional[int] = None
                    if row_id_to_archive_any is not None:
                        try:
                            param_delete_id = int(row_id_to_archive_any) 
                        except (ValueError, TypeError):
                            logging.error(f"      ID {row_id_to_archive_any} is not a valid integer for deletion. Archival row data: {archival_row}")
                            if getattr(conn, 'in_transaction', False): conn.rollback() 
                            raise ValueError(f"ID {row_id_to_archive_any} is not a valid integer for deletion")
                    
                    if param_delete_id is None: 
                        logging.error(f"      Cannot delete row with NULL ID. Archival row data: {archival_row}")
                        if getattr(conn, 'in_transaction', False): conn.rollback() 
                        raise ValueError("ID for deletion cannot be None")

                    cursor.execute(sql_delete_from_promos, (param_delete_id,)) 
                    logging.info(f"      Row ID {row_id_to_archive_any} deleted from amazon_promos.")
                    archived_in_group_count +=1
                
                if getattr(conn, 'in_transaction', False): conn.commit() 
                logging.info(f"  Successfully processed group. Archived {archived_in_group_count} row(s). Transaction committed.")
                archived_count_total += archived_in_group_count

            except Error as group_error:
                logging.error(f"  Error processing group ASIN Sig='{current_asin_sig}', Title='{current_title}': {group_error}")
                if conn and getattr(conn, 'in_transaction', False): 
                    conn.rollback()
                logging.info(f"  Transaction for group ASIN Sig='{current_asin_sig}', Title='{current_title}' rolled back due to DB Error.")
            except ValueError as val_error: 
                logging.error(f"  ValueError during processing group ASIN Sig='{current_asin_sig}', Title='{current_title}': {val_error}")
                # Rollback might have already occurred if the ValueError was raised after a DB error
                if conn and getattr(conn, 'in_transaction', False):
                    logging.info("  Rolling back transaction due to ValueError after DML.")
                    conn.rollback()
            
            logging.info("-" * 30)

        logging.info(f"\n--- Deduplication Summary ---")
        logging.info(f"Total duplicate groups identified and processed: {processed_groups_count}")
        logging.info(f"Total rows archived to 'promo_duplicates' and deleted from 'amazon_promos': {archived_count_total}")

    except Error as e:
        logging.error(f"A database error occurred: {e}")
        if conn_obj and conn_obj.is_connected() and getattr(conn_obj, 'in_transaction', False): 
            conn_obj.rollback()
    except Exception as ex:
        logging.error(f"An unexpected error occurred: {ex}")
        if conn_obj and conn_obj.is_connected() and getattr(conn_obj, 'in_transaction', False):
            conn_obj.rollback()
    finally:
        if cursor: 
            cursor.close()
        if conn_obj and conn_obj.is_connected(): 
            conn_obj.close()
            logging.info("MySQL connection is closed.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Find and archive duplicate promos, connecting to either LOCAL or REMOTE database.")
    parser.add_argument(
        "--env", 
        type=str, 
        choices=['local', 'remote'], 
        required=True, 
        help="Specify the database environment: 'local' or 'remote'"
    )
    args = parser.parse_args()
    
    environment_prefix = args.env.upper()
    logging.info(f"Selected environment: {args.env.upper()}")

    load_dotenv()

    db_connection_params: Dict[str, Any] = {}
    
    host_var = f"{environment_prefix}_HOST"
    user_var = f"{environment_prefix}_USER"
    pass_var = f"{environment_prefix}_PASS"
    db_var = f"{environment_prefix}_DB"
    port_var = f"{environment_prefix}_PORT"

    db_host: Optional[str] = os.getenv(host_var)
    db_user: Optional[str] = os.getenv(user_var)
    db_password: Optional[str] = os.getenv(pass_var)
    db_name: Optional[str] = os.getenv(db_var)
    port_str: Optional[str] = os.getenv(port_var)

    missing_env_vars: List[str] = []
    if db_host is None: missing_env_vars.append(host_var)
    if db_user is None: missing_env_vars.append(user_var)
    if db_password is None: missing_env_vars.append(pass_var)
    if db_name is None: missing_env_vars.append(db_var)
    
    if missing_env_vars:
        logging.error(f"Database configuration for {environment_prefix} is incomplete. Missing environment variables: {', '.join(missing_env_vars)}")
        logging.error("Please check your .env file.")
        exit(1)

    db_connection_params['host'] = db_host
    db_connection_params['user'] = db_user
    db_connection_params['password'] = db_password
    db_connection_params['database'] = db_name

    if port_str:
        try:
            db_connection_params['port'] = int(port_str)
        except ValueError:
            logging.warning(f"{port_var} ('{port_str}') is not a valid integer. MySQL will use default port or connection might fail if default is not correct.")
    
    logging.info(f"Starting script to find and archive duplicate promos on {environment_prefix} DB...")
    process_duplicates(db_connection_params)
    logging.info("Script finished.")
