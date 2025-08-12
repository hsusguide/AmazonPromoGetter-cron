#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import csv
from datetime import datetime
from dotenv import load_dotenv
import time
import random
import mysql.connector
from mysql.connector import pooling, Error as DBError

# Imports for paapi5-python-sdk-1.1.0
from paapi5_python_sdk.api.default_api import DefaultApi
from paapi5_python_sdk.models.condition import Condition
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException

def load_db_config():
    """Loads remote database configuration from environment variables."""
    load_dotenv()
    config = {
        'host': os.getenv('REMOTE_HOST'),
        'port': int(os.getenv('REMOTE_PORT', 3306)), # Default MySQL port
        'user': os.getenv('REMOTE_USER'),
        'password': os.getenv('REMOTE_PASS'),
        'database': os.getenv('REMOTE_DB')
    }
    if not all([config['host'], config['user'], config['password'], config['database']]):
        print("[ERROR] Missing essential Remote DB config keys (REMOTE_HOST, REMOTE_USER, REMOTE_PASS, REMOTE_DB). Please check your .env file.")
        return None
    return config

def fetch_product_details(paapi_client: DefaultApi, item_asins: list, partner_tag_val: str, marketplace_val: str):
    if not item_asins:
        return []
    # Limit to 10 ASINs per request as per PAAPI documentation
    item_asins_batch = item_asins[:10]
    print(f"[INFO] Fetching PAAPI details for ASIN(s): {', '.join(item_asins_batch)} in marketplace: {marketplace_val}")

    try:
        get_items_resources = [
            GetItemsResource.ITEMINFO_TITLE,
            GetItemsResource.BROWSENODEINFO_WEBSITESALESRANK,
            GetItemsResource.BROWSENODEINFO_BROWSENODES_ANCESTOR,
            GetItemsResource.BROWSENODEINFO_BROWSENODES_SALESRANK
        ]
    except AttributeError as e:
        print(f"[ERROR] A GetItemsResource member is likely misnamed or missing: {e}")
        return [] # Return empty list, indicating failure for this batch

    try:
        get_items_request = GetItemsRequest(
            partner_tag=partner_tag_val,
            partner_type=PartnerType.ASSOCIATES,
            marketplace=marketplace_val,
            condition=Condition.NEW,
            item_ids=item_asins_batch,
            resources=get_items_resources,
        )
    except ValueError as exception:
        print(f"[ERROR] Error forming GetItemsRequest: {exception}")
        return [{'ASIN': asin, 'Title': 'Request Formation Error', 'BSR': 'N/A', 'BSR_Category': 'N/A'} for asin in item_asins_batch]
    except Exception as e_req:
        print(f"[ERROR] Unexpected error forming GetItemsRequest: {e_req}")
        return [{'ASIN': asin, 'Title': 'Unexpected Request Error', 'BSR': 'N/A', 'BSR_Category': 'N/A'} for asin in item_asins_batch]

    products_data = []
    processed_or_errored_asins_in_batch = set()

    try:
        delay = random.uniform(1, 2)
        print(f"[INFO] Waiting for {delay:.2f} seconds before PAAPI call...")
        time.sleep(delay)
        
        response = paapi_client.get_items(get_items_request)
        print("[INFO] PAAPI GetItems call successful.")

        if hasattr(response, 'items_result') and response.items_result and \
           hasattr(response.items_result, 'items') and response.items_result.items:
            for item in response.items_result.items:
                data = {'ASIN': 'N/A', 'Title': 'N/A', 'BSR': 'N/A', 'BSR_Category': 'N/A'}
                if hasattr(item,'asin') and item.asin:
                    data['ASIN'] = item.asin
                    processed_or_errored_asins_in_batch.add(item.asin)
                
                if hasattr(item, 'item_info') and item.item_info and \
                   hasattr(item.item_info, 'title') and item.item_info.title and \
                   hasattr(item.item_info.title, 'display_value') and item.item_info.title.display_value:
                    data['Title'] = item.item_info.title.display_value

                bsr_value = None
                bsr_cat_name = "Unknown Category"
                if hasattr(item, 'browse_node_info') and item.browse_node_info:
                    if hasattr(item.browse_node_info, 'website_sales_rank') and item.browse_node_info.website_sales_rank:
                        wsr = item.browse_node_info.website_sales_rank
                        if hasattr(wsr, 'sales_rank') and wsr.sales_rank is not None: 
                            bsr_value = str(wsr.sales_rank)
                    if bsr_value is None and hasattr(item.browse_node_info, 'browse_nodes') and item.browse_node_info.browse_nodes:
                        for node in item.browse_node_info.browse_nodes:
                            node_sales_rank = getattr(node, 'sales_rank', None)
                            if node_sales_rank is not None:
                                if hasattr(node, 'is_primary') and node.is_primary:
                                    bsr_value = str(node_sales_rank); break
                                elif bsr_value is None: 
                                    bsr_value = str(node_sales_rank)
                
                if bsr_value is not None:
                    data['BSR'] = f"#{bsr_value}"
                else:
                    data['BSR'] = 'N/A'
                products_data.append(data)
        
        if hasattr(response, 'errors') and response.errors:
            print("[ERROR] Errors received from PAAPI GetItems call:")
            for error in response.errors:
                code = error.code if hasattr(error, 'code') else 'N/A'
                message = error.message if hasattr(error, 'message') else 'N/A'
                asin_in_error = 'N/A'
                if hasattr(error, 'asin') and error.asin: asin_in_error = error.asin
                elif hasattr(error, 'item_id') and error.item_id: asin_in_error = error.item_id
                
                print(f"  ASIN: {asin_in_error}, Code: {code}, Message: {message}")
                if asin_in_error != 'N/A':
                    processed_or_errored_asins_in_batch.add(asin_in_error)
                    if not any(p['ASIN'] == asin_in_error for p in products_data):
                         products_data.append({'ASIN': asin_in_error, 'Title': 'Error Fetching From PAAPI', 'BSR': 'N/A', 'BSR_Category': 'N/A'})
        
        for asin_val in item_asins_batch:
            if asin_val not in processed_or_errored_asins_in_batch:
                products_data.append({'ASIN': asin_val, 'Title': 'PAAPI No Data/Error', 'BSR': 'N/A', 'BSR_Category': 'N/A'})
        return products_data

    except ApiException as e:
        print(f"[ERROR] PAAPI ApiException: Status {e.status}, Body: {e.body}")
        if e.headers and "x-amzn-RequestId" in e.headers: print(f"  Request ID: {e.headers['x-amzn-RequestId']}")
        return [{'ASIN': asin, 'Title': 'API Exception', 'BSR': 'N/A', 'BSR_Category': 'N/A'} for asin in item_asins_batch]
    except Exception as e:
        print(f"[ERROR] Unexpected error in PAAPI call: {e}")
        import traceback; traceback.print_exc();
        return [{'ASIN': asin, 'Title': 'Unexpected PAAPI Exception', 'BSR': 'N/A', 'BSR_Category': 'N/A'} for asin in item_asins_batch]

def extract_first_asin(asin_signature_str):
    if not asin_signature_str or not isinstance(asin_signature_str, str):
        return None
    first_asin = asin_signature_str.split(',')[0].strip()
    return first_asin if first_asin else None

def main():
    load_dotenv()
    # PAAPI Credentials
    paapi_access_key = os.getenv('PAAPI_ACCESS_KEY')
    paapi_secret_key = os.getenv('PAAPI_SECRET_KEY')
    paapi_partner_tag = os.getenv('PAAPI_PARTNER_TAG')
    paapi_host = os.getenv('PAAPI_HOST', "webservices.amazon.com")
    paapi_region = os.getenv('PAAPI_REGION', "us-east-1")
    paapi_marketplace = os.getenv('PAAPI_MARKETPLACE_SITE', "www.amazon.com")

    if not all([paapi_access_key, paapi_secret_key, paapi_partner_tag]):
        print("[ERROR] PAAPI credentials (ACCESS_KEY, SECRET_KEY, PARTNER_TAG) missing in .env file.")
        return

    # Database Credentials
    db_config = load_db_config() # This will now load REMOTE_DB_* variables
    if not db_config:
        return 

    try:
        paapi_client = DefaultApi(
            access_key=paapi_access_key,
            secret_key=paapi_secret_key,
            host=paapi_host,
            region=paapi_region
        )
        print(f"[INFO] PAAPI Client initialized for host: {paapi_host}, region: {paapi_region}")
    except Exception as e:
        print(f"[ERROR] Could not initialize PAAPI DefaultApi client: {e}")
        return

    db_connection_pool = None
    try:
        db_connection_pool = mysql.connector.pooling.MySQLConnectionPool(
            pool_name="remote_bsr_pool", 
            pool_size=3,
            **db_config
        )
        print("[INFO] Remote Database connection pool created.")
    except DBError as e:
        print(f"[ERROR] Error creating remote database connection pool: {e}")
        return
    
    db_fetch_batch_size = 100 
    paapi_call_batch_size = 10 

    total_rows_updated_count = 0
    processed_at_least_one_batch = False

    try:
        while True:
            conn = None
            cursor = None
            db_rows_to_process_batch = [] 
            rows_from_db_this_iteration = []
            
            try:
                conn = db_connection_pool.get_connection()
                cursor = conn.cursor(dictionary=True)
                query = f"SELECT id, asin_signature FROM amazon_promos WHERE bsr IS NULL LIMIT {db_fetch_batch_size}"
                cursor.execute(query)
                rows_from_db_this_iteration = cursor.fetchall()

                if not rows_from_db_this_iteration:
                    if not processed_at_least_one_batch: # If no rows were ever found
                        print("[INFO] No rows with NULL BSR to process in remote DB from the start.")
                    else: # If previous batches were processed, and now we find no more
                        print("[INFO] All rows with NULL BSR have been processed in remote DB.")
                    break # Exit the while True loop
                
                processed_at_least_one_batch = True
                print(f"[INFO] Fetched {len(rows_from_db_this_iteration)} rows from Remote DB with NULL BSR.")

                asins_for_paapi_lookup = {} 
                
                for db_row in rows_from_db_this_iteration:
                    db_id = db_row['id']
                    asin_signature = db_row.get('asin_signature')
                    primary_asin = extract_first_asin(asin_signature)
                    
                    db_rows_to_process_batch.append({
                        'id': db_id, 
                        'primary_asin': primary_asin, 
                        'bsr_to_update': -2 if not primary_asin else None 
                    })

                    if primary_asin:
                        if primary_asin not in asins_for_paapi_lookup:
                            asins_for_paapi_lookup[primary_asin] = []
                        asins_for_paapi_lookup[primary_asin].append(db_id)
                
                unique_asins_list = list(asins_for_paapi_lookup.keys())
                paapi_results_map = {}

                if unique_asins_list:
                    for i in range(0, len(unique_asins_list), paapi_call_batch_size):
                        current_paapi_batch_asins = unique_asins_list[i:i + paapi_call_batch_size]
                        fetched_details_list = fetch_product_details(
                            paapi_client, current_paapi_batch_asins, paapi_partner_tag, paapi_marketplace
                        )
                        for detail in fetched_details_list:
                            paapi_results_map[detail['ASIN']] = detail 
                
                updates_for_db = [] 
                for row_info in db_rows_to_process_batch:
                    if row_info['bsr_to_update'] == -2: 
                        updates_for_db.append((row_info['bsr_to_update'], row_info['id']))
                        continue

                    primary_asin = row_info['primary_asin']
                    paapi_data = paapi_results_map.get(primary_asin)
                    
                    bsr_final_value = -1 

                    if paapi_data:
                        paapi_title = paapi_data.get('Title', '').lower()
                        if 'error fetching' in paapi_title or \
                           'api exception' in paapi_title or \
                           'unexpected paapi exception' in paapi_title or \
                           'request formation error' in paapi_title or \
                           'unexpected request error' in paapi_title or \
                           'paapi no data/error' in paapi_title: 
                            bsr_final_value = -1 
                        else:
                            bsr_string_from_api = paapi_data.get('BSR', 'N/A')
                            if isinstance(bsr_string_from_api, str) and bsr_string_from_api.startswith('#'):
                                try:
                                    bsr_final_value = int(bsr_string_from_api[1:])
                                except ValueError:
                                    bsr_final_value = -2 
                            else: 
                                bsr_final_value = -2
                    
                    updates_for_db.append((bsr_final_value, row_info['id']))

                if updates_for_db:
                    update_query = "UPDATE amazon_promos SET bsr = %s WHERE id = %s"
                    cursor.executemany(update_query, updates_for_db)
                    conn.commit()
                    total_rows_updated_count += len(updates_for_db)
                    print(f"[INFO] Batch of {len(updates_for_db)} rows updated in Remote DB.")

            except DBError as e:
                print(f"[ERROR] Remote Database error during batch processing: {e}")
                if conn and conn.is_connected():
                    conn.rollback() 
            finally:
                if cursor:
                    cursor.close()
                if conn and conn.is_connected():
                    conn.close() 
            
            # Pause after processing a batch from the DB, before fetching the next one
            if rows_from_db_this_iteration: # Check if any rows were processed in this iteration
                print("[INFO] Pausing for 3 seconds before fetching next DB batch...")
                time.sleep(3)

    finally:
        if db_connection_pool:
            print("[INFO] Script finished. Remote Database connections managed by pool will be closed on timeout or program exit.")
    print(f"[INFO] Total rows updated in this run: {total_rows_updated_count}")


if __name__ == '__main__':
    main()