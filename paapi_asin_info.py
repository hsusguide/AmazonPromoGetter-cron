import os
import json
from dotenv import load_dotenv
from paapi5_python_sdk.api.default_api import DefaultApi
from paapi5_python_sdk.models.get_items_request import GetItemsRequest
from paapi5_python_sdk.models.get_items_resource import GetItemsResource
from paapi5_python_sdk.models.partner_type import PartnerType
from paapi5_python_sdk.rest import ApiException

def get_all_product_info(access_key, secret_key, partner_tag, host, region, asin):
    """
    Retrieves all available product information for a given ASIN.
    """
    api_client = DefaultApi(
        access_key=access_key, secret_key=secret_key, host=host, region=region
    )

    # === STEP 1: EXPAND THE RESOURCES LIST ===
    # Include all possible resources to get the most complete data.
    resources = [
        GetItemsResource.BROWSENODEINFO_BROWSENODES,
        GetItemsResource.BROWSENODEINFO_BROWSENODES_ANCESTOR,
        GetItemsResource.BROWSENODEINFO_BROWSENODES_SALESRANK,
        GetItemsResource.CUSTOMERREVIEWS_COUNT,
        GetItemsResource.CUSTOMERREVIEWS_STARRATING,
        GetItemsResource.IMAGES_PRIMARY_LARGE,
        GetItemsResource.IMAGES_VARIANTS_LARGE,
        GetItemsResource.ITEMINFO_BYLINEINFO,
        GetItemsResource.ITEMINFO_CONTENTINFO,
        GetItemsResource.ITEMINFO_EXTERNALIDS,
        GetItemsResource.ITEMINFO_FEATURES,
        GetItemsResource.ITEMINFO_MANUFACTUREINFO,
        GetItemsResource.ITEMINFO_PRODUCTINFO,
        GetItemsResource.ITEMINFO_TECHNICALINFO,
        GetItemsResource.ITEMINFO_TITLE,
        GetItemsResource.OFFERS_LISTINGS_AVAILABILITY_MAXORDERQUANTITY,
        GetItemsResource.OFFERS_LISTINGS_CONDITION,
        GetItemsResource.OFFERS_LISTINGS_DELIVERYINFO_ISAMAZONFULFILLED,
        GetItemsResource.OFFERS_LISTINGS_PRICE,
        GetItemsResource.OFFERS_SUMMARIES_LOWESTPRICE,
        GetItemsResource.OFFERS_SUMMARIES_OFFERCOUNT,
        GetItemsResource.PARENTASIN,
    ]

    get_items_request = GetItemsRequest(
        partner_tag=partner_tag,
        partner_type=PartnerType.ASSOCIATES,
        item_ids=[asin],
        resources=resources,
    )

    try:
        api_response = api_client.get_items(get_items_request)

        if api_response.errors:
            print("API Errors:")
            for error in api_response.errors:
                print(f"- {error.message}")
            return None

        if api_response.items_result and api_response.items_result.items:
            # Return the entire item object
            return api_response.items_result.items[0]
        
        return None

    except ApiException as exception:
        print(f"Error calling PA-API: {exception}")
        return None

if __name__ == "__main__":
    dotenv_path = os.path.join(os.path.dirname(__file__), '.env')
    load_dotenv(dotenv_path=dotenv_path)

    paapi_access_key = os.getenv("PAAPI_ACCESS_KEY")
    paapi_secret_key = os.getenv("PAAPI_SECRET_KEY")
    paapi_partner_tag = os.getenv("PAAPI_PARTNER_TAG")
    paapi_host = os.getenv("PAAPI_HOST", "webservices.amazon.com")
    paapi_region = os.getenv("PAAPI_REGION", "us-east-1")

    if not all([paapi_access_key, paapi_secret_key, paapi_partner_tag]):
        print("Error: Missing required PA-API credentials in the .env file.")
    else:
        asin_input = input("Please enter the product ASIN: ").strip().upper()

        if asin_input:
            # The function now returns the full item object
            item_data = get_all_product_info(
                access_key=paapi_access_key,
                secret_key=paapi_secret_key,
                partner_tag=paapi_partner_tag,
                host=paapi_host,
                region=paapi_region,
                asin=asin_input
            )

            if item_data:
                print(f"\nFull Product Information for ASIN: {asin_input}")
                # === STEP 2: PRETTY-PRINT THE RESULT ===
                # Convert the object to a dictionary and print as formatted JSON
                item_dict = item_data.to_dict()
                print(json.dumps(item_dict, indent=4))
            else:
                print(f"\nCould not retrieve information for ASIN: {asin_input}")
        else:
            print("No ASIN provided.")