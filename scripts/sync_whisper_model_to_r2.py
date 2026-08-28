import os
import sys
import logging
import httpx
import boto3
from botocore.config import Config
from dotenv import load_dotenv

# Load environment from .env file
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("sync_whisper_r2")

HF_REPO = "onnx-community/whisper-tiny"
HF_BASE_URL = f"https://huggingface.co/{HF_REPO}/resolve/main"

# Core files needed for in-browser Transformers.js Whisper execution
FILES_TO_SYNC = [
    ("config.json", "application/json"),
    ("generation_config.json", "application/json"),
    ("preprocessor_config.json", "application/json"),
    ("tokenizer.json", "application/json"),
    ("tokenizer_config.json", "application/json"),
    ("special_tokens_map.json", "application/json"),
    ("onnx/encoder_model_quantized.onnx", "application/octet-stream"),
    ("onnx/decoder_model_merged_quantized.onnx", "application/octet-stream"),
]

def get_r2_client():
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    access_key = os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")

    if not all([account_id, access_key, secret_key]):
        logger.error("Missing Cloudflare R2 credentials in .env file (CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_R2_ACCESS_KEY_ID, CLOUDFLARE_R2_SECRET_ACCESS_KEY)")
        return None

    return boto3.client(
        service_name="s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 3}
        )
    )

def sync_whisper_model():
    bucket_name = os.getenv("CLOUDFLARE_R2_BUCKET_NAME")
    public_url = os.getenv("CLOUDFLARE_R2_PUBLIC_URL", "").rstrip("/")
    if not bucket_name:
        logger.error("CLOUDFLARE_R2_BUCKET_NAME is not set in .env")
        return

    r2 = get_r2_client()
    if not r2:
        return

    logger.info(f"Starting Whisper-tiny ONNX sync from HuggingFace to R2 bucket: '{bucket_name}'...")
    total_synced = 0

    with httpx.Client(timeout=120.0, follow_redirects=True) as http_client:
        for relative_path, content_type in FILES_TO_SYNC:
            download_url = f"{HF_BASE_URL}/{relative_path}"
            r2_key = f"models/whisper-tiny/{relative_path}"

            logger.info(f"⬇️ Downloading: {relative_path} from {download_url}...")
            resp = http_client.get(download_url)
            if resp.status_code != 200:
                logger.warning(f"❌ Failed to download {relative_path} (HTTP {resp.status_code}): {resp.text[:150]}")
                continue

            data = resp.content
            size_mb = len(data) / (1024 * 1024)
            logger.info(f"⬆️ Uploading to R2: {r2_key} ({size_mb:.2f} MB)...")

            r2.put_object(
                Bucket=bucket_name,
                Key=r2_key,
                Body=data,
                ContentType=content_type,
                CacheControl="public, max-age=31536000, immutable",
            )
            total_synced += 1
            logger.info(f"✅ Successfully synced {r2_key}")

    logger.info(f"\n🎉 Successfully synced {total_synced}/{len(FILES_TO_SYNC)} files to Cloudflare R2!")
    if public_url:
        logger.info(f"Base Model URL: {public_url}/models/whisper-tiny/")

if __name__ == "__main__":
    sync_whisper_model()
