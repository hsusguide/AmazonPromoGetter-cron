# inspect_botocore_path.py
import botocore
import os
import json # For parsing the service definition file

print(f"--- Inspecting Botocore Installation ---")
print(f"Botocore version: {botocore.__version__}")
botocore_init_file = botocore.__file__
print(f"Botocore __init__.py location: {botocore_init_file}")

# The 'data' directory is usually a sibling to the botocore module directory
# or directly inside it. For a standard site-packages install, it's usually botocore_package_dir/data
botocore_package_dir = os.path.dirname(botocore_init_file)
data_path = os.path.join(botocore_package_dir, 'data')
print(f"Expected botocore data path: {data_path}")

if not os.path.isdir(data_path):
    print(f"ERROR: Botocore data path does not exist or is not a directory: {data_path}")
else:
    print(f"Botocore data path exists: True")
    
    # Check for the paapi5 service definition directory
    paapi5_service_dir = os.path.join(data_path, 'paapi5')
    print(f"\n--- Checking for PAAPI5 Service Definition ---")
    print(f"Attempting to find PAAPI5 service directory at: {paapi5_service_dir}")
    if os.path.isdir(paapi5_service_dir):
        print(f"PAAPI5 service directory FOUND.")
        
        # List contents to see available API versions (directories like '2019-10-01')
        print(f"Contents of '{paapi5_service_dir}': {os.listdir(paapi5_service_dir)}")
        
        # Specifically check for a common API version definition file
        # The API version '2019-10-01' is typical for PAAPIv5.
        # Botocore structure is usually data/<service_name>/<api_version>/service-2.json
        api_version_dir_to_check = '2019-10-01' # This is a common one for PAAPIv5
        paapi5_api_version_path = os.path.join(paapi5_service_dir, api_version_dir_to_check)
        print(f"Checking for API version directory: {paapi5_api_version_path}")

        if os.path.isdir(paapi5_api_version_path):
            print(f"API version directory '{api_version_dir_to_check}' FOUND.")
            service_definition_file = os.path.join(paapi5_api_version_path, 'service-2.json')
            print(f"Checking for PAAPI5 service definition file: {service_definition_file}")
            if os.path.exists(service_definition_file):
                print("SUCCESS: PAAPI5 service definition file (service-2.json) FOUND.")
                try:
                    with open(service_definition_file, 'r') as f:
                        service_data = json.load(f)
                    # Check a key metadata field
                    service_id = service_data.get("metadata", {}).get("serviceIdentifier")
                    if service_id == "PAAPI": # For paapi5, the identifier in service-2.json is "PAAPI"
                        print(f"Service definition file metadata 'serviceIdentifier' is '{service_id}', which is correct for PAAPI5.")
                    else:
                        print(f"WARNING: Service definition 'serviceIdentifier' is '{service_id}', expected 'PAAPI'.")
                except Exception as e:
                    print(f"Could not read or parse service definition file '{service_definition_file}': {e}")
            else:
                print(f"ERROR: PAAPI5 service definition file (service-2.json) NOT FOUND in API version directory '{api_version_dir_to_check}'.")
        else:
            print(f"ERROR: API version directory '{api_version_dir_to_check}' NOT FOUND for PAAPI5. Check listed contents above if other API versions exist.")
    else:
        print(f"ERROR: PAAPI5 service directory NOT FOUND in botocore data path '{data_path}'.")

print("\n--- Checking for AWS Environment Variables ---")
for var in ['AWS_DATA_PATH', 'AWS_CONFIG_FILE', 'AWS_SHARED_CREDENTIALS_FILE']:
    value = os.getenv(var)
    if value:
        print(f"Environment variable '{var}' is SET: {value}")
    else:
        print(f"Environment variable '{var}' is NOT SET.")

print("\n--- End of Inspection ---")