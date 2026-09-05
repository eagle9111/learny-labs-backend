import os
import tempfile
import zipfile
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
import pytest

from scripts.backup_postgres_r2 import (
    resolve_env,
    get_r2_client,
    dump_and_zip_database,
    prune_old_backups,
    run_backup,
)


def test_get_r2_client_missing_credentials(monkeypatch):
    """Ensure ValueError is raised if any Cloudflare R2 credentials are missing."""
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_R2_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_R2_SECRET_ACCESS_KEY", raising=False)

    with pytest.raises(ValueError, match="Missing Cloudflare R2 credentials"):
        get_r2_client()


def test_dump_and_zip_database_missing_dbname():
    """Ensure ValueError is raised if DATABASE_URL lacks a database name."""
    with tempfile.NamedTemporaryFile(suffix=".zip") as tmp:
        with pytest.raises(ValueError, match="missing database name"):
            dump_and_zip_database("postgresql://user:pass@localhost:5432/", tmp.name)


@patch("scripts.backup_postgres_r2.shutil.which")
@patch("scripts.backup_postgres_r2.subprocess.run")
def test_dump_and_zip_database_success(mock_subproc, mock_which):
    """Ensure pg_dump is invoked correctly with PGPASSWORD and output zipped."""
    mock_which.return_value = "/usr/bin/pg_dump"

    def fake_subprocess_run(cmd, env, stdout, stderr, check):
        # Simulate writing dump SQL to stdout file
        stdout.write(b"-- PostgreSQL Database Dump\nCREATE TABLE test (id int);\n")
        res = MagicMock()
        res.returncode = 0
        return res

    mock_subproc.side_effect = fake_subprocess_run

    with tempfile.TemporaryDirectory() as tmpdir:
        output_zip = os.path.join(tmpdir, "test_backup.zip")
        stats = dump_and_zip_database(
            "postgresql://myuser:secretpass@127.0.0.1:5433/mydb", output_zip
        )

        assert stats["dbname"] == "mydb"
        assert stats["raw_size"] > 0
        assert stats["zip_size"] > 0
        assert os.path.exists(output_zip)

        # Inspect the generated zip
        with zipfile.ZipFile(output_zip, "r") as zf:
            namelist = zf.namelist()
            assert len(namelist) == 1
            assert namelist[0].startswith("mydb_")
            assert namelist[0].endswith(".sql")
            content = zf.read(namelist[0])
            assert b"CREATE TABLE test" in content

        # Verify pg_dump CLI parameters
        call_args = mock_subproc.call_args
        assert call_args is not None
        cmd, kwargs = call_args[0], call_args[1]
        assert "/usr/bin/pg_dump" in cmd[0]
        assert "-h" in cmd[0] and "127.0.0.1" in cmd[0]
        assert "-p" in cmd[0] and "5433" in cmd[0]
        assert "-U" in cmd[0] and "myuser" in cmd[0]
        assert "--no-owner" in cmd[0]
        assert "--no-acl" in cmd[0]
        assert "mydb" in cmd[0]
        assert kwargs["env"]["PGPASSWORD"] == "secretpass"


@patch("scripts.backup_postgres_r2.shutil.which")
@patch("scripts.backup_postgres_r2.subprocess.run")
def test_dump_and_zip_database_failure(mock_subproc, mock_which):
    """Ensure RuntimeError is raised when pg_dump fails with non-zero exit code."""
    mock_which.return_value = "/usr/bin/pg_dump"

    def fake_failing_run(cmd, env, stdout, stderr, check):
        res = MagicMock()
        res.returncode = 1
        res.stderr = b"FATAL: database not found"
        return res

    mock_subproc.side_effect = fake_failing_run

    with tempfile.TemporaryDirectory() as tmpdir:
        output_zip = os.path.join(tmpdir, "test_backup.zip")
        with pytest.raises(RuntimeError, match="pg_dump failed"):
            dump_and_zip_database("postgresql://postgres:pass@localhost:5432/invalid_db", output_zip)


def test_prune_old_backups_under_limit():
    """When backup count is <= retention_count, nothing should be deleted."""
    mock_r2 = MagicMock()
    now = datetime.now(timezone.utc)

    # 5 backups present
    items = [
        {"Key": f"backups/postgres/backup_{i}.zip", "LastModified": now - timedelta(days=i), "Size": 1024}
        for i in range(5)
    ]

    mock_paginator = MagicMock()
    mock_paginator.paginate.return_value = [{"Contents": items}]
    mock_r2.get_paginator.return_value = mock_paginator

    deleted = prune_old_backups(
        r2_client=mock_r2,
        bucket_name="test-bucket",
        prefix="backups/postgres",
        retention_count=14,
        dry_run=False,
    )

    assert deleted == []
    mock_r2.delete_object.assert_not_called()


def test_prune_old_backups_over_limit():
    """When backup count > retention_count, the oldest ones must be pruned."""
    mock_r2 = MagicMock()
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    # 17 backups: day 0 is oldest, day 16 is newest
    items = [
        {
            "Key": f"backups/postgres/backup_day_{i:02d}.zip",
            "LastModified": base_time + timedelta(days=i),
            "Size": 2048,
        }
        for i in range(17)
    ]

    mock_paginator = MagicMock()
    mock_paginator.paginate.return_value = [{"Contents": items}]
    mock_r2.get_paginator.return_value = mock_paginator

    deleted = prune_old_backups(
        r2_client=mock_r2,
        bucket_name="test-bucket",
        prefix="backups/postgres",
        retention_count=14,
        dry_run=False,
    )

    # 17 - 14 = 3 oldest must be deleted: days 00, 01, 02
    assert len(deleted) == 3
    assert deleted == [
        "backups/postgres/backup_day_00.zip",
        "backups/postgres/backup_day_01.zip",
        "backups/postgres/backup_day_02.zip",
    ]
    assert mock_r2.delete_object.call_count == 3


def test_prune_old_backups_dry_run():
    """In dry-run mode, delete_object is never executed."""
    mock_r2 = MagicMock()
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    items = [
        {
            "Key": f"backups/postgres/backup_{i}.zip",
            "LastModified": base_time + timedelta(days=i),
            "Size": 2048,
        }
        for i in range(16)
    ]

    mock_paginator = MagicMock()
    mock_paginator.paginate.return_value = [{"Contents": items}]
    mock_r2.get_paginator.return_value = mock_paginator

    deleted = prune_old_backups(
        r2_client=mock_r2,
        bucket_name="test-bucket",
        prefix="backups/postgres",
        retention_count=14,
        dry_run=True,
    )

    # Returns the keys that WOULD be deleted, but delete_object is never called
    assert len(deleted) == 2
    mock_r2.delete_object.assert_not_called()


@patch("scripts.backup_postgres_r2.prune_old_backups")
@patch("scripts.backup_postgres_r2.dump_and_zip_database")
@patch("scripts.backup_postgres_r2.get_r2_client")
def test_run_backup_pipeline_success(mock_get_client, mock_dump_zip, mock_prune, monkeypatch):
    """Tests complete run_backup pipeline orchestration."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
    monkeypatch.setenv("CLOUDFLARE_R2_BUCKET_NAME", "mybucket")

    mock_client = MagicMock()
    mock_get_client.return_value = mock_client
    mock_dump_zip.return_value = {
        "dbname": "testdb",
        "raw_size": 1000,
        "zip_size": 200,
        "internal_file": "testdb.sql",
    }

    # Simulate creating a dummy zip file so upload_fileobj can open it
    def fake_dump(db_url, out_path):
        with open(out_path, "wb") as f:
            f.write(b"PK\x03\x04dummyzip")
        return {"dbname": "testdb", "raw_size": 1000, "zip_size": 200, "internal_file": "testdb.sql"}

    mock_dump_zip.side_effect = fake_dump

    success = run_backup(retention_count=14, prefix="backups/postgres", dry_run=False)

    assert success is True
    mock_dump_zip.assert_called_once()
    mock_client.upload_fileobj.assert_called_once()
    mock_prune.assert_called_once_with(
        r2_client=mock_client,
        bucket_name="mybucket",
        prefix="backups/postgres",
        retention_count=14,
        dry_run=False,
    )
