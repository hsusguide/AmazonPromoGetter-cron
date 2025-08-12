#!/usr/bin/env python3
"""
paapi_info_v1.py

Fetches Amazon Product Advertising API (PAAPI) details for a list of ASINs
from a given input CSV file and writes the enriched data to a specified
output file. This version outputs 'title' instead of 'product_title'.

Example Usage:
python3 paapi_info_v1.py \
    --input-file /path/to/your/input.csv \
    --output-file /path/to/your/output.csv
"""
from __future__ import annotations

import csv
import logging
import os
import random
import time
import argparse
import pathlib
from typing import Any

from dotenv import load_dotenv
from paapi5_python_sdk.api.default_api import DefaultApi
from paapi5_python_sdk.models.condition import Condition
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException

# Configure logging
logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] %(message)s",
)


def setup_paapi_client(
    access_key: str,
    secret_key: str,
    host: str,
    region: str,
) -> DefaultApi | None:
    """Initialize and returns a PAAPI DefaultApi client."""
    try:
        client = DefaultApi(
            access_key=access_key,
            secret_key=secret_key,
            host=host,
            region=region,
        )
    except Exception:
        logger.exception("Could not initialize PAAPI DefaultApi client")
        return None
    else:
        logger.info("PAAPI Client initialized for host: %s, region: %s", host, region)
        return client


def get_bsr_data(item: Any) -> tuple[str | None, str]:
    """Extract BSR value and category from a PAAPI item."""
    if not hasattr(item, "browse_node_info") or not item.browse_node_info:
        return None, "Unknown Category"

    browse_node_info = item.browse_node_info
    if (
        hasattr(browse_node_info, "website_sales_rank")
        and browse_node_info.website_sales_rank
    ):
        bsr_value = getattr(browse_node_info.website_sales_rank, "sales_rank", None)
        bsr_cat_name = getattr(browse_node_info.website_sales_rank, "display_name", "Unknown Category")
        if bsr_value:
            return str(bsr_value), bsr_cat_name

    if hasattr(browse_node_info, "browse_nodes") and browse_node_info.browse_nodes:
        for node in browse_node_info.browse_nodes:
            if getattr(node, "sales_rank", None) is not None:
                return str(node.sales_rank), getattr(node, "display_name", "Unknown Category")

    return None, "Unknown Category"


def process_paapi_response(
    response: Any,
    batch_asins: list[str],
) -> list[dict[str, Any]]:
    """Process the PAAPI GetItems response and returns structured data."""
    products_data = []
    if (
        hasattr(response, "items_result")
        and response.items_result
        and hasattr(response.items_result, "items")
        and response.items_result.items
    ):
        for item in response.items_result.items:
            data = {
                "ASIN": "N/A",
                "title": "N/A",
                "image_url": "N/A",
                "price_original": "N/A",
                "BSR": "N/A",
                "BSR_Category": "N/A",
            }
            if hasattr(item, "asin") and item.asin:
                data["ASIN"] = item.asin
            if (
                hasattr(item, "item_info")
                and item.item_info
                and hasattr(item.item_info, "title")
                and item.item_info.title
                and hasattr(item.item_info.title, "display_value")
            ):
                data["title"] = item.item_info.title.display_value

            if (
                hasattr(item, "images")
                and item.images
                and hasattr(item.images, "primary")
                and item.images.primary
                and hasattr(item.images.primary, "large")
            ):
                data["image_url"] = item.images.primary.large.url

            if (
                hasattr(item, "offers")
                and item.offers
                and hasattr(item.offers, "listings")
                and item.offers.listings
                and hasattr(item.offers.listings[0], "price")
            ):
                data["price_original"] = item.offers.listings[0].price.amount

            bsr_value, bsr_cat_name = get_bsr_data(item)

            if bsr_value is not None:
                data["BSR"] = f"#{bsr_value}"
                data["BSR_Category"] = bsr_cat_name
            
            products_data.append(data)

    if hasattr(response, "errors") and response.errors:
        for error in response.errors:
            asin_in_error = getattr(error, "asin", getattr(error, "item_id", "N/A"))
            logger.error(f"PAAPI Error for ASIN {asin_in_error}: {getattr(error, 'code')} - {getattr(error, 'message')}")
            if asin_in_error != "N/A" and not any(p["ASIN"] == asin_in_error for p in products_data):
                products_data.append({"ASIN": asin_in_error, "title": "Error Fetching"})

    returned_asins = {p["ASIN"] for p in products_data}
    products_data.extend(
        {"ASIN": asin, "title": "Failed to Fetch"}
        for asin in batch_asins if asin not in returned_asins
    )
    return products_data


def fetch_product_details(
    paapi_client: DefaultApi,
    item_asins: list[str],
    partner_tag_val: str,
    marketplace_val: str,
) -> list[dict[str, Any]]:
    """Fetch product details for a batch of ASINs using PAAPI."""
    if not item_asins:
        return []

    item_asins_batch = item_asins[:10]
    logger.info(f"Fetching PAAPI details for ASIN(s): {', '.join(item_asins_batch)}")

    get_items_resources = [
        GetItemsResource.ITEMINFO_TITLE,
        GetItemsResource.BROWSENODEINFO_WEBSITESALESRANK,
        GetItemsResource.IMAGES_PRIMARY_LARGE,
        GetItemsResource.OFFERS_LISTINGS_PRICE,
    ]

    try:
        get_items_request = GetItemsRequest(
            partner_tag=partner_tag_val,
            partner_type=PartnerType.ASSOCIATES,
            marketplace=marketplace_val,
            condition=Condition.NEW,
            item_ids=item_asins_batch,
            resources=get_items_resources,
        )
        delay = random.uniform(1, 2)
        logger.info(f"Waiting for {delay:.2f} seconds before API call...")
        time.sleep(delay)
        response = paapi_client.get_items(get_items_request)
        return process_paapi_response(response, item_asins_batch)
    except ApiException as e:
        logger.exception(f"PAAPI ApiException: {e}")
    except Exception as e:
        logger.exception(f"Unexpected error in PAAPI call: {e}")
    
    return [{"ASIN": asin, "Title": "Exception"} for asin in item_asins_batch]


def read_input_csv(input_file_path: pathlib.Path) -> tuple[list[dict], list[str], dict] | None:
    """Read the input CSV and extracts ASINs, skipping invalid rows."""
    try:
        with input_file_path.open(newline="", encoding="utf-8") as infile:
            reader = csv.DictReader(infile)
            input_fieldnames = list(reader.fieldnames or [])
            if 'asin_signature' not in input_fieldnames:
                logger.error("Input CSV must contain an 'asin_signature' column.")
                return None

            valid_rows, primary_asin_map = [], {}
            for i, row in enumerate(reader):
                asin_signature = row.get("asin_signature", "").strip()
                if not asin_signature or asin_signature.upper() == 'N/A':
                    continue
                
                primary_asin = asin_signature.split(",")[0].strip()
                if len(primary_asin) == 10 and primary_asin.isalnum():
                    primary_asin_map[i] = primary_asin
                    valid_rows.append(row)
                else:
                    logger.warning(f"Skipping row with invalid ASIN signature: {asin_signature}")
            
            return valid_rows, input_fieldnames, primary_asin_map
    except FileNotFoundError:
        logger.exception(f"Input file not found: {input_file_path}")
    except Exception as e:
        logger.exception(f"Could not read input CSV: {e}")
    return None


def process_batches(paapi_client: DefaultApi, asins: list[str], partner_tag: str, marketplace: str) -> dict:
    """Process ASINs in batches and return a map of product details."""
    all_product_details_map = {}
    batch_size = 10
    for i in range(0, len(asins), batch_size):
        batch_asins = asins[i : i + batch_size]
        logger.info(f"Processing batch {i // batch_size + 1} of {(len(asins) + batch_size - 1) // batch_size}")
        fetched_details = fetch_product_details(paapi_client, batch_asins, partner_tag, marketplace)
        for detail in fetched_details:
            all_product_details_map[detail["ASIN"]] = detail
    return all_product_details_map


def run_paapi_enrichment(input_path: pathlib.Path, output_path: pathlib.Path):
    """Main orchestration function."""
    load_dotenv()
    access_key = os.getenv("PAAPI_ACCESS_KEY")
    secret_key = os.getenv("PAAPI_SECRET_KEY")
    partner_tag = os.getenv("PAAPI_PARTNER_TAG")
    host = os.getenv("PAAPI_HOST", "webservices.amazon.com")
    region = os.getenv("PAAPI_REGION", "us-east-1")
    marketplace = os.getenv("PAAPI_MARKETPLACE_SITE", "www.amazon.com")

    if not all([access_key, secret_key, partner_tag]):
        logger.error("PAAPI credentials missing in .env file.")
        return
    assert access_key is not None
    assert secret_key is not None
    assert partner_tag is not None

    logger.info(f"Processing input file: {input_path}")
    csv_data = read_input_csv(input_path)
    if not csv_data:
        return
    
    input_rows, input_fieldnames, primary_asin_map = csv_data
    asins_to_lookup = list(set(asin for asin in primary_asin_map.values() if asin))

    if not asins_to_lookup:
        logger.info("No valid ASINs found to look up in the input CSV.")
        return

    paapi_client = setup_paapi_client(access_key, secret_key, host, region)
    if not paapi_client:
        return

    all_product_details_map = process_batches(paapi_client, asins_to_lookup, partner_tag, marketplace)

    output_rows, skipped_count = [], 0
    for i, original_row in enumerate(input_rows):
        primary_asin = primary_asin_map.get(i)
        product_detail = all_product_details_map.get(primary_asin, {})
        price_original = product_detail.get("price_original")

        is_price_valid = False
        if price_original is not None:
            try:
                if float(price_original) > 0:
                    is_price_valid = True
            except (ValueError, TypeError):
                pass
        
        if not is_price_valid:
            logger.warning(f"Skipping ASIN {primary_asin} due to invalid or missing price: '{price_original}'")
            skipped_count += 1
            continue

        row_to_output = original_row.copy()
        bsr_string = product_detail.get("BSR", "")
        row_to_output["BSR"] = str(int(bsr_string[1:])) if bsr_string.startswith("#") else ""
        row_to_output["title"] = product_detail.get("title", "")
        row_to_output["image_url"] = product_detail.get("image_url", "")
        row_to_output["price_original"] = str(price_original)
        output_rows.append(row_to_output)

    if skipped_count > 0:
        logger.info(f"Skipped a total of {skipped_count} rows due to invalid price.")

    output_fieldnames = list(input_fieldnames)
    for col in ["BSR", "title", "image_url", "price_original"]:
        if col not in output_fieldnames:
            output_fieldnames.append(col)

    try:
        with output_path.open("w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=output_fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(output_rows)
        logger.info(f"Successfully wrote {len(output_rows)} product(s) details to {output_path}")
    except Exception as e:
        logger.exception(f"Could not write to CSV: {e}")

def main():
    """Sets up command-line argument parsing."""
    parser = argparse.ArgumentParser(
        description="Enrich a CSV with product info from Amazon's PAAPI.",
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--input-file",
        type=pathlib.Path,
        required=True,
        help="Path to the input CSV file. Must contain an 'asin_signature' column."
    )
    parser.add_argument(
        "--output-file",
        type=pathlib.Path,
        required=True,
        help="Path where the output CSV file will be saved."
    )
    args = parser.parse_args()
    
    run_paapi_enrichment(args.input_file, args.output_file)

if __name__ == "__main__":
    main()
