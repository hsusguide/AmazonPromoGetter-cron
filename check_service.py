# check_service.py
import boto3
import botocore

print(f"boto3 version: {boto3.__version__}")
print(f"botocore version: {botocore.__version__}")

session = boto3.Session()
available_services = session.get_available_services()

if 'paapi5' in available_services:
    print("'paapi5' IS available in this boto3 session.")
else:
    print("'paapi5' IS NOT available in this boto3 session.")
    # print("\nFull list of available services:") # Optional: uncomment to see all
    # print(available_services)