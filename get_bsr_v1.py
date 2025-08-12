import boto3
import time
import json
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# --- Configuration - Loaded from .env file ---
ACCESS_KEY = os.getenv("PAAPI_ACCESS_KEY")
SECRET_KEY = os.getenv("PAAPI_SECRET_KEY")
PARTNER_TAG = os.getenv("PAAPI_PARTNER_TAG")
HOST = os.getenv("PAAPI_HOST")
REGION = os.getenv("PAAPI_REGION")
# --- End Configuration ---

# --- Check to ensure all credentials are loaded ---
if not all([ACCESS_KEY, SECRET_KEY, PARTNER_TAG, HOST, REGION]):
    print("Error: One or more PAAPI credentials are missing from the .env file or environment.")
    print("Please ensure PAAPI_ACCESS_KEY, PAAPI_SECRET_KEY, PAAPI_PARTNER_TAG, PAAPI_HOST, and PAAPI_REGION are set.")
    exit()
# --- End check ---

def get_paapi_client(host, region, access_key, secret_key):
    """Initializes and returns a PAAPI client."""
    try:
        client = boto3.client(
            'paapi5',
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            endpoint_url=f'https://{host}' # Boto3 appends /paapi5/operation based on the call
        )
        return client
    except Exception as e:
        print(f"Error creating PAAPI client: {e}")
        return None

def get_bsr_and_category(asins_list, paapi_client, target_host, target_partner_tag):
    """
    Retrieves the BSR and category for a list of ASINs using PAAPI 5.0.

    Args:
        asins_list (list): A list of ASIN strings.
        paapi_client (boto3.Client): The initialized PAAPI client.
        target_host (str): The Amazon webservice host (e.g., webservices.amazon.com).
        target_partner_tag (str): The Amazon Associates Partner Tag.

    Returns:
        dict: A dictionary where keys are ASINs and values are dicts
              containing 'Title' and a list 'BSRInfo' (each entry with
              'Category', 'Id', 'Rank'). Returns empty dict if major error.
    """
    if not paapi_client:
        print("PAAPI client is not initialized.")
        return {}

    all_item_data = {}
    max_asins_per_request = 10 # PAAPI GetItems limit

    # Define Marketplace ID based on HOST
    marketplace_map = {
        "webservices.amazon.com": "US",
        "webservices.amazon.co.uk": "UK",
        "webservices.amazon.ca": "CA",
        "webservices.amazon.de": "DE",
        "webservices.amazon.fr": "FR",
        "webservices.amazon.it": "IT",
        "webservices.amazon.es": "ES",
        "webservices.amazon.com.au": "AU",
        "webservices.amazon.com.br": "BR",
        "webservices.amazon.in": "IN",
        "webservices.amazon.co.jp": "JP",
        "webservices.amazon.com.mx": "MX",
        "webservices.amazon.ae": "AE",
        "webservices.amazon.nl": "NL",
        "webservices.amazon.pl": "PL",
        "webservices.amazon.se": "SE",
        "webservices.amazon.sg": "SG",
        "webservices.amazon.com.tr": "TR"
        # Add other marketplaces as needed
    }
    marketplace_id = marketplace_map.get(target_host)
    if not marketplace_id:
        print(f"Warning: Marketplace ID could not be determined for host: {target_host}. Please update marketplace_map.")
        # Fallback based on common regions if host is unknown, or simply error out
        if REGION == "us-east-1": marketplace_id = "US"
        elif REGION == "eu-west-1": marketplace_id = "UK" # Example, could be DE, FR etc.
        else:
            print("Cannot determine Marketplace ID. Exiting.")
            return {}


    for i in range(0, len(asins_list), max_asins_per_request):
        asin_batch = asins_list[i:i + max_asins_per_request]

        payload = {
            "ItemIds": asin_batch,
            "PartnerTag": target_partner_tag,
            "PartnerType": "Associates", # Required
            "Marketplace": marketplace_id,
            "Resources": [
                "ItemInfo.Title",
                "BrowseNodeInfo.BrowseNodes", # Gets basic node info including DisplayName, Id, Ancestor, Children
                "BrowseNodeInfo.BrowseNodes.SalesRank" # Specifically requests SalesRank for those nodes
            ]
        }

        try:
            print(f"\nRequesting data for ASINs: {', '.join(asin_batch)} from Marketplace: {marketplace_id}...")
            response = paapi_client.get_items(**payload) # Using **payload to pass parameters

            if response.get("ItemsResult") and response["ItemsResult"].get("Items"):
                for item in response["ItemsResult"]["Items"]:
                    asin = item["ASIN"]
                    title_info = item.get("ItemInfo", {}).get("Title", {})
                    title = title_info.get("DisplayValue", "N/A") if title_info else "N/A"
                    
                    current_item_bsr_info = []
                    if item.get("BrowseNodeInfo") and item["BrowseNodeInfo"].get("BrowseNodes"):
                        for node in item["BrowseNodeInfo"]["BrowseNodes"]:
                            if node.get("SalesRank") is not None: # Check if SalesRank exists for this node
                                current_item_bsr_info.append({
                                    "Category": node.get("DisplayName", "N/A"),
                                    "Id": node.get("Id", "N/A"),
                                    "Rank": node["SalesRank"]
                                })
                    
                    all_item_data[asin] = {"Title": title, "BSRInfo": current_item_bsr_info}
                    if not current_item_bsr_info:
                         print(f"No direct SalesRank found for ASIN: {asin} in the returned BrowseNodes.")

            elif response.get("Errors"):
                print(f"API Error for batch {asin_batch}:")
                for error in response["Errors"]:
                    print(f"  Code: {error.get('Code')}, Message: {error.get('Message')}")
            else:
                print(f"No ItemsResult in response for batch {asin_batch}. Response: {json.dumps(response, indent=2)}")


        except Exception as e:
            print(f"An exception occurred while processing batch {asin_batch}: {e}")
            # Depending on the error, you might want to retry or skip the batch

        # Respect API rate limits if making many sequential calls (especially across different batches)
        if len(asins_list) > max_asins_per_request and i + max_asins_per_request < len(asins_list):
            print("Waiting briefly to respect API rate limits...")
            time.sleep(1.5) # Adjust sleep time as needed based on your TPS limit

    return all_item_data

if __name__ == "__main__":
    # Initialize client globally using loaded env vars
    paapi_client_instance = get_paapi_client(HOST, REGION, ACCESS_KEY, SECRET_KEY)

    if not paapi_client_instance:
        print("Exiting due to client initialization failure.")
    else:
        # --- Provide your ASIN(s) here ---
        # Example: single ASIN
        # asins_to_check = ["B08N5WRWNW"] # Kindle Paperwhite (example)

        # Example: multiple ASINs
        asins_to_check = ["B09B3VJA37", "B08N5WRWNW", "B0CFN25V2N"] # Example ASINs - adjust as needed for your marketplace
        # asins_to_check = ["INVALIDASIN", "B09B3VJA37"] # To test error handling for one ASIN

        if not asins_to_check:
            print("Please provide a list of ASINs in 'asins_to_check'.")
        else:
            print(f"Fetching BSR data for {len(asins_to_check)} ASIN(s)...")
            # Pass the initialized client and other necessary params
            bsr_data = get_bsr_and_category(asins_to_check, paapi_client_instance, HOST, PARTNER_TAG)

            if bsr_data:
                print("\n--- BSR Results ---")
                for asin, data in bsr_data.items():
                    print(f"\nASIN: {asin}")
                    print(f"  Title: {data['Title']}")
                    if data["BSRInfo"]:
                        for bsr_info in data["BSRInfo"]:
                            print(f"  - Category: \"{bsr_info['Category']}\" (ID: {bsr_info['Id']}), Rank: {bsr_info['Rank']}")
                    else:
                        print("  - No BSR information found for this item (it might not be ranked or SalesRank not returned for its main browse nodes).")
            else:
                print("Could not retrieve BSR data or no data was processed successfully.")
                