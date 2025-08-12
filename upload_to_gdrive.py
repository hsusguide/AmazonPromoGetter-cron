#!/usr/bin/env python3
import os
from pathlib import Path
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from typing import Optional
import sys
import argparse

# Load .env variables at the very top level for general script access.
# This helps ensure they are available before any os.getenv() calls.
load_dotenv()

def upload_file_to_google_drive(file_path: Path, folder_id: str) -> Optional[str]:
    """
    Uploads a file to a specific Google Drive folder using a service account.

    Args:
        file_path (Path): The path to the local file to upload.
        folder_id (str): The ID of the Google Drive folder to upload to.

    Returns:
        Optional[str]: The webViewLink (URL) of the uploaded file if successful, else None.
    """
    # No need for load_dotenv() here anymore as it's called globally.

    # --- Google Drive API Configuration ---
    # Path to your service account key file
    SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_KEY_FILE")
    SCOPES = ['https://www.googleapis.com/auth/drive.file'] # Allows access to files created/opened by the app

    if not SERVICE_ACCOUNT_FILE:
        print("Error: GOOGLE_SERVICE_ACCOUNT_KEY_FILE not set in .env")
        return None

    # Ensure the service account key file actually exists
    if not Path(SERVICE_ACCOUNT_FILE).is_file():
        print(f"Error: Service account key file not found at {SERVICE_ACCOUNT_FILE}")
        return None

    if not file_path.is_file():
        print(f"Error: File to upload not found at {file_path}")
        return None

    try:
        # Authenticate using the service account
        creds = service_account.Credentials.from_service_account_file(
            SERVICE_ACCOUNT_FILE, scopes=SCOPES
        )

        # Build the Drive service
        service = build('drive', 'v3', credentials=creds)

        # File metadata (name, parent folder)
        file_metadata = {
            'name': file_path.name,
            'parents': [folder_id]
        }

        # Media object for upload
        # Assuming video/mp4 as per previous discussions for the video file.
        # If you upload other types, adjust mimetype accordingly.
        media = MediaFileUpload(str(file_path), mimetype='video/mp4', resumable=True)

        # Upload the file
        print(f"Uploading '{file_path.name}' to Google Drive folder '{folder_id}'...")
        request = service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id, webViewLink'
        )
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"Uploaded {int(status.progress() * 100)}%")

        if response.get('id'):
            print(f"Successfully uploaded file. File ID: {response.get('id')}")
            print(f"View Link: {response.get('webViewLink')}")
            return response.get('webViewLink')
        else:
            print("Error: No file ID received in response.")
            return None

    except HttpError as error:
        print(f"An HTTP error occurred: {error}")
        return None
    except Exception as e:
        print(f"An unexpected error occurred during Google Drive upload: {e}")
        return None

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Upload a specified file to a Google Drive folder using service account credentials."
    )
    parser.add_argument(
        "file_to_upload",
        type=Path,
        help="Path to the file you want to upload (e.g., /path/to/your/video.mp4)"
    )
    parser.add_argument(
        "--folder-id",
        type=str,
        # Default to environment variable; can be overridden by command line arg
        default=os.getenv("GOOGLE_DRIVE_FOLDER_ID"),
        help="The ID of the Google Drive folder to upload to. Overrides GOOGLE_DRIVE_FOLDER_ID from .env if provided."
    )

    args = parser.parse_args()

    # --- Debugging Prints ---
    print(f"Current working directory: {os.getcwd()}")
    print(f".env file exists: {Path('.env').is_file()}")
    # This print will now reflect the value after load_dotenv() at the very top.
    print(f"Value of GOOGLE_DRIVE_FOLDER_ID from os.getenv: '{os.getenv('GOOGLE_DRIVE_FOLDER_ID')}'")
    # --- End Debugging Prints ---

    # Get folder ID, prioritizing command line argument over .env
    target_folder_id = args.folder_id

    if not target_folder_id:
        print("Error: Google Drive Folder ID is required. Please set GOOGLE_DRIVE_FOLDER_ID in .env or use --folder-id argument.")
        sys.exit(1)

    print(f"Attempting to upload {args.file_to_upload} to Google Drive...")
    uploaded_link = upload_file_to_google_drive(args.file_to_upload, target_folder_id)

    if uploaded_link:
        print(f"\nUpload successful! Link: {uploaded_link}")
    else:
        print("\nUpload failed.")