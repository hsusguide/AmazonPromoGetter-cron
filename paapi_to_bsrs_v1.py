#!/usr/bin/env python3
"""
paapi_to_bsrs_v1.py

Reads a CSV file containing ASINs, fetches detailed product information for
them using the Amazon Product Advertising API (PAAPI), and outputs a new,
enriched CSV file.

- Skips rows with invalid or missing ASINs.
- Batches ASINs into groups of 10 for efficient API calls.
- Respects the 1 request/second API rate limit.
- Reads all necessary credentials from a .env file.
"""
import time
import os
import csv
from datetime import datetime
from dotenv import load_dotenv
from typing import cast

# Import the PAAPI5 library
import paapi5_python_sdk
from paapi5_python_sdk.api import default_api
# --- CORRECTED IMPORTS ---
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.models.get_items_response import GetItemsResponse
from paapi5_python_sdk.rest import ApiException
# -------------------------

# --- CONFIGURATION ---
INPUT_CSV_NAME = "output_asins_v5_20250726_212728.csv"
OUTPUT_CSV_NAME_PREFIX = "paapi_to_bsrs_v1_output"
# --------------------

def parse_paapi_item(item) -> dict:
    """Safely extracts the desired information from a PAAPI item object."""
    data = {
        "title": "N/A", "image_url": "N/A", "price_original": "N/A",
        "rating_stars": "N/A", "reviews_count": "N/A", "BSR": "N/A"
    }

    if item.item_info and item.item_info.title:
        data["title"] = item.item_info.title.display_value
    if item.images and item.images.primary and item.images.primary.large:
        data["image_url"] = item.images.primary.large.url
    if item.offers and item.offers.listings and item.offers.listings[0].price:
        data["price_original"] = item.offers.listings[0].price.display_amount
    if item.customer_reviews:
        data["rating_stars"] = item.customer_reviews.star_rating or "N/A"
        data["reviews_count"] = item.customer_reviews.count or "N/A"
    if item.browse_node_info and item.browse_node_info.website_sales_rank:
        data["BSR"] = item.browse_node_info.website_sales_rank.sales_rank
    return data

def main():
    """Main function to read data, call PAAPI, and write the new CSV."""
    load_dotenv()

    access_key = os.getenv("PAAPI_ACCESS_KEY")
    secret_key = os.getenv("PAAPI_SECRET_KEY")
    partner_tag = os.getenv("PAAPI_PARTNER_TAG")
    host = os.getenv("PAAPI_HOST")
    region = os.getenv("PAAPI_REGION")

    if not all([access_key, secret_key, partner_tag, host, region]):
        print("[ERROR] One or more PAAPI credentials are missing from your .env file.")
        return

    api_client = paapi5_python_sdk.ApiClient(
        host=host, region=region, access_key=access_key, secret_key=secret_key
    )
    api = default_api.DefaultApi(api_client)

    try:
        with open(INPUT_CSV_NAME, mode='r', newline='', encoding='utf-8') as infile:
            reader = csv.DictReader(infile)
            input_fieldnames = reader.fieldnames or []
            rows_to_process = [
                row for row in reader 
                if (row.get("asin_signature") and 
                    row["asin_signature"] != "N/A" and 
                    not row["asin_signature"].startswith("ERROR"))
            ]
    except FileNotFoundError:
        print(f"[ERROR] Input file not found: '{INPUT_CSV_NAME}'")
        return

    if not rows_to_process:
        print("[INFO] No valid rows with ASINs to process. Exiting.")
        return

    asins_to_fetch = [row["asin_signature"].split(",")[0] for row in rows_to_process]
    unique_asins = sorted(list(set(asins_to_fetch)))
    asin_batches = [unique_asins[i:i + 10] for i in range(0, len(unique_asins), 10)]
    print(f"[INFO] Prepared {len(unique_asins)} unique ASINs in {len(asin_batches)} batches from {len(rows_to_process)} valid rows.")

    paapi_results = {}
    for i, batch in enumerate(asin_batches):
        print(f"[API] Fetching batch {i+1}/{len(asin_batches)}...")
        try:
            get_items_request = GetItemsRequest(
                partner_tag=partner_tag,
                partner_type=PartnerType.ASSOCIATES,
                item_ids=batch,
                resources=[
                    GetItemsResource.ITEMINFO_TITLE, GetItemsResource.IMAGES_PRIMARY_LARGE,
                    GetItemsResource.OFFERS_LISTINGS_PRICE, GetItemsResource.CUSTOMERREVIEWS_COUNT,
                    GetItemsResource.CUSTOMERREVIEWS_STARRATING, GetItemsResource.BROWSENODEINFO_WEBSITESALESRANK,
                ],
            )
            response: GetItemsResponse = cast(GetItemsResponse, api.get_items(get_items_request))
            if response.items_result and response.items_result.items:
                for item in response.items_result.items:
                    paapi_results[item.asin] = parse_paapi_item(item)
            if response.errors:
                print(f"[WARN] Received errors in batch {i+1}: {response.errors}")
        except ApiException as e:
            print(f"[ERROR] PAAPI call failed for batch {i+1}: {e}")
        time.sleep(1.1)

    final_rows = []
    for row in rows_to_process:
        first_asin = row["asin_signature"].split(",")[0]
        api_data = paapi_results.get(first_asin, {})

        row["title"] = api_data.get("title", "N/A")
        row["image_url"] = api_data.get("image_url", "N/A")
        row["price_original"] = api_data.get("price_original", "N/A")
        row["rating_stars"] = api_data.get("rating_stars", "N/A")
        row["reviews_count"] = api_data.get("reviews_count", "N/A")
        row["BSR"] = api_data.get("BSR", "N/A")

        price_str = str(row["price_original"]).replace("$", "").replace(",", "")
        discount_str = str(row.get("discount_percent", "0"))
        try:
            price_float = float(price_str)
            discount_float = float(discount_str)
            discounted_price = price_float * (1 - (discount_float / 100.0))
            row["price_discounted"] = f"{round(discounted_price, 2):.2f}"
        except (ValueError, TypeError):
            row["price_discounted"] = "N/A"
        final_rows.append(row)

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    output_filename = f"{OUTPUT_CSV_NAME_PREFIX}_{timestamp}.csv"
    output_fieldnames = [
        "promo_url", "category", "discount_percent", "company", "promo_code",
        "start_date", "end_date", "affiliate_url", "asin_signature", "image_url",
        "price_discounted", "price_original", "rating_stars", "reviews_count", "title", "BSR"
    ]
    
    with open(output_filename, "w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=output_fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(final_rows)

    print("-" * 50)
    print(f"[COMPLETE] Enriched data for {len(final_rows)} rows.")
    print(f"Results saved to: {output_filename}")

if __name__ == "__main__":
    main()