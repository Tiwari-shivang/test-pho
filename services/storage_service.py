import os
import json
import base64
import tempfile
from fastapi import UploadFile
from google.cloud import storage
from datetime import timedelta
from google.oauth2 import service_account

gcs_json_b64 = os.getenv("GCS_CREDENTIALS_B64")
if not gcs_json_b64:
    raise ValueError("Missing GCS_CREDENTIALS_B64 environment variable")

decoded_json = base64.b64decode(gcs_json_b64)

with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as temp_file:
    temp_file.write(decoded_json)
    temp_file_path = temp_file.name

credentials = service_account.Credentials.from_service_account_file(temp_file_path)
storage_client = storage.Client(credentials=credentials)

BUCKET_NAME = os.getenv("GCS_BUCKET")
if not BUCKET_NAME:
    raise ValueError("Missing GCS_BUCKET environment variable")

# Upload function
def upload_to_gcs(file: UploadFile, file_name: str) -> bool:
    bucket = storage_client.bucket(BUCKET_NAME)
    blob = bucket.blob(file_name)
    blob.upload_from_file(file.file, content_type=file.content_type)
    return True

# Signed URL generation function
def generate_signed_url(blob_name: str, expiration_minutes: int = 15) -> str | None:
    try:
        bucket = storage_client.bucket(BUCKET_NAME)
        blob = bucket.blob(blob_name)

        return blob.generate_signed_url(
            version="v4",
            expiration=timedelta(minutes=expiration_minutes),
            method="GET",
            credentials=credentials
        )
    except Exception as e:
        print(f"Error generating signed URL: {e}")
        return None
