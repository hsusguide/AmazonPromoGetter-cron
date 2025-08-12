#!/usr/bin/env python3
"""Fetches Amazon Product Advertising API (PAAPI) details for a list of ASINs.

This script reads a CSV file of scraped Amazon promotions, extracts the primary
ASIN for each product, and uses the PAAPI to fetch the Best Sellers Rank (BSR)
and price. It then writes the original data along with the new information to a
new CSV file, skipping any rows where a valid price could not be obtained.
"""
from __future__ import annotations

import csv
import logging
import os
import random
import re
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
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


def get_bsr_from_wsr(wsr: Any) -> tuple[str | None, str]:
    """Extract BSR from website sales rank."""
    bsr_value = None
    bsr_cat_name = "Unknown Category"
    if hasattr(wsr, "sales_rank") and wsr.sales_rank is not None:
        bsr_value = str(wsr.sales_rank)
    if hasattr(wsr, "display_name") and wsr.display_name:
        bsr_cat_name = wsr.display_name
    elif hasattr(wsr, "context_free_name") and wsr.context_free_name:
        bsr_cat_name = wsr.context_free_name
    return bsr_value, bsr_cat_name


def get_bsr_from_nodes(
    browse_nodes: list[Any],
) -> tuple[str | None, str]:
    """Extract BSR from browse nodes."""
    bsr_value = None
    bsr_cat_name = "Unknown Category"
    for node in browse_nodes:
        node_sales_rank = getattr(node, "sales_rank", None)
        if node_sales_rank is not None:
            node_display_name = getattr(
                node,
                "display_name",
                None,
            ) or getattr(node, "context_free_name", "Unknown Category")
            if hasattr(node, "is_primary") and node.is_primary:
                return str(node_sales_rank), node_display_name
            if bsr_value is None:
                bsr_value = str(node_sales_rank)
                bsr_cat_name = node_display_name
    return bsr_value, bsr_cat_name


def get_bsr_data(item: Any) -> tuple[str | None, str]:
    """Extract BSR value and category from a PAAPI item."""
    if not hasattr(item, "browse_node_info") or not item.browse_node_info:
        return None, "Unknown Category"

    browse_node_info = item.browse_node_info
    if (
        hasattr(browse_node_info, "website_sales_rank")
        and browse_node_info.website_sales_rank
    ):
        bsr_value, bsr_cat_name = get_bsr_from_wsr(browse_node_info.website_sales_rank)
        if bsr_value:
            return bsr_value, bsr_cat_name

    if hasattr(browse_node_info, "browse_nodes") and browse_node_info.browse_nodes:
        return get_bsr_from_nodes(browse_node_info.browse_nodes)

    return None, "Unknown Category"


def process_paapi_response(
    response: Any,
    batch_asins: list[str],
) -> list[dict[str, str]]:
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
                "product_title": "N/A",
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
                and item.item_info.title.display_value
            ):
                data["product_title"] = item.item_info.title.display_value

            if (
                hasattr(item, "images")
                and item.images
                and hasattr(item.images, "primary")
                and item.images.primary
                and hasattr(item.images.primary, "large")
                and item.images.primary.large
                and hasattr(item.images.primary.large, "url")
            ):
                data["image_url"] = item.images.primary.large.url

            if (
                hasattr(item, "offers")
                and item.offers
                and hasattr(item.offers, "listings")
                and item.offers.listings
                and hasattr(item.offers.listings[0], "price")
                and item.offers.listings[0].price
            ):
                data["price_original"] = item.offers.listings[0].price.amount

            bsr_value, bsr_cat_name = get_bsr_data(item)

            if bsr_value is not None:
                data["BSR"] = f"#{bsr_value}"
                data["BSR_Category"] = bsr_cat_name
            else:
                data["BSR"] = "N/A"
                data["BSR_Category"] = "N/A"
            products_data.append(data)

    if hasattr(response, "errors") and response.errors:
        logger.error("Errors received from PAAPI GetItems call:")
        for error in response.errors:
            code = getattr(error, "code", "N/A")
            message = getattr(error, "message", "N/A")
            asin_in_error = getattr(error, "asin", getattr(error, "item_id", "N/A"))
            logger.error(
                "  ASIN: %s, Code: %s, Message: %s",
                asin_in_error,
                code,
                message,
            )
            if asin_in_error != "N/A" and not any(
                p["ASIN"] == asin_in_error for p in products_data
            ):
                products_data.append(
                    {
                        "ASIN": asin_in_error,
                        "product_title": "Error Fetching",
                        "image_url": "N/A",
                        "price_original": "N/A",
                        "BSR": "N/A",
                        "BSR_Category": "N/A",
                    },
                )

    returned_asins = {p["ASIN"] for p in products_data}
    products_data.extend(
        {
            "ASIN": asin,
            "product_title": "Failed to Fetch",
            "image_url": "N/A",
            "price_original": "N/A",
            "BSR": "N/A",
            "BSR_Category": "N/A",
        }
        for asin in batch_asins
        if asin not in returned_asins
    )

    return products_data


def fetch_product_details(
    paapi_client: DefaultApi,
    item_asins: list[str],
    partner_tag_val: str,
    marketplace_val: str,
) -> list[dict[str, str]]:
    """Fetch product details for a batch of ASINs using PAAPI.

    Args:
        paapi_client: The PAAPI API client.
        item_asins: A list of up to 10 ASINs.
        partner_tag_val: The Amazon Associates partner tag.
        marketplace_val: The Amazon marketplace domain.

    Returns:
        A list of dictionaries containing product data.

    """
    if not item_asins:
        return []

    item_asins_batch = item_asins[:10]
    logger.info(
        "Fetching PAAPI details for ASIN(s): %s in marketplace: %s",
        ", ".join(item_asins_batch),
        marketplace_val,
    )

    get_items_resources = [
        GetItemsResource.ITEMINFO_TITLE,
        GetItemsResource.BROWSENODEINFO_WEBSITESALESRANK,
        GetItemsResource.BROWSENODEINFO_BROWSENODES_ANCESTOR,
        GetItemsResource.BROWSENODEINFO_BROWSENODES_SALESRANK,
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
    except (ValueError, AttributeError):
        logger.exception("Error forming GetItemsRequest")
        return []

    try:
        delay = random.uniform(1, 2)
        logger.info("Waiting for %.2f seconds before API call...", delay)
        time.sleep(delay)
        response = paapi_client.get_items(get_items_request)
        logger.info("PAAPI GetItems call successful.")
        return process_paapi_response(response, item_asins_batch)
    except ApiException:
        logger.exception("PAAPI ApiException")
        return [
            {
                "ASIN": asin,
                "Title": "API Exception",
                "BSR": "N/A",
                "BSR_Category": "N/A",
            }
            for asin in item_asins_batch
        ]
    except Exception:
        logger.exception("Unexpected error in PAAPI call: %s", traceback.format_exc())
        return [
            {
                "ASIN": asin,
                "Title": "Unexpected Exception",
                "BSR": "N/A",
                "BSR_Category": "N/A",
            }
            for asin in item_asins_batch
        ]


def find_latest_input_file(
    folder_path: Path,
) -> tuple[Path, str] | None:
    """Find the latest scraped promotions CSV file in a directory."""
    timestamp_regex = re.compile(r"scraped_promos_page_(\d{8}_\d{6})\.csv")
    latest_file: Path | None = None
    latest_datetime: datetime | None = None
    latest_timestamp_str: str | None = None

    try:
        for file_path in folder_path.iterdir():
            if file_path.is_file():
                match = timestamp_regex.match(file_path.name)
                if match:
                    current_timestamp_str = match.group(1)
                    try:
                        current_datetime = datetime.strptime(
                            current_timestamp_str,
                            "%Y%m%d_%H%M%S",
                        ).replace(tzinfo=timezone.utc)
                        if (
                            latest_datetime is None
                            or current_datetime > latest_datetime
                        ):
                            latest_datetime = current_datetime
                            latest_file = file_path
                            latest_timestamp_str = current_timestamp_str
                    except ValueError:
                        logger.warning(
                            "Filename %s has a malformed timestamp.",
                            file_path.name,
                        )
    except FileNotFoundError:
        logger.exception("Input folder not found: %s", folder_path)
        return None

    if not latest_file or not latest_timestamp_str:
        logger.warning("No matching input file found.")
        return None

    return latest_file, latest_timestamp_str


def read_input_csv(
    input_file_path: Path,
) -> tuple[list[dict[str, str]], list[str], dict[int, str | None]] | None:
    """Read the input CSV and extracts ASINs, skipping invalid rows."""
    try:
        with input_file_path.open(newline="", encoding="utf-8") as infile:
            reader = csv.DictReader(infile)
            input_fieldnames = list(reader.fieldnames or [])

            valid_rows: list[dict[str, str]] = []
            primary_asin_map: dict[int, str | None] = {}

            for row in reader:
                asin_signature = row.get("asin_signature", "").strip()

                if not asin_signature or asin_signature.upper() == "N/A":
                    continue

                primary_asin = asin_signature.split(",")[0].strip()

                # An ASIN is a 10-character alphanumeric identifier.
                if primary_asin and len(primary_asin) == 10 and primary_asin.isalnum():
                    new_index = len(valid_rows)
                    primary_asin_map[new_index] = primary_asin
                    valid_rows.append(row)
                else:
                    logger.warning(
                        "Skipping row with invalid ASIN signature: %s",
                        asin_signature,
                    )

    except FileNotFoundError:
        logger.exception("Input file not found: %s", input_file_path)
        return None
    except OSError:
        logger.exception("Could not read input CSV")
        return None
    else:
        return valid_rows, input_fieldnames, primary_asin_map


def write_output_csv(
    output_file_path: Path,
    output_rows: list[dict[str, Any]],
    fieldnames: list[str],
) -> None:
    """Write the processed data to a new CSV file."""
    try:
        with output_file_path.open("w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(
                csvfile,
                fieldnames=fieldnames,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(output_rows)
        logger.info(
            "Successfully wrote %d product(s) details to %s",
            len(output_rows),
            output_file_path,
        )
    except OSError:
        logger.exception("Could not write to CSV: %s", output_file_path)
    except Exception:
        logger.exception("Unexpected error during CSV writing")


def process_batches(
    paapi_client: DefaultApi,
    asins: list[str],
    partner_tag: str,
    marketplace: str,
) -> dict[str, Any]:
    """Process ASINs in batches and return a map of product details."""
    all_product_details_map = {}
    batch_size = 10
    for i in range(0, len(asins), batch_size):
        batch_asins = asins[i : i + batch_size]
        logger.info(
            "Processing batch %d of %d for %d ASINs.",
            i // batch_size + 1,
            (len(asins) + batch_size - 1) // batch_size,
            len(batch_asins),
        )
        fetched_details = fetch_product_details(
            paapi_client,
            batch_asins,
            partner_tag,
            marketplace,
        )
        for detail in fetched_details:
            all_product_details_map[detail["ASIN"]] = detail
    return all_product_details_map


def main() -> None:
    """Run the BSR fetching and processing."""
    load_dotenv()
    access_key = os.getenv("PAAPI_ACCESS_KEY")
    secret_key = os.getenv("PAAPI_SECRET_KEY")
    partner_tag = os.getenv("PAAPI_PARTNER_TAG")
    host = os.getenv("PAAPI_HOST", "webservices.amazon.com")
    region = os.getenv("PAAPI_REGION", "us-east-1")
    marketplace = os.getenv("PAAPI_MARKETPLACE_SITE", "www.amazon.com")

    if not (access_key and secret_key and partner_tag and host and region and marketplace):
        logger.error("PAAPI credentials/settings missing in .env file.")
        return

    script_dir = Path(__file__).parent
    output_folder = script_dir / "PAAPI_PRODUCT_DETAILS_OUTPUT"
    output_folder.mkdir(exist_ok=True)

    # Hardcoded input file
    input_filename = "deduplicated_20250727_105612.csv"
    input_file_path = script_dir / input_filename

    # Extract timestamp from filename for the output file
    # This assumes the timestamp is always in the format YYYYMMDD_HHMMSS
    timestamp_match = re.search(r"(\d{8}_\d{6})", input_filename)
    if not timestamp_match:
        logger.error("Could not extract timestamp from filename: %s", input_filename)
        return
    input_file_timestamp = timestamp_match.group(1)

    logger.info("Processing hardcoded input file: %s", input_file_path)

    csv_data = read_input_csv(input_file_path)
    if not csv_data:
        return
    input_rows, input_fieldnames, primary_asin_map = csv_data
    asins_to_lookup = {asin for asin in primary_asin_map.values() if asin}

    if not asins_to_lookup:
        logger.info("No ASINs found to look up in the input CSV.")
        return

    paapi_client = setup_paapi_client(access_key, secret_key, host, region)
    if not paapi_client:
        return

    all_product_details_map = process_batches(
        paapi_client,
        list(asins_to_lookup),
        partner_tag,
        marketplace,
    )

    output_rows = []
    skipped_rows_count = 0
    for i, original_row in enumerate(input_rows):
        primary_asin = primary_asin_map.get(i)
        
        price_original = "N/A"
        product_detail = {}

        if primary_asin and primary_asin in all_product_details_map:
            product_detail = all_product_details_map[primary_asin]
            price_original = product_detail.get("price_original", "N/A")
        
        # --- MODIFICATION: Validate price and skip row if invalid ---
        is_price_valid = False
        # The price can be a float from the API, or our default string "N/A"
        if price_original != "N/A":
            try:
                # This check works correctly for numbers (e.g., 29.99) and numeric strings
                if float(price_original) > 0:
                    is_price_valid = True
            except (ValueError, TypeError):
                is_price_valid = False
        
        if not is_price_valid:
            logger.warning(
                "Skipping ASIN %s due to invalid or N/A price: '%s'",
                primary_asin,
                price_original
            )
            skipped_rows_count += 1
            continue  # Skip to the next iteration
        # --- END MODIFICATION ---
            
        row_to_output = original_row.copy()
        bsr_value = ""
        product_title = ""
        image_url = ""

        bsr_string = product_detail.get("BSR", "N/A")
        if isinstance(bsr_string, str) and bsr_string.startswith("#"):
            try:
                bsr_value = str(int(bsr_string[1:]))
            except ValueError:
                bsr_value = ""
        
        product_title = product_detail.get("product_title", "")
        image_url = product_detail.get("image_url", "")
        
        row_to_output["BSR"] = bsr_value
        row_to_output["product_title"] = product_title
        row_to_output["image_url"] = image_url
        row_to_output["price_original"] = str(price_original) # Ensure price is a string for CSV
        output_rows.append(row_to_output)

    if skipped_rows_count > 0:
        logger.info("Skipped a total of %d rows due to invalid price.", skipped_rows_count)

    output_fieldnames = [
        *input_fieldnames,
        "BSR",
        "product_title",
        "image_url",
        "price_original",
    ]
    output_csv_filename = (
        output_folder / f"scraped_promos_page_bsr_{input_file_timestamp}.csv"
    )
    write_output_csv(output_csv_filename, output_rows, output_fieldnames)


if __name__ == "__main__":
    main()