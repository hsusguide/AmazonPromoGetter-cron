#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import csv
from datetime import datetime
from dotenv import load_dotenv
import time
import re
import random

# Imports for paapi5-python-sdk-1.1.0
from paapi5_python_sdk.api.default_api import DefaultApi
from paapi5_python_sdk.models.condition import Condition
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException

def fetch_product_details(paapi_client: DefaultApi, item_asins: list, partner_tag_val: str, marketplace_val: str) -> list[dict]:
    if not item_asins:
        return []
    # Limit to 10 ASINs per request as per PAAPI documentation
    item_asins_batch = item_asins[:10]
    print(f"[INFO] Fetching PAAPI details for ASIN(s): {', '.join(item_asins_batch)} in marketplace: {marketplace_val}")

    try:
        get_items_resources = [
            GetItemsResource.ITEMINFO_TITLE, # Needed for title if we want to cross-check, but main title comes from input
            GetItemsResource.BROWSENODEINFO_WEBSITESALESRANK,
            GetItemsResource.BROWSENODEINFO_BROWSENODES_ANCESTOR, # Added ancestor for potentially better BSR context
            GetItemsResource.BROWSENODEINFO_BROWSENODES_SALESRANK # Explicitly request sales rank from browse nodes
            # Other resources like IMAGES, OFFERS, CUSTOMERREVIEWS are removed as only BSR is primary interest here for output
        ]
    except AttributeError as e:
        print(f"[ERROR] A GetItemsResource member is likely misnamed or missing: {e}")
        return []

    try:
        get_items_request = GetItemsRequest(
            partner_tag=partner_tag_val,
            partner_type=PartnerType.ASSOCIATES,
            marketplace=marketplace_val,
            condition=Condition.NEW,
            item_ids=item_asins_batch, # Use the batch
            resources=get_items_resources,
        )
    except ValueError as exception:
        print(f"[ERROR] Error forming GetItemsRequest: {exception}")
        return []
    except Exception as e_req:
        print(f"[ERROR] Unexpected error forming GetItemsRequest: {e_req}")
        return []

    products_data = []
    try:
        # Introduce random delay before the API call
        delay = random.uniform(1, 2)
        print(f"[INFO] Waiting for {delay:.2f} seconds before API call...")
        time.sleep(delay)
        
        response = paapi_client.get_items(get_items_request)
        print("[INFO] PAAPI GetItems call successful.")

        if hasattr(response, 'items_result') and response.items_result and \
           hasattr(response.items_result, 'items') and response.items_result.items:
            for item in response.items_result.items:
                data = {
                    'ASIN': 'N/A', 
                    'Title': 'N/A', # PAAPI Title, primarily for matching, not output unless needed
                    'BSR': 'N/A', 
                    'BSR_Category': 'N/A' # Still fetched for better context if needed internally
                }

                if hasattr(item,'asin') and item.asin:
                    data['ASIN'] = item.asin
                
                if hasattr(item, 'item_info') and item.item_info:
                    if hasattr(item.item_info, 'title') and item.item_info.title and \
                       hasattr(item.item_info.title, 'display_value') and item.item_info.title.display_value:
                        data['Title'] = item.item_info.title.display_value # Store PAAPI title

                bsr_value = None
                bsr_cat_name = "Unknown Category"
                if hasattr(item, 'browse_node_info') and item.browse_node_info:
                    if hasattr(item.browse_node_info, 'website_sales_rank') and item.browse_node_info.website_sales_rank:
                        wsr = item.browse_node_info.website_sales_rank
                        if hasattr(wsr, 'sales_rank') and wsr.sales_rank is not None: 
                            bsr_value = str(wsr.sales_rank)
                        if hasattr(wsr, 'display_name') and wsr.display_name: 
                            bsr_cat_name = wsr.display_name
                        elif hasattr(wsr, 'context_free_name') and wsr.context_free_name: 
                            bsr_cat_name = wsr.context_free_name
                    
                    # Fallback to browse_nodes if website_sales_rank didn't yield a numeric rank
                    if bsr_value is None and hasattr(item.browse_node_info, 'browse_nodes') and item.browse_node_info.browse_nodes:
                        for node in item.browse_node_info.browse_nodes:
                            node_sales_rank = getattr(node, 'sales_rank', None)
                            if node_sales_rank is not None: # Found a sales rank
                                node_display_name = getattr(node, 'display_name', None) or \
                                                    getattr(node, 'context_free_name', "Unknown Category")
                                # Prioritize primary node or the first one found if no primary
                                if hasattr(node, 'is_primary') and node.is_primary:
                                    bsr_value = str(node_sales_rank)
                                    bsr_cat_name = node_display_name
                                    break 
                                elif bsr_value is None: # Take the first one we find if no primary
                                    bsr_value = str(node_sales_rank)
                                    bsr_cat_name = node_display_name
                
                if bsr_value is not None: 
                    data['BSR'] = f"#{bsr_value}" # Keep the '#' for now, will be processed later
                    data['BSR_Category'] = bsr_cat_name
                else: 
                    data['BSR'] = 'N/A'
                    data['BSR_Category'] = 'N/A'
                products_data.append(data)
        
        if hasattr(response, 'errors') and response.errors:
            print("[ERROR] Errors received from PAAPI GetItems call:")
            for error in response.errors:
                code = error.code if hasattr(error, 'code') else 'N/A'
                message = error.message if hasattr(error, 'message') else 'N/A'
                asin_in_error = 'N/A'
                if hasattr(error, 'asin') and error.asin: # Attempt to get ASIN from error if available
                    asin_in_error = error.asin
                elif hasattr(error, 'item_id') and error.item_id:
                    asin_in_error = error.item_id

                print(f"  ASIN: {asin_in_error}, Code: {code}, Message: {message}")
                # Add a placeholder for ASINs that errored out so they can be mapped
                if asin_in_error != 'N/A' and not any(p['ASIN'] == asin_in_error for p in products_data):
                     products_data.append({'ASIN': asin_in_error, 'Title': 'Error Fetching', 'BSR': 'N/A', 'BSR_Category': 'N/A'})

        return products_data
    except ApiException as e:
        print(f"[ERROR] PAAPI ApiException: Status {e.status}, Body: {e.body}")
        if e.headers and "x-amzn-RequestId" in e.headers:
            print(f"  Request ID: {e.headers['x-amzn-RequestId']}")
        # For ASINs in the batch that caused an API exception, mark them as 'N/A'
        for asin_val in item_asins_batch:
            if not any(p['ASIN'] == asin_val for p in products_data):
                products_data.append({'ASIN': asin_val, 'Title': 'API Exception', 'BSR': 'N/A', 'BSR_Category': 'N/A'})
        return products_data 
    except Exception as e:
        print(f"[ERROR] Unexpected error in PAAPI call: {e}")
        import traceback
        traceback.print_exc() 
        for asin_val in item_asins_batch:
            if not any(p['ASIN'] == asin_val for p in products_data):
                products_data.append({'ASIN': asin_val, 'Title': 'Unexpected Exception', 'BSR': 'N/A', 'BSR_Category': 'N/A'})
        return products_data

def find_latest_input_file(folder_path: str):
    """Finds the latest file in a folder matching a pattern with a specific timestamp format."""
    # Regex to capture the timestamp YYYYMMDD_HHMMSS
    # Example: scraped_promos_page_20250528_180235.csv -> 20250528_180235
    timestamp_regex = re.compile(r"scraped_promos_page_(\d{8}_\d{6})\.csv")
    
    latest_file = None
    latest_timestamp_str = None
    latest_datetime = None

    try:
        for filename in os.listdir(folder_path):
            match = timestamp_regex.match(filename)
            if match:
                current_timestamp_str = match.group(1)
                try:
                    current_datetime = datetime.strptime(current_timestamp_str, '%Y%m%d_%H%M%S')
                    if latest_datetime is None or current_datetime > latest_datetime:
                        latest_datetime = current_datetime
                        latest_file = os.path.join(folder_path, filename)
                        latest_timestamp_str = current_timestamp_str
                except ValueError:
                    print(f"[WARN] Filename {filename} contains a malformed timestamp.")
                    continue
    except FileNotFoundError:
        print(f"[ERROR] Input folder not found: {folder_path}")
        return None, None
        
    if not latest_file:
        print("No matching input file.")
        return None, None
        
    return latest_file, latest_timestamp_str

def main():
    load_dotenv()
    access_key = os.getenv('PAAPI_ACCESS_KEY')
    secret_key = os.getenv('PAAPI_SECRET_KEY')
    partner_tag = os.getenv('PAAPI_PARTNER_TAG')
    host = os.getenv('PAAPI_HOST', "webservices.amazon.com")
    region = os.getenv('PAAPI_REGION', "us-east-1")
    marketplace = os.getenv('PAAPI_MARKETPLACE_SITE', "www.amazon.com")

    if not all([access_key, secret_key, partner_tag, host, region, marketplace]):
        print("[ERROR] PAAPI credentials/settings missing in .env file.")
        return
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    input_folder = os.path.join(script_dir, 'CSV_OUTPUT')
    output_folder = os.path.join(script_dir, 'PAAPI_PRODUCT_DETAILS_OUTPUT')
    os.makedirs(output_folder, exist_ok=True)

    input_file_path, input_file_timestamp = find_latest_input_file(input_folder)

    if not input_file_path:
        return

    print(f"[INFO] Processing latest input file: {input_file_path}")

    input_rows = []
    asins_to_lookup = set() # Use a set to store unique ASINs
    primary_asin_map = {} # To map original row index to its primary ASIN for BSR lookup

    try:
        with open(input_file_path, 'r', newline='', encoding='utf-8') as infile:
            reader = csv.DictReader(infile)
            input_fieldnames = reader.fieldnames if reader.fieldnames else []
            for i, row in enumerate(reader):
                input_rows.append(row)
                asin_signature = row.get('asin_signature', '').strip()
                primary_asin = None
                if asin_signature:
                    primary_asin = asin_signature.split(',')[0].strip()
                    if primary_asin: # Ensure primary_asin is not empty after stripping
                        asins_to_lookup.add(primary_asin)
                primary_asin_map[i] = primary_asin # Store even if None, to handle later
    except FileNotFoundError:
        print(f"[ERROR] Input file not found: {input_file_path}")
        return
    except IOError as e:
        print(f"[ERROR] Could not read input CSV: {e}")
        return

    if not input_rows:
        print("[INFO] Input CSV is empty.")
        return
    if not asins_to_lookup:
        print("[INFO] No ASINs found to look up in the input CSV.")
        # Proceed to write output with N/A BSR if needed, or decide other behavior
        # For now, let's assume if no ASINs, we might just copy or add empty BSR.
        # Let's just add BSR as None for all rows and write.

    all_product_details_map = {}
    if asins_to_lookup:
        try:
            default_api_client = DefaultApi(access_key=access_key, secret_key=secret_key, host=host, region=region) # type: ignore
            print(f"[INFO] PAAPI Client initialized for host: {host}, region: {region}")
        except Exception as e:
            print(f"[ERROR] Could not initialize PAAPI DefaultApi client: {e}")
            return

        asin_list_unique = list(asins_to_lookup)
        batch_size = 10 
        
        for i in range(0, len(asin_list_unique), batch_size):
            batch_asins = asin_list_unique[i:i+batch_size]
            print(f"[INFO] Processing batch {i//batch_size + 1} of { (len(asin_list_unique) + batch_size - 1)//batch_size } for {len(batch_asins)} ASINs.")
            fetched_details = fetch_product_details(default_api_client, batch_asins, partner_tag, marketplace) # type: ignore
            for detail in fetched_details:
                all_product_details_map[detail['ASIN']] = detail

    # Prepare data for output CSV
    output_rows = []
    for i, original_row in enumerate(input_rows):
        row_to_output = original_row.copy()
        primary_asin_for_row = primary_asin_map.get(i)
        bsr_value_processed = None # Default to None (will be empty string in CSV)

        if primary_asin_for_row and primary_asin_for_row in all_product_details_map:
            product_detail = all_product_details_map[primary_asin_for_row]
            bsr_string = product_detail.get('BSR', 'N/A')
            if isinstance(bsr_string, str) and bsr_string.startswith('#'):
                try:
                    bsr_value_processed = int(bsr_string[1:])
                except ValueError:
                    bsr_value_processed = None # Failed conversion, keep as None
            elif bsr_string == 'N/A': # Explicit N/A from API
                 bsr_value_processed = None
            # If bsr_string is already an int (though not expected from fetch_product_details), keep it.
            elif isinstance(bsr_string, int):
                bsr_value_processed = bsr_string

        row_to_output['BSR'] = bsr_value_processed if bsr_value_processed is not None else '' # Ensure empty string for None
        output_rows.append(row_to_output)

    # Write to output CSV
    output_csv_filename = os.path.join(output_folder, f'scraped_promos_page_bsr_{input_file_timestamp}.csv')
    
    # Ensure 'BSR' is in fieldnames if not already (it shouldn't be in input_fieldnames)
    output_fieldnames = input_fieldnames + ['BSR'] if 'BSR' not in input_fieldnames else input_fieldnames
    if not input_fieldnames and output_rows: # Handle case where input CSV might be empty or only header
        output_fieldnames = list(output_rows[0].keys())


    if not output_rows and not input_fieldnames: # If input was completely empty
        print("[INFO] No data to write to output CSV as input was empty.")
        # Create an empty file with BSR header if desired
        # with open(output_csv_filename, 'w', newline='', encoding='utf-8') as csvfile:
        #     writer = csv.writer(csvfile)
        #     if 'BSR' not in input_fieldnames:
        #         writer.writerow(input_fieldnames + ['BSR'])
        #     else:
        #         writer.writerow(input_fieldnames)
        # print(f"[SUCCESS] Wrote empty CSV with headers to {output_csv_filename}")
        return
    elif not output_rows and input_fieldnames: # Header existed, no data rows
        print("[INFO] Input CSV had headers but no data rows. Writing headers to output.")
        try:
            with open(output_csv_filename, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=output_fieldnames, extrasaction='ignore')
                writer.writeheader()
            print(f"[SUCCESS] Wrote headers to {output_csv_filename}")
        except IOError:
            print(f"[ERROR] Could not write headers to CSV: {output_csv_filename}")
        except Exception as e:
            print(f"[ERROR] Unexpected error during CSV writing: {e}")
        return


    try:
        with open(output_csv_filename, 'w', newline='', encoding='utf-8') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=output_fieldnames, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(output_rows)
        print(f"[SUCCESS] Wrote {len(output_rows)} product(s) details to {output_csv_filename}")
    except IOError:
        print(f"[ERROR] Could not write to CSV: {output_csv_filename}")
    except Exception as e:
        print(f"[ERROR] Unexpected error during CSV writing: {e}")

if __name__ == '__main__':
    main()