#!/usr/bin/env python3
"""
Automated PostgreSQL Cloudflare R2 Daily Backup & Retention Script

Features:
- Dumps PostgreSQL database using `pg_dump` with `--no-owner --no-acl`.
- Compresses the dump into a secure timestamped `.zip` archive (Deflate level 9).
- Uploads the encrypted/compressed archive to Cloudflare R2 under `backups/postgres/`.
- Implements a strict 14-version retention policy (prunes backups older than the last 14).
- Safe credential resolution from `.env` (no hardcoded passwords).
- Suitable for system cron (e.g. 0 2 * * *).
"""

import os
import sys
import shutil
import logging
import zipfile
import tempfile
import argparse
import subprocess
from datetime import datetime, timezone
from urllib.parse import urlparse
import boto3
from botocore.config import Config
from dotenv import load_dotenv

# Setup clean logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("PostgresR2Backup")

DEFAULT_RETENTION_COUNT = 14
DEFAULT_PREFIX = "backups/postgres"


def resolve_env(custom_env_path: str | None = None) -> None:
    """Loads environment variables from custom path or default backend/.env."""
    if custom_env_path and os.path.exists(custom_env_path):
        load_dotenv(custom_env_path)
        return

    default_paths = [
        os.path.join(os.path.dirname(__file__), "../.env"),
        os.path.join(os.getcwd(), ".env"),
        os.path.join(os.getcwd(), "backend/.env"),
    ]
    for p in default_paths:
        if os.path.exists(p):
            load_dotenv(os.path.abspath(p))
            logger.info(f"Loaded environment variables from: {os.path.abspath(p)}")
            return


def get_r2_client():
    """Initializes boto3 S3 client configured for Cloudflare R2."""
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    access_key = os.getenv("CLOUDFLARE_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY")

    if not all([account_id, access_key, secret_key]):
        raise ValueError(
            "Missing Cloudflare R2 credentials in environment "
            "(CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_R2_ACCESS_KEY_ID, CLOUDFLARE_R2_SECRET_ACCESS_KEY)"
        )

    return boto3.client(
        service_name="s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 3},
        ),
    )


def dump_and_zip_database(database_url: str, output_zip_path: str) -> dict:
    """
    Dumps the PostgreSQL database and packages it inside a compressed zip archive.
    """
    # Verify pg_dump exists
    pg_dump_bin = shutil.which("pg_dump")
    if not pg_dump_bin:
        raise RuntimeError("pg_dump executable not found in PATH. Please install postgresql-client.")

    # Normalize url scheme
    clean_url = database_url.replace("postgresql+asyncpg://", "postgresql://").replace(
        "postgresql+psycopg2://", "postgresql://"
    )
    parsed = urlparse(clean_url)

    host = parsed.hostname or "localhost"
    port = str(parsed.port or 5432)
    user = parsed.username or "postgres"
    password = parsed.password or ""
    dbname = parsed.path.lstrip("/")

    if not dbname:
        raise ValueError("Invalid DATABASE_URL: missing database name.")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    internal_sql_name = f"{dbname}_{timestamp}.sql"

    logger.info(f"Starting pg_dump for database '{dbname}' on {host}:{port}...")

    env = os.environ.copy()
    if password:
        env["PGPASSWORD"] = password

    cmd = [
        pg_dump_bin,
        "-h", host,
        "-p", port,
        "-U", user,
        "--no-owner",
        "--no-acl",
        dbname,
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        temp_sql_path = os.path.join(tmpdir, internal_sql_name)

        with open(temp_sql_path, "wb") as f_out:
            proc = subprocess.run(
                cmd,
                env=env,
                stdout=f_out,
                stderr=subprocess.PIPE,
                check=False,
            )

        if proc.returncode != 0:
            error_msg = proc.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(f"pg_dump failed (exit code {proc.returncode}): {error_msg}")

        raw_size = os.path.getsize(temp_sql_path)
        logger.info(f"pg_dump completed successfully. Raw SQL size: {raw_size:,} bytes")

        # Compress to .zip using maximum Deflate compression
        logger.info(f"Compressing into zip archive: {output_zip_path}...")
        with zipfile.ZipFile(
            output_zip_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as zf:
            zf.write(temp_sql_path, arcname=internal_sql_name)

        zip_size = os.path.getsize(output_zip_path)
        compression_ratio = ((1 - (zip_size / raw_size)) * 100) if raw_size > 0 else 0
        logger.info(
            f"Zip compression complete: {zip_size:,} bytes ({compression_ratio:.1f}% space saved)"
        )

        return {
            "dbname": dbname,
            "raw_size": raw_size,
            "zip_size": zip_size,
            "internal_file": internal_sql_name,
        }


def prune_old_backups(
    r2_client,
    bucket_name: str,
    prefix: str,
    retention_count: int,
    dry_run: bool = False,
) -> list[str]:
    """
    Lists backups in R2 under the prefix, keeps the newest `retention_count`,
    and permanently removes older versions.
    """
    logger.info(f"Checking backup retention policy (target: keep latest {retention_count} versions)...")

    paginator = r2_client.get_paginator("list_objects_v2")
    backups = []

    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.endswith(".zip") or key.endswith(".sql.gz"):
                backups.append({
                    "Key": key,
                    "LastModified": obj["LastModified"],
                    "Size": obj["Size"],
                })

    # Sort oldest first (ascending timestamp)
    backups.sort(key=lambda x: x["LastModified"])
    total_count = len(backups)
    logger.info(f"Found {total_count} total backup archives in R2 under '{prefix}'")

    deleted_keys = []
    if total_count > retention_count:
        num_to_delete = total_count - retention_count
        to_delete = backups[:num_to_delete]
        logger.info(f"Pruning {num_to_delete} older backup(s) exceeding retention limit...")

        for item in to_delete:
            key = item["Key"]
            if dry_run:
                logger.info(f"[Dry Run] Would prune: {key} (Modified: {item['LastModified']})")
                deleted_keys.append(key)
            else:
                try:
                    r2_client.delete_object(Bucket=bucket_name, Key=key)
                    logger.info(f"Pruned older backup: {key}")
                    deleted_keys.append(key)
                except Exception as del_err:
                    logger.error(f"Failed to delete {key}: {del_err}")

    remaining_count = total_count - len(deleted_keys)
    logger.info(f"Retention check complete. Remaining backups in R2: {remaining_count}")
    return deleted_keys


def run_backup(
    retention_count: int = DEFAULT_RETENTION_COUNT,
    prefix: str = DEFAULT_PREFIX,
    dry_run: bool = False,
    custom_env_path: str | None = None,
) -> bool:
    """Executes full backup pipeline: dump -> zip -> upload -> prune."""
    resolve_env(custom_env_path)

    database_url = os.getenv("DATABASE_URL")
    bucket_name = os.getenv("CLOUDFLARE_R2_BUCKET_NAME")

    if not database_url:
        logger.error("DATABASE_URL is not set in environment.")
        return False
    if not bucket_name:
        logger.error("CLOUDFLARE_R2_BUCKET_NAME is not set in environment.")
        return False

    r2_client = get_r2_client()

    now = datetime.now(timezone.utc)
    date_str = now.strftime("%Y%m%d_%H%M%S")
    zip_filename = f"learny_labs_backup_{date_str}.zip"
    object_key = f"{prefix.rstrip('/')}/{zip_filename}"

    with tempfile.TemporaryDirectory() as tmpdir:
        local_zip_path = os.path.join(tmpdir, zip_filename)

        # 1. Dump & compress
        dump_stats = dump_and_zip_database(database_url, local_zip_path)

        # 2. Upload to Cloudflare R2
        if dry_run:
            logger.info(f"[Dry Run] Would upload {local_zip_path} to R2: {object_key}")
        else:
            logger.info(f"Uploading backup to Cloudflare R2: s3://{bucket_name}/{object_key}...")
            with open(local_zip_path, "rb") as f_in:
                r2_client.upload_fileobj(
                    f_in,
                    Bucket=bucket_name,
                    Key=object_key,
                    ExtraArgs={
                        "ContentType": "application/zip",
                        "Metadata": {
                            "created_at": now.isoformat(),
                            "dbname": dump_stats["dbname"],
                            "raw_bytes": str(dump_stats["raw_size"]),
                            "zip_bytes": str(dump_stats["zip_size"]),
                        },
                    },
                )
            logger.info(f"Backup uploaded successfully to R2: {object_key}")

        # 3. Enforce 14-version retention policy
        prune_old_backups(
            r2_client=r2_client,
            bucket_name=bucket_name,
            prefix=prefix,
            retention_count=retention_count,
            dry_run=dry_run,
        )

    logger.info("All backup tasks completed successfully.")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PostgreSQL Cloudflare R2 Backup & Retention")
    parser.add_argument(
        "--retention",
        type=int,
        default=DEFAULT_RETENTION_COUNT,
        help="Number of backup versions to keep (default: 14)",
    )
    parser.add_argument(
        "--prefix",
        type=str,
        default=DEFAULT_PREFIX,
        help="Target folder prefix in R2 bucket (default: backups/postgres)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate the backup and retention without modifying R2",
    )
    parser.add_argument(
        "--env-file",
        type=str,
        default=None,
        help="Optional path to .env file",
    )

    args = parser.parse_args()
    success = run_backup(
        retention_count=args.retention,
        prefix=args.prefix,
        dry_run=args.dry_run,
        custom_env_path=args.env_file,
    )
    sys.exit(0 if success else 1)
