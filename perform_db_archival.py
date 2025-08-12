#!/usr/bin/env python3
"""
perform_db_archival.py

Connects to a MySQL database (local or remote based on argument) and performs:
1. Archives expired promos from 'amazon_promos' to 'amazon_promos_archive'.
   - Includes 'price_discounted'.
   - Uses LEFT JOIN to avoid inserting rows with IDs already in the archive.
2. Deletes archived/expired promos from 'amazon_promos'.
3. Deletes promos with NULL end_date from 'amazon_promos'.

Uses environment variables for database configuration (prefixed with LOCAL_ or DB_).
"""
import os
import sys
import logging
import argparse
from pathlib import Path
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import pooling, Error
from datetime import datetime

# Configure logging
def setup_logging(log_file_path):
    """Sets up logging to console and a file."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file_path)
        ]
    )

# Parse CLI arguments
def parse_args():
    """Parses command-line arguments."""
    parser = argparse.ArgumentParser(
        description='Archives expired data from amazon_promos to amazon_promos_archive.'
    )
    parser.add_argument(
        '--config',
        type=str,
        choices=['local', 'remote'],
        required=True,
        help="Specify 'local' or 'remote' DB configuration to use (from .env/.env.local)."
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help="Log actions that would be taken, but do not execute them on the DB."
    )
    return parser.parse_args()

# Load DB credentials based on config type
def load_db_config(config_type: str, script_dir: Path):
    """Loads database configuration from .env files based on specified type (local/remote)."""
    env_local_path = script_dir / ".env.local"
    env_path = script_dir / ".env"
    
    # Load .env first, then .env.local to allow .env.local to override
    if env_path.exists():
        logging.info(f"Loading environment variables from: {env_path}")
        load_dotenv(dotenv_path=env_path)
    if env_local_path.exists():
        logging.info(f"Loading and overriding with environment variables from: {env_local_path}")
        load_dotenv(dotenv_path=env_local_path, override=True)
    
    if not env_path.exists() and not env_local_path.exists():
        logging.warning(f".env.local or .env not found in script directory: {script_dir}. Relying on system environment variables.")

    prefix = ''
    db_name_var = ''
    db_pass_var_options = []

    if config_type == 'local':
        prefix = 'LOCAL_'
        db_name_var = f'{prefix}DB'
        db_pass_var_options = [f'{prefix}PASS', f'{prefix}PASSWORD']
    elif config_type == 'remote':
        prefix = 'DB_' # As used in your upload_csv_to_mysql_v3.py
        db_name_var = f'{prefix}NAME'
        db_pass_var_options = [f'{prefix}PASSWORD', f'{prefix}PASS']
    else:
        logging.error(f"Invalid config_type: {config_type}. Must be 'local' or 'remote'.")
        sys.exit(1)

    db_password = None
    for pass_var in db_pass_var_options:
        db_password = os.getenv(pass_var)
        if db_password:
            break
            
    config = {
        'host': os.getenv(f'{prefix}HOST'),
        'port': int(os.getenv(f'{prefix}PORT', 3306)),
        'user': os.getenv(f'{prefix}USER'),
        'password': db_password,
        'database': os.getenv(db_name_var)
    }

    essential_keys = ['host', 'user', 'database']
    missing_keys = [k for k in essential_keys if not config[k]]
    if missing_keys:
        logging.error(f"Missing essential {config_type.capitalize()} DB config keys: {missing_keys} (checked for {prefix}HOST, {prefix}USER, {db_name_var}).")
        sys.exit(1)
    
    # Allow root with no password for local dev, otherwise warn if password is not set
    if not config['password'] and not (config_type == 'local' and config['user'] == 'root'):
         logging.warning(f"Password environment variable for {config_type} user '{config['user']}' is not set (checked {', '.join(db_pass_var_options)}).")

    logging.info(f"{config_type.capitalize()} DB Config: Host={config['host']}, User={config['user']}, DB={config['database']}, Port={config['port']}")
    return config

# Create a connection pool
def create_pool(db_config, config_type: str):
    """Creates a MySQL connection pool."""
    pool_name = f"{config_type}_archive_pool_py" # Unique pool name
    try:
        # Ensure connection timeout is reasonable
        db_config_with_timeout = db_config.copy()
        db_config_with_timeout['connection_timeout'] = int(os.getenv('DB_CONNECTION_TIMEOUT', 30)) # 30 seconds default

        return mysql.connector.pooling.MySQLConnectionPool(
            pool_name=pool_name,
            pool_size=2, # Archival is usually a single-threaded process
            **db_config_with_timeout
        )
    except Error as e:
        logging.error(f"Error creating connection pool for {config_type.capitalize()} DB: {e}")
        sys.exit(1)

def execute_archival_process(pool, dry_run: bool):
    """Executes the archival SQL queries."""
    conn = None
    cursor = None
    archived_count = 0
    deleted_from_active_count = 0
    deleted_null_end_date_count = 0

    # SQL for Action 1: Archive expired promos
    sql_archive = """
    INSERT INTO amazon_promos_archive (
        id, promo_url, category, discount_percent, company, promo_code,
        start_date, end_date, title, image_url, affiliate_url,
        price_original, price_discounted,
        rating_stars, reviews_count, asin_signature, created_at
        -- deleted_at in amazon_promos_archive should have DEFAULT CURRENT_TIMESTAMP
    )
    SELECT
        ap.id, ap.promo_url, ap.category, ap.discount_percent, ap.company, ap.promo_code,
        ap.start_date, ap.end_date, ap.title, ap.image_url, ap.affiliate_url,
        ap.price_original, ap.price_discounted,
        ap.rating_stars, ap.reviews_count, ap.asin_signature, ap.created_at
    FROM
        amazon_promos ap
    LEFT JOIN
        amazon_promos_archive apa ON ap.id = apa.id
    WHERE
        ap.end_date IS NOT NULL AND ap.end_date < NOW()
        AND apa.id IS NULL;
    """

    # SQL for Action 2: Delete archived/expired promos from active table
    sql_delete_expired = """
    DELETE FROM amazon_promos
    WHERE end_date IS NOT NULL AND end_date < NOW();
    """

    # SQL for Action 3: Delete promos with NULL end_date from active table
    sql_delete_null_end_date = """
    DELETE FROM amazon_promos
    WHERE end_date IS NULL;
    """

    try:
        conn = pool.get_connection()
        cursor = conn.cursor()
        conn.start_transaction()

        logging.info("Starting archival process...")

        # Action 1: Archive
        if not dry_run:
            logging.info("Executing: Archiving expired promos...")
            cursor.execute(sql_archive)
            archived_count = cursor.rowcount
            logging.info(f"Archived {archived_count} promos into amazon_promos_archive.")
        else:
            # For dry run, estimate how many would be archived
            cursor.execute("SELECT COUNT(*) FROM amazon_promos ap LEFT JOIN amazon_promos_archive apa ON ap.id = apa.id WHERE ap.end_date IS NOT NULL AND ap.end_date < NOW() AND apa.id IS NULL;")
            result = cursor.fetchone()
            archived_count = result[0] if result else 0
            logging.info(f"[DRY RUN] Would archive {archived_count} promos into amazon_promos_archive.")

        # Action 2: Delete expired from active
        if not dry_run:
            logging.info("Executing: Deleting expired/archived promos from amazon_promos...")
            cursor.execute(sql_delete_expired)
            deleted_from_active_count = cursor.rowcount
            logging.info(f"Deleted {deleted_from_active_count} expired/archived promos from amazon_promos.")
        else:
            cursor.execute("SELECT COUNT(*) FROM amazon_promos WHERE end_date IS NOT NULL AND end_date < NOW();")
            result = cursor.fetchone()
            deleted_from_active_count = result[0] if result else 0
            logging.info(f"[DRY RUN] Would delete {deleted_from_active_count} expired/archived promos from amazon_promos.")

        # Action 3: Delete NULL end_date from active
        if not dry_run:
            logging.info("Executing: Deleting promos with NULL end_date from amazon_promos...")
            cursor.execute(sql_delete_null_end_date)
            deleted_null_end_date_count = cursor.rowcount
            logging.info(f"Deleted {deleted_null_end_date_count} promos with NULL end_date from amazon_promos.")
        else:
            cursor.execute("SELECT COUNT(*) FROM amazon_promos WHERE end_date IS NULL;")
            result = cursor.fetchone()
            deleted_null_end_date_count = result[0] if result else 0
            logging.info(f"[DRY RUN] Would delete {deleted_null_end_date_count} promos with NULL end_date from amazon_promos.")

        if not dry_run:
            conn.commit()
            logging.info("Archival process committed successfully.")
        else:
            logging.info("[DRY RUN] No changes were committed to the database.")

    except Error as e:
        logging.error(f"Database error during archival process: {e}")
        if conn and not dry_run:
            logging.info("Rolling back transaction due to error.")
            conn.rollback()
    except Exception as ex:
        logging.error(f"An unexpected error occurred: {ex}")
        if conn and not dry_run:
            logging.info("Rolling back transaction due to unexpected error.")
            conn.rollback()
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("Database connection closed.")
    
    logging.info("--- Archival Summary ---")
    logging.info(f"Promos that would be/were archived: {archived_count}")
    logging.info(f"Expired promos that would be/were deleted from active table: {deleted_from_active_count}")
    logging.info(f"NULL end_date promos that would be/were deleted from active table: {deleted_null_end_date_count}")


if __name__ == '__main__':
    args = parse_args()
    script_dir = Path(__file__).parent.resolve()
    
    # Setup logging with a unique log file name for each run/config
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    logs_dir = script_dir / 'LOGS'
    logs_dir.mkdir(exist_ok=True) # Create LOGS directory if it doesn't exist
    log_file_path = logs_dir / f'archival_process_{args.config}_{timestamp}.log'
    setup_logging(log_file_path)

    logging.info(f"Starting DB archival script for '{args.config}' configuration. Dry run: {args.dry_run}")
    
    db_connection_config = load_db_config(args.config, script_dir)
    db_pool = create_pool(db_connection_config, args.config)
        
    execute_archival_process(db_pool, args.dry_run)
    
    logging.info(f"DB archival script for '{args.config}' finished. Check log: {log_file_path}")
