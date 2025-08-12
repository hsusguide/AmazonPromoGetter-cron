# check_env.py
import os
from dotenv import load_dotenv

# Try to load the .env file
load_dotenv()

# Print the value of the access key variable
access_key = os.getenv("PAAPI_ACCESS_KEY")
print(f"PAAPI_ACCESS_KEY = {access_key}")