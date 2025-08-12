#!/usr/bin/env python3
import os
import logging
import mysql.connector
from mysql.connector.connection import MySQLConnectionAbstract # For connection type hint
from mysql.connector.cursor import MySQLCursorAbstract # For cursor type hint
from dotenv import load_dotenv # Dependency: pip install python-dotenv
import argparse
from typing import List, Dict, Any, Optional

# --- Global Configuration ---
# Configure logging
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE_PATH = os.path.join(LOG_DIR, 'remove_duplicates.log')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(module)s - %(funcName)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE_PATH),
        logging.StreamHandler()
    ]
)

# Load environment variables from .env file
load_dotenv()

# --- Database Configuration ---
def get_db_config() -> Optional[Dict[str, Any]]:
    """Loads database configuration from environment variables."""
    try:
        remote_port_str = os.getenv("REMOTE_PORT")
        if remote_port_str is None:
            logging.error("REMOTE_PORT is missing in your .env file.")
            return None
        remote_port = int(remote_port_str)

        required_vars = ["REMOTE_HOST", "REMOTE_DB", "REMOTE_USER", "REMOTE_PASS"]
        for var in required_vars:
            if os.getenv(var) is None:
                logging.error(f"{var} is missing in your .env file.")
                return None

        db_conf = {
            'host': os.getenv("REMOTE_HOST"),
            'port': remote_port,
            'database': os.getenv("REMOTE_DB"),
            'user': os.getenv("REMOTE_USER"),
            'password': os.getenv("REMOTE_PASS"),
            'autocommit': False # Important for transactions
        }
        return db_conf
    except ValueError as e:
        logging.error(f"Error processing .env variables for DB config: {e}")
        return None
    except Exception as e:
        logging.error(f"Unexpected error in get_db_config: {e}")
        return None

def ensure_archive_table_exists(cursor: MySQLCursorAbstract, db_connection: MySQLConnectionAbstract) -> bool:
    """Checks if 'duplicate_promos' table exists, creates it if not."""
    try:
        cursor.execute("SHOW TABLES LIKE 'duplicate_promos';")
        if cursor.fetchone():
            logging.info("'duplicate_promos' table already exists.")
            return True
        else:
            logging.info("'duplicate_promos' table not found. Creating it...")
            cursor.execute("CREATE TABLE duplicate_promos LIKE amazon_promos;")
            # Consider altering 'id' in duplicate_promos to not be auto_increment if preserving original IDs,
            # and dropping unique keys if they might cause issues with multiple archives of the same item.
            # For now, this simple LIKE copy is used.
            db_connection.commit()
            logging.info("'duplicate_promos' table created successfully.")
            return True
    except mysql.connector.Error as err:
        logging.error(f"Database error in ensure_archive_table_exists: {err}")
        return False
    except Exception as e:
        logging.error(f"Unexpected error in ensure_archive_table_exists: {e}")
        return False


def find_ids_to_remove(cursor: MySQLCursorAbstract) -> List[int]:
    """
    Identifies the IDs of duplicate rows in 'amazon_promos' to be removed.
    Keeps the row with the latest end_date, then highest id for tie-breaking.
    """
    query = """
    WITH RankedPromos AS (
        SELECT
            id,
            ROW_NUMBER() OVER (
                PARTITION BY asin_signature, title
                ORDER BY end_date DESC, id DESC
            ) as rn
        FROM
            amazon_promos
        WHERE 
            asin_signature IS NOT NULL AND title IS NOT NULL 
    )
    SELECT id
    FROM RankedPromos
    WHERE rn > 1;
    """
    try:
        cursor.execute(query)
        ids_to_remove = [row[0] for row in cursor.fetchall() if row and row[0] is not None]
        logging.info(f"Found {len(ids_to_remove)} duplicate promo IDs to remove.")
        return ids_to_remove
    except mysql.connector.Error as err:
        logging.error(f"Database error in find_ids_to_remove: {err}")
        return []
    except Exception as e:
        logging.error(f"Unexpected error in find_ids_to_remove: {e}")
        return []

def archive_and_delete_duplicates(cursor: MySQLCursorAbstract, 
                                  db_connection: MySQLConnectionAbstract, 
                                  ids_to_remove: List[int], 
                                  dry_run: bool = True):
    """
    Archives specified rows to 'duplicate_promos' and then deletes them from 'amazon_promos'.
    If dry_run is True, only logs actions without modifying data.
    """
    if not ids_to_remove:
        logging.info("No duplicate IDs to process.")
        return

    logging.info(f"Processing {len(ids_to_remove)} IDs for archival and deletion.")
    
    ids_tuple = tuple(ids_to_remove)
    
    if dry_run:
        logging.info("[DRY RUN] The following promo IDs would be archived and then deleted:")
        if ids_tuple: # Check if there are IDs to fetch details for
            # Constructing the query safely with placeholders for a variable number of IDs
            select_query_template = "SELECT id, title, asin_signature, end_date FROM amazon_promos WHERE id IN ({})"
            placeholders_select = ', '.join(['%s'] * len(ids_tuple))
            select_query = select_query_template.format(placeholders_select)
            try:
                cursor.execute(select_query, ids_tuple)
                for row_data in cursor.fetchall(): # Renamed 'row' to 'row_data' to avoid conflict
                    if row_data: # Ensure row_data is not None
                         logging.info(f"[DRY RUN]  - ID: {row_data[0]}, Title: {str(row_data[1])[:50]}..., ASIN_Sig: {row_data[2]}, EndDate: {row_data[3]}")
            except mysql.connector.Error as err:
                logging.error(f"[DRY RUN] Error fetching details for IDs: {err}")
        logging.info(f"[DRY RUN] Total IDs identified for removal: {len(ids_to_remove)}")
        return

    try:
        logging.info("Starting transaction for archiving and deleting duplicates.")
        db_connection.start_transaction()

        # Archive rows
        archive_query_template = "INSERT INTO duplicate_promos SELECT * FROM amazon_promos WHERE id IN ({})"
        placeholders = ', '.join(['%s'] * len(ids_tuple))
        archive_query = archive_query_template.format(placeholders)
        
        cursor.execute(archive_query, ids_tuple)
        archived_count = cursor.rowcount
        logging.info(f"Archived {archived_count} rows to 'duplicate_promos' table.")

        # Delete rows
        delete_query_template = "DELETE FROM amazon_promos WHERE id IN ({})"
        delete_query = delete_query_template.format(placeholders)

        cursor.execute(delete_query, ids_tuple)
        deleted_count = cursor.rowcount
        logging.info(f"Deleted {deleted_count} rows from 'amazon_promos' table.")

        if archived_count == deleted_count and archived_count == len(ids_to_remove):
            db_connection.commit()
            logging.info("Transaction committed successfully.")
        else:
            logging.warning(f"Mismatch in counts: Expected to process {len(ids_to_remove)}, "
                            f"Archived: {archived_count}, Deleted: {deleted_count}. Rolling back transaction.")
            db_connection.rollback()
            logging.info("Transaction rolled back due to count mismatch.")

    except mysql.connector.Error as err:
        logging.error(f"Database error during archive/delete transaction: {err}")
        if db_connection.is_connected():
            db_connection.rollback()
            logging.info("Transaction rolled back due to database error.")
    except Exception as e:
        logging.error(f"Unexpected error during archive/delete: {e}")
        if db_connection.is_connected():
            db_connection.rollback()
            logging.info("Transaction rolled back due to unexpected error.")

def main(dry_run_mode: bool):
    """Main function to execute the duplicate removal process."""
    logging.info(f"Starting duplicate removal script. Dry run mode: {dry_run_mode}")

    db_conf = get_db_config()
    if not db_conf:
        logging.error("Database configuration failed. Exiting.")
        return

    conn: Optional[MySQLConnectionAbstract] = None # Type hint for conn
    cursor: Optional[MySQLCursorAbstract] = None # Type hint for cursor
    try:
        conn = mysql.connector.connect(**db_conf) # type: ignore 
        # Pylance might still complain about **db_conf if db_conf can be None, 
        # but we return if it is. The connect() call itself is what Pylance had issues with for the return type.
        # The actual object type returned by mysql.connector.connect can be MySQLConnection or PooledMySQLConnection.
        # Using MySQLConnectionAbstract covers these.

        if not conn.is_connected():
            logging.error("Failed to connect to the database.")
            return
        
        logging.info("Successfully connected to the database.")
        cursor = conn.cursor()

        if not ensure_archive_table_exists(cursor, conn):
            logging.error("Failed to ensure 'duplicate_promos' table exists. Exiting.")
            return

        ids_to_remove = find_ids_to_remove(cursor)

        if ids_to_remove:
            archive_and_delete_duplicates(cursor, conn, ids_to_remove, dry_run=dry_run_mode)
        else:
            logging.info("No duplicates found matching the criteria.")

    except mysql.connector.Error as err:
        logging.error(f"A MySQL connection or operational error occurred in main: {err}")
    except Exception as e:
        logging.exception(f"An unexpected error occurred in main: {e}")
    finally:
        if cursor:
            try:
                cursor.close()
            except mysql.connector.Error:
                pass 
        if conn and conn.is_connected():
            try:
                conn.close()
                logging.info("Database connection closed.")
            except mysql.connector.Error as e:
                logging.error(f"Error closing database connection: {e}")
        else:
            if conn is None:
                logging.info("Database connection was never established.")
            else:
                logging.info("No active database connection to close or connection already closed.")
    
    logging.info("Duplicate removal script finished.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Clean up duplicate promotions from the amazon_promos table.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Identify duplicates but do not archive or delete them. Logs what would be done."
    )
    args = parser.parse_args()

    main(dry_run_mode=args.dry_run)