import mysql.connector
from mysql.connector import Error
import os
from dotenv import load_dotenv

def create_canonical_asin_string(asin_signature_text, keep_duplicates=True):
    """
    Converts a comma-separated string of ASINs into a canonical (sorted) string.

    Args:
        asin_signature_text (str): The original comma-separated string of ASINs.
        keep_duplicates (bool): If True, keeps duplicate ASINs in the sorted string.
                                If False, only unique ASINs are kept and sorted.

    Returns:
        str or None: The canonical ASIN string, or None if the input is empty/None.
    """
    if not asin_signature_text or not asin_signature_text.strip():
        return None

    asins = [asin.strip() for asin in asin_signature_text.split(',') if asin.strip()]

    if not asins:
        return None

    if not keep_duplicates:
        asins = sorted(list(set(asins)))
    else:
        asins.sort()

    canonical_string = ",".join(asins)
    return canonical_string

def update_amazon_promos_canonical_asins(db_conn_config, batch_size=1000):
    """
    Connects to MySQL, fetches asin_signatures, converts them to unique, canonical form,
    and updates the asin_signature_temp column.
    """
    conn = None
    cursor = None
    updated_row_count = 0
    total_rows_processed = 0

    try:
        conn = mysql.connector.connect(**db_conn_config)
        if conn.is_connected():
            print("Successfully connected to MySQL database")
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) FROM amazon_promos WHERE asin_signature IS NOT NULL AND asin_signature != '';")
            row_from_count_query = cursor.fetchone()
            
            if row_from_count_query:
                (count_value,) = row_from_count_query 
                total_rows_to_process = count_value
            else:
                total_rows_to_process = 0
            
            print(f"Total rows to process: {total_rows_to_process}")

            if total_rows_to_process == 0:
                print("No rows match the criteria for processing.")
                return

            offset = 0
            while True:
                query_fetch = f"""
                    SELECT id, asin_signature 
                    FROM amazon_promos 
                    WHERE asin_signature IS NOT NULL AND asin_signature != ''
                    LIMIT {batch_size} OFFSET {offset};
                """
                cursor.execute(query_fetch)
                rows_batch = cursor.fetchall()

                if not rows_batch:
                    break

                updates_to_execute = []
                for row_id, asin_signature in rows_batch:
                    total_rows_processed += 1
                    canonical_string = create_canonical_asin_string(asin_signature, keep_duplicates=False) 
                    updates_to_execute.append((canonical_string, row_id))

                if updates_to_execute:
                    query_update = """
                        UPDATE amazon_promos 
                        SET asin_signature_temp = %s 
                        WHERE id = %s;
                    """
                    cursor.executemany(query_update, updates_to_execute)
                    conn.commit()
                    updated_row_count += cursor.rowcount
                    print(f"Processed batch. {total_rows_processed}/{total_rows_to_process} rows checked. {cursor.rowcount} rows updated in this batch.")
                
                offset += batch_size

            print(f"\nFinished processing. Total rows updated: {updated_row_count}")

    except Error as e:
        print(f"Error connecting to MySQL or executing query: {e}")
        if conn and conn.is_connected():
            conn.rollback()

    finally:
        if cursor:
            cursor.close()
        if conn and conn.is_connected():
            conn.close()
            print("MySQL connection is closed")

if __name__ == "__main__":
    # Load environment variables from .env file
    load_dotenv()

    # Prepare the database connection configuration dictionary for Remote DB
    db_connection_params = {}

    # Get values from environment variables using REMOTE_* prefixes
    db_host = os.getenv('REMOTE_HOST')
    db_user = os.getenv('REMOTE_USER')
    db_password = os.getenv('REMOTE_PASS')
    db_name = os.getenv('REMOTE_DB')
    port_str = os.getenv('REMOTE_PORT')

    # Validate that essential configuration values were loaded
    missing_env_vars = []
    if db_host is None: missing_env_vars.append('REMOTE_HOST')
    if db_user is None: missing_env_vars.append('REMOTE_USER')
    if db_password is None: missing_env_vars.append('REMOTE_PASS')
    if db_name is None: missing_env_vars.append('REMOTE_DB')
    
    if missing_env_vars:
        print(f"Error: Database configuration is incomplete. Missing environment variables: {', '.join(missing_env_vars)}")
        print("Please check your .env file for REMOTE_HOST, REMOTE_DB, REMOTE_USER, REMOTE_PASS.")
        exit(1)

    # Assign validated essential parameters
    db_connection_params['host'] = db_host
    db_connection_params['user'] = db_user
    db_connection_params['password'] = db_password
    db_connection_params['database'] = db_name

    # Handle port: add to db_connection_params only if valid and converted to int
    if port_str:
        try:
            db_connection_params['port'] = int(port_str)
        except ValueError:
            print(f"Warning: REMOTE_PORT ('{port_str}') is not a valid integer. MySQL will use default port or connection might fail if default is not correct.")
            # If port is invalid, we don't add it to db_connection_params,
            # allowing mysql.connector to use its default (usually 3306).
    
    print("Starting script to update canonical (unique, sorted) ASIN signatures on REMOTE DB...")
    # Pass the correctly typed db_connection_params to the function
    update_amazon_promos_canonical_asins(db_connection_params, batch_size=500)
    print("Script finished.")
