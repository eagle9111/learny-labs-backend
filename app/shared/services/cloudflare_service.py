import io
import uuid
import boto3
import urllib.parse
import logging
from botocore.config import Config
from fastapi import UploadFile
from PIL import Image
from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

def get_r2_client():
    """
    Initializes and returns the boto3 client for Cloudflare R2.
    """
    if not settings.CLOUDFLARE_ACCOUNT_ID:
        logger.warning("[CloudflareService] CLOUDFLARE_ACCOUNT_ID is not configured.")
        return None
    return boto3.client(
        service_name="s3",
        endpoint_url=f"https://{settings.CLOUDFLARE_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.CLOUDFLARE_R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.CLOUDFLARE_R2_SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 0}
        )
    )

def upload_file_to_r2(file: UploadFile, folder_name: str, prefix: str | None = None) -> dict:
    """
    Uploads a file to Cloudflare R2 bucket.
    If the file is an image, compresses it to WebP format to optimize storage and transfer.
    Files are stored in a clean categorized folder structure.
    """
    r2_client = get_r2_client()
    if not r2_client:
        raise ValueError("[CloudflareService] Cloudflare R2 client is not configured/available.")

    content_type = file.content_type or ""
    filename = file.filename or "unnamed_file"

    # Identify target subfolder
    if content_type.startswith("image/"):
        subfolder = "images"
    elif content_type.startswith("audio/"):
        subfolder = "audio"
    elif content_type.startswith("video/"):
        subfolder = "video"
    else:
        subfolder = "documents"

    # Optimization: Compress images to WebP
    optimize_formats = ["image/jpeg", "image/jpg", "image/png", "image/webp"]
    
    file_data = file.file
    size_bytes = 0

    if content_type in optimize_formats:
        try:
            logger.info(f"[CloudflareService] Optimizing image upload for {filename} ({content_type})")
            img = Image.open(file.file)
            
            # Compress and convert to WEBP
            webp_io = io.BytesIO()
            # WEBP supports transparency, so we don't need to force RGB conversion.
            # quality=80 provides excellent compression with visually lossless results.
            img.save(webp_io, format="WEBP", quality=80, optimize=True)
            webp_io.seek(0)
            
            # Update variables to use the optimized WebP image
            file_data = webp_io
            content_type = "image/webp"
            
            # Change filename extension to .webp
            base_name = filename.rsplit(".", 1)[0]
            filename = f"{base_name}.webp"
            
            # Calculate optimized size
            webp_io.seek(0, 2)
            size_bytes = webp_io.tell()
            webp_io.seek(0)
            logger.info(f"[CloudflareService] Image optimized successfully. New size: {size_bytes} bytes")
        except Exception as img_err:
            logger.error(f"[CloudflareService] Failed to optimize image, falling back to original upload: {img_err}")
            # Fallback to original
            file.file.seek(0)
            file_data = file.file
            # Get size of original file
            file.file.seek(0, 2)
            size_bytes = file.file.tell()
            file.file.seek(0)
    else:
        # For non-image files, calculate size of the stream
        file.file.seek(0, 2)
        size_bytes = file.file.tell()
        file.file.seek(0)

    # Generate unique filename to avoid collision
    unique_id = uuid.uuid4().hex
    if prefix is not None:
        object_key = f"{prefix}/{folder_name}/{subfolder}/{unique_id}_{filename}" if prefix else f"{folder_name}/{subfolder}/{unique_id}_{filename}"
    elif folder_name in ["logos", "avatars", "organizations", "organization_logos"]:
        object_key = f"organizations/logos/{unique_id}_{filename}"
    else:
        object_key = f"learny_labs_sessions/{folder_name}/{subfolder}/{unique_id}_{filename}"

    # Upload to R2 S3 bucket
    try:
        r2_client.upload_fileobj(
            file_data,
            Bucket=settings.CLOUDFLARE_R2_BUCKET_NAME,
            Key=object_key,
            ExtraArgs={"ContentType": content_type}
        )
    except Exception as e:
        logger.error(f"[CloudflareService] Failed to upload object to R2: {e}")
        raise e

    # Generate secure/public URL using custom domain or R2 fallback
    public_url_base = settings.CLOUDFLARE_R2_PUBLIC_URL.rstrip("/")
    secure_url = f"{public_url_base}/{object_key}"

    return {
        "secure_url": secure_url,
        "bytes": size_bytes,
        "filename": filename
    }

def delete_file_from_r2(secure_url: str) -> None:
    """
    Deletes a file from Cloudflare R2 bucket given its secure_url.
    """
    r2_client = get_r2_client()
    if not r2_client:
        logger.warning("[CloudflareService] R2 client not initialized. Cannot delete file.")
        return

    try:
        # Extract the object key relative to the bucket root
        public_url_base = settings.CLOUDFLARE_R2_PUBLIC_URL.rstrip("/")
        if secure_url.startswith(public_url_base):
            object_key = secure_url[len(public_url_base):].lstrip("/")
        else:
            parsed = urllib.parse.urlparse(secure_url)
            object_key = parsed.path.lstrip("/")
        
        # URL decode the key in case it was encoded
        object_key = urllib.parse.unquote(object_key)
        
        logger.info(f"[CloudflareService] Deleting object from R2: {object_key}")
        r2_client.delete_object(
            Bucket=settings.CLOUDFLARE_R2_BUCKET_NAME,
            Key=object_key
        )
    except Exception as e:
        logger.error(f"[CloudflareService] Failed to delete object from R2: {e}")
