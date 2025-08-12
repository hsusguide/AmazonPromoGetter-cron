#!/usr/bin/env python3
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from typing import Any

from paapi5_python_sdk.api.default_api import DefaultApi
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException

# Load environment variables from .env
env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=env_path)

# PA-API credentials and settings
ACCESS_KEY  = os.getenv("PAAPI_ACCESS_KEY")
SECRET_KEY  = os.getenv("PAAPI_SECRET_KEY")
PARTNER_TAG = os.getenv("PAAPI_PARTNER_TAG")
HOST        = os.getenv("PAAPI_HOST", "webservices.amazon.com")
REGION      = os.getenv("PAAPI_REGION", "us-east-1")
MARKETPLACE = os.getenv("PAAPI_MARKETPLACE_DOMAIN", "www.amazon.com")

if not (ACCESS_KEY and SECRET_KEY and PARTNER_TAG):
    print("⚠️  Missing PAAPI_* credentials in .env")
    sys.exit(1)

def get_rating_and_review_count(asin: str):
    # Instantiate PA-API client with credentials
    api = DefaultApi(
        access_key=ACCESS_KEY,
        secret_key=SECRET_KEY,
        host=HOST,
        region=REGION,
    )

    # Build the GetItems request
    req = GetItemsRequest(
        partner_tag  = PARTNER_TAG,
        partner_type = PartnerType.ASSOCIATES,
        marketplace  = MARKETPLACE,
        item_ids     = [asin],
        resources    = [
            "CustomerReviews.Count",
            "CustomerReviews.StarRating",
        ],
    )

    try:
        resp: Any = api.get_items(req)
    except ApiException as e:
        print(f"PA-API call failed ({e.status}): {e.body}")
        return None, None

    # Handle missing items_result or errors
    if not hasattr(resp, "items_result") or resp.items_result is None:
        errors = getattr(resp, "errors", None)
        if errors:
            print("PA-API returned errors:", errors)
        else:
            print("PA-API returned no items_result. Full response:", resp)
        return None, None

    # Extract the first item's customer reviews
    items = resp.items_result.items or []
    if not items:
        print("No items found for ASIN", asin)
        return None, None

    cr = items[0].customer_reviews
    return cr.star_rating, cr.count

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <ASIN>")
        sys.exit(1)

    asin = sys.argv[1]
    star, count = get_rating_and_review_count(asin)
    if star is not None:
        print(f"⭐ Star Rating: {star}\n📝 Review Count: {count}")
    else:
        print(f"Failed to retrieve data for ASIN {asin}")
