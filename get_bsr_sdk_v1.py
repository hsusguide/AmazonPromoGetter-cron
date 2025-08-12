#!/usr/bin/env python3
# get_bsr_sdk_v1.py
import os
import time
import json
from dotenv import load_dotenv

# Imports for PAAPI5 Python SDK
from paapi5_python_sdk.api.default_api import DefaultApi # Main API interface
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException
# Configuration and ApiClient are used internally by DefaultApi when initialized as below
# from paapi5_python_sdk.configuration import Configuration 
# from paapi5_python_sdk.api_client import ApiClient

# Load environment variables from .env file
load_dotenv()

# --- Configuration - Loaded from .env file ---
ACCESS_KEY = os.getenv("PAAPI_ACCESS_KEY")
SECRET_KEY = os.getenv("PAAPI_SECRET_KEY")
PARTNER_TAG = os.getenv("PAAPI_PARTNER_TAG")
HOST = os.getenv("PAAPI_HOST")         # e.g., "webservices.amazon.com"
REGION = os.getenv("PAAPI_REGION")       # e.g., "us-east-1"
# --- End Configuration ---

# --- Check to ensure all credentials are loaded ---
if not all([ACCESS_KEY, SECRET_KEY, PARTNER_TAG, HOST, REGION]):
    print("Error: One or more PAAPI credentials are missing from the .env file or environment.")
    print("Please ensure PAAPI_ACCESS_KEY, PAAPI_SECRET_KEY, PAAPI_PARTNER_TAG, PAAPI_HOST, and PAAPI_REGION are set.")
    exit()
# --- End check ---

def get_paapi5_sdk_client(sdk_access_key, sdk_secret_key, sdk_host, sdk_region):
    """Initializes and returns a PAAPI5 SDK DefaultApi client."""
    try:
        # The DefaultApi constructor is designed to handle the creation of 
        # Configuration and ApiClient internally when these four parameters are provided.
        api = DefaultApi(
            access_key=sdk_access_key,
            secret_key=sdk_secret_key,
            host=sdk_host,
            region=sdk_region
        )
        return api
    except ValueError as ve: # DefaultApi can raise ValueError if args are missing
        print(f"Error creating PAAPI5 SDK client (ValueError from DefaultApi): {ve}")
        return None
    except Exception as e:
        print(f"An unexpected error occurred creating PAAPI5 SDK client: {e}")
        return None

def get_bsr_with_sdk(asins_list, paapi_sdk_client, target_host, target_partner_tag):
    """
    Retrieves the BSR and category for a list of ASINs using paapi5_python_sdk.
    """
    if not paapi_sdk_client:
        print("PAAPI SDK client is not initialized.")
        return {}

    all_item_data = {}
    max_asins_per_request = 10 # PAAPI GetItems limit

    marketplace_map = {
        "webservices.amazon.com": "US", "webservices.amazon.co.uk": "UK",
        "webservices.amazon.ca": "CA", "webservices.amazon.de": "DE",
        "webservices.amazon.fr": "FR", "webservices.amazon.it": "IT",
        "webservices.amazon.es": "ES", "webservices.amazon.com.au": "AU",
        "webservices.amazon.com.br": "BR", "webservices.amazon.in": "IN",
        "webservices.amazon.co.jp": "JP", "webservices.amazon.com.mx": "MX",
        "webservices.amazon.ae": "AE", "webservices.amazon.nl": "NL",
        "webservices.amazon.pl": "PL", "webservices.amazon.se": "SE",
        "webservices.amazon.sg": "SG", "webservices.amazon.com.tr": "TR"
    }
    marketplace_id = marketplace_map.get(target_host)
    if not marketplace_id:
        print(f"Warning: Marketplace ID could not be determined for host: {target_host}. Using 'US' as default.")
        marketplace_id = "US"

    get_items_resources = [
        GetItemsResource.ITEMINFO_TITLE,
        GetItemsResource.BROWSENODEINFO_BROWSENODES,
        GetItemsResource.BROWSENODEINFO_BROWSENODES_SALESRANK
    ]

    for i in range(0, len(asins_list), max_asins_per_request):
        asin_batch = asins_list[i:i + max_asins_per_request]
        
        get_items_request = GetItemsRequest(
            partner_tag=target_partner_tag,
            partner_type=PartnerType.ASSOCIATES,
            item_ids=asin_batch,
            resources=get_items_resources,
            marketplace=marketplace_id
        )

        try:
            print(f"\nRequesting data for ASINs: {', '.join(asin_batch)} from Marketplace: {marketplace_id} using SDK...")
            api_response = paapi_sdk_client.get_items(get_items_request)

            if api_response.items_result and api_response.items_result.items:
                for item in api_response.items_result.items:
                    asin = item.asin
                    title = "N/A"
                    if item.item_info and item.item_info.title and item.item_info.title.display_value:
                        title = item.item_info.title.display_value
                    
                    current_item_bsr_info = []
                    if item.browse_node_info and item.browse_node_info.browse_nodes:
                        for node in item.browse_node_info.browse_nodes:
                            category_name = node.display_name if node.display_name else "N/A"
                            category_id = node.id if node.id else "N/A"
                            sales_rank = node.sales_rank 

                            if sales_rank is not None:
                                current_item_bsr_info.append({
                                    "Category": category_name,
                                    "Id": category_id,
                                    "Rank": str(sales_rank)
                                })
                    
                    all_item_data[asin] = {"Title": title, "BSRInfo": current_item_bsr_info}
                    if not current_item_bsr_info:
                         print(f"No direct SalesRank found for ASIN: {asin} in the returned BrowseNodes.")

            elif api_response.errors:
                print(f"API Error for batch {asin_batch}:")
                for error in api_response.errors:
                    print(f"  Code: {error.code}, Message: {error.message}")
            else:
                print(f"No ItemsResult or Errors in response for batch {asin_batch}. Raw Response: {api_response}")

        except ApiException as e:
            print(f"ApiException occurred while processing batch {asin_batch}: Status {e.status}, Reason: {e.reason}")
            try:
                error_body = json.loads(e.body)
                print(f"Error details: {json.dumps(error_body, indent=2)}")
            except:
                print(f"Error body (raw): {e.body}")
        except Exception as e:
            print(f"An unexpected exception occurred while processing batch {asin_batch}: {e}")

        if len(asins_list) > max_asins_per_request and i + max_asins_per_request < len(asins_list):
            print("Waiting briefly to respect API rate limits...")
            time.sleep(1.5)

    return all_item_data

if __name__ == "__main__":
    sdk_client = get_paapi5_sdk_client(ACCESS_KEY, SECRET_KEY, HOST, REGION)

    if not sdk_client:
        print("Exiting due to SDK client initialization failure.")
    else:
        asins_to_check = ["B09B3VJA37", "B08N5WRWNW", "B0CFN25V2N"] 
        if not asins_to_check:
            print("Please provide a list of ASINs in 'asins_to_check'.")
        else:
            print(f"Fetching BSR data for {len(asins_to_check)} ASIN(s) using PAAPI5 SDK...")
            bsr_data = get_bsr_with_sdk(asins_to_check, sdk_client, HOST, PARTNER_TAG)

            if bsr_data:
                print("\n--- BSR Results (SDK Version) ---")
                for asin, data in bsr_data.items():
                    print(f"\nASIN: {asin}")
                    print(f"  Title: {data['Title']}")
                    if data["BSRInfo"]:
                        for bsr_info in data["BSRInfo"]:
                            print(f"  - Category: \"{bsr_info['Category']}\" (ID: {bsr_info['Id']}), Rank: {bsr_info['Rank']}")
                    else:
                        print("  - No BSR information found for this item.")
            else:
                print("Could not retrieve BSR data or no data was processed successfully.")