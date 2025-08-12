#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import csv
from datetime import datetime
from dotenv import load_dotenv
import time

# Imports for paapi5-python-sdk-1.1.0
from paapi5_python_sdk.api.default_api import DefaultApi
from paapi5_python_sdk.models.condition import Condition
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException

def fetch_product_details(paapi_client: DefaultApi, item_asins: list, partner_tag_val: str, marketplace_val: str):
    if not item_asins:
        return []
    print(f"[INFO] Fetching PAAPI details for ASIN(s): {', '.join(item_asins)} in marketplace: {marketplace_val}")

    try:
        # Define resources based on GetItemsResource enum members.
        # These names are based on your previous dir() output.
        get_items_resources = [
            GetItemsResource.ITEMINFO_TITLE,
            GetItemsResource.IMAGES_PRIMARY_LARGE,
            GetItemsResource.OFFERSV2_LISTINGS_PRICE,      # For current selling price
            GetItemsResource.OFFERS_LISTINGS_SAVINGBASIS, # To get a potential "list price" or "was price"
            GetItemsResource.CUSTOMERREVIEWS_COUNT,
            GetItemsResource.CUSTOMERREVIEWS_STARRATING,
            GetItemsResource.BROWSENODEINFO_WEBSITESALESRANK,
            GetItemsResource.BROWSENODEINFO_BROWSENODES,
            # ItemInfo.Features might be useful too, but let's keep it focused for now
            # GetItemsResource.ITEMINFO_FEATURES
        ]
    except AttributeError as e:
        print(f"[ERROR] A GetItemsResource member is likely misnamed or missing: {e}")
        print("Verify names from: python3 -c \"from paapi5_python_sdk.models.get_items_resource import GetItemsResource; print(dir(GetItemsResource))\"")
        return []

    try:
        get_items_request = GetItemsRequest(
            partner_tag=partner_tag_val,
            partner_type=PartnerType.ASSOCIATES,
            marketplace=marketplace_val,
            condition=Condition.NEW,
            item_ids=item_asins,
            resources=get_items_resources,
        )
    except ValueError as exception:
        print(f"[ERROR] Error forming GetItemsRequest: {exception}"); return []
    except Exception as e_req:
        print(f"[ERROR] Unexpected error forming GetItemsRequest: {e_req}"); return []

    products_data = []
    try:
        response = paapi_client.get_items(get_items_request)
        print("[INFO] PAAPI GetItems call successful.")

        if hasattr(response, 'items_result') and response.items_result and \
           hasattr(response.items_result, 'items') and response.items_result.items: # type: ignore [attr-defined]
            for item in response.items_result.items: # type: ignore [attr-defined]
                data = {
                    'ASIN': 'N/A', 'Title': 'N/A', 'ImageURL': 'N/A',
                    'DetailPageURL': 'N/A', 'CurrentPrice': 'N/A', 'ListPrice': 'N/A',
                    'RatingStars': 'N/A', 'ReviewsCount': 'N/A',
                    'BSR': 'N/A', 'BSR_Category': 'N/A'
                }

                if hasattr(item,'asin') and item.asin: data['ASIN'] = item.asin
                if hasattr(item,'detail_page_url') and item.detail_page_url: data['DetailPageURL'] = item.detail_page_url

                if hasattr(item, 'item_info') and item.item_info:
                    if hasattr(item.item_info, 'title') and item.item_info.title and \
                       hasattr(item.item_info.title, 'display_value') and item.item_info.title.display_value:
                        data['Title'] = item.item_info.title.display_value
                
                if hasattr(item, 'images') and item.images and \
                   hasattr(item.images, 'primary') and item.images.primary and \
                   hasattr(item.images.primary, 'large') and item.images.primary.large and \
                   hasattr(item.images.primary.large, 'url') and item.images.primary.large.url:
                    data['ImageURL'] = item.images.primary.large.url

                # Current Price (Offer Price)
                current_price_str = None
                if hasattr(item, 'offers_v2') and item.offers_v2 and \
                   hasattr(item.offers_v2, 'listings') and item.offers_v2.listings:
                    listing_v2 = item.offers_v2.listings[0]
                    if isinstance(listing_v2, dict) and 'Price' in listing_v2:
                        price_obj_v2 = listing_v2['Price']
                        if hasattr(price_obj_v2, 'display_amount') and price_obj_v2.display_amount:
                            current_price_str = price_obj_v2.display_amount
                    elif hasattr(listing_v2, 'price') and listing_v2.price and \
                         hasattr(listing_v2.price, 'display_amount') and listing_v2.price.display_amount:
                        current_price_str = listing_v2.price.display_amount
                data['CurrentPrice'] = current_price_str if current_price_str else 'N/A'

                # List Price (from SavingBasis if available)
                list_price_str = None
                if hasattr(item, 'offers') and item.offers and \
                   hasattr(item.offers, 'listings') and item.offers.listings and \
                   hasattr(item.offers.listings[0], 'saving_basis') and item.offers.listings[0].saving_basis and \
                   hasattr(item.offers.listings[0].saving_basis, 'display_amount') and item.offers.listings[0].saving_basis.display_amount:
                    list_price_str = item.offers.listings[0].saving_basis.display_amount
                
                # If list price wasn't found via SavingBasis, and we have a current price, list price is same as current
                data['ListPrice'] = list_price_str if list_price_str else data['CurrentPrice']


                if hasattr(item, 'customer_reviews') and item.customer_reviews:
                    if hasattr(item.customer_reviews, 'star_rating') and item.customer_reviews.star_rating is not None:
                        data['RatingStars'] = str(item.customer_reviews.star_rating)
                    if hasattr(item.customer_reviews, 'count') and item.customer_reviews.count is not None:
                        data['ReviewsCount'] = str(item.customer_reviews.count)
                
                bsr_value = None; bsr_cat_name = "Unknown Category"
                if hasattr(item, 'browse_node_info') and item.browse_node_info:
                    if hasattr(item.browse_node_info, 'website_sales_rank') and item.browse_node_info.website_sales_rank:
                        wsr = item.browse_node_info.website_sales_rank
                        if hasattr(wsr, 'sales_rank') and wsr.sales_rank is not None: bsr_value = str(wsr.sales_rank)
                        if hasattr(wsr, 'display_name') and wsr.display_name: bsr_cat_name = wsr.display_name
                        elif hasattr(wsr, 'context_free_name') and wsr.context_free_name: bsr_cat_name = wsr.context_free_name
                    if bsr_value is None and hasattr(item.browse_node_info, 'browse_nodes') and item.browse_node_info.browse_nodes:
                        for node in item.browse_node_info.browse_nodes:
                            node_sales_rank = getattr(node, 'sales_rank', None)
                            if node_sales_rank is not None:
                                node_display_name = getattr(node, 'display_name', None) or \
                                                    getattr(node, 'context_free_name', "Unknown Category")
                                if hasattr(node, 'is_primary') and node.is_primary:
                                    bsr_value = str(node_sales_rank); bsr_cat_name = node_display_name; break 
                                elif bsr_value is None: 
                                    bsr_value = str(node_sales_rank); bsr_cat_name = node_display_name
                if bsr_value is not None: data['BSR'] = f"#{bsr_value}"; data['BSR_Category'] = bsr_cat_name
                else: data['BSR'] = 'N/A'; data['BSR_Category'] = 'N/A'
                products_data.append(data)
        
        if hasattr(response, 'errors') and response.errors: # type: ignore [attr-defined]
            print("[ERROR] Errors received from PAAPI GetItems call:")
            for error in response.errors: # type: ignore [attr-defined]
                code = error.code if hasattr(error, 'code') else 'N/A'
                message = error.message if hasattr(error, 'message') else 'N/A'
                print(f"  Code: {code}, Message: {message}")
        return products_data
    except ApiException as e:
        print(f"[ERROR] PAAPI ApiException: Status {e.status}, Body: {e.body}")
        if e.headers and "x-amzn-RequestId" in e.headers: print(f"  Request ID: {e.headers['x-amzn-RequestId']}")
        return products_data # Return any partially processed data
    except Exception as e:
        print(f"[ERROR] Unexpected error in PAAPI call: {e}")
        import traceback; traceback.print_exc(); return products_data

def main():
    load_dotenv()
    access_key = os.getenv('PAAPI_ACCESS_KEY')
    secret_key = os.getenv('PAAPI_SECRET_KEY')
    partner_tag = os.getenv('PAAPI_PARTNER_TAG')
    host = os.getenv('PAAPI_HOST', "webservices.amazon.com")
    region = os.getenv('PAAPI_REGION', "us-east-1")
    marketplace = os.getenv('PAAPI_MARKETPLACE_SITE', "www.amazon.com")

    if not all([access_key, secret_key, partner_tag, host, region, marketplace]):
        print("[ERROR] PAAPI credentials/settings missing in .env file."); return
    assert access_key is not None; assert secret_key is not None; assert partner_tag is not None

    try:
        default_api_client = DefaultApi(access_key=access_key, secret_key=secret_key, host=host, region=region)
        print(f"[INFO] PAAPI Client initialized for host: {host}, region: {region}")
    except Exception as e:
        print(f"[ERROR] Could not initialize PAAPI DefaultApi client: {e}"); return

    asins_to_query = ["B0F4DNL1FV", "B0F1MXPFH1", "B0DWS7GKZM"] # Example: Amazon Echo Dot
    if not asins_to_query: print("[INFO] No ASINs to query."); return

    print(f"[INFO] Fetching details for ASIN(s): {', '.join(asins_to_query)}")
    all_product_details = fetch_product_details(default_api_client, asins_to_query, partner_tag, marketplace)

    if not all_product_details: print("[INFO] No product details fetched. Exiting."); return

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(script_dir, 'PAAPI_PRODUCT_DETAILS_OUTPUT'); os.makedirs(output_dir, exist_ok=True) # New folder
    output_csv_filename = os.path.join(output_dir, f'amazon_product_details_{timestamp}.csv')
    
    # Updated CSV fieldnames
    csv_fieldnames = ['ASIN', 'Title', 'ImageURL', 'DetailPageURL', 'CurrentPrice', 'ListPrice', 
                      'RatingStars', 'ReviewsCount', 'BSR', 'BSR_Category']

    try:
        with open(output_csv_filename, 'w', newline='', encoding='utf-8') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=csv_fieldnames, extrasaction='ignore')
            writer.writeheader(); writer.writerows(all_product_details)
        print(f"[SUCCESS] Wrote {len(all_product_details)} product(s) details to {output_csv_filename}")
    except IOError: print(f"[ERROR] Could not write to CSV: {output_csv_filename}")
    except Exception as e: print(f"[ERROR] Unexpected error during CSV writing: {e}")

if __name__ == '__main__':
    main()