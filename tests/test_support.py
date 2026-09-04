import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi import HTTPException
from app.common.enums import HelpReportCategory
from app.core.file_validation import validate_support_attachment, SUPPORT_ATTACHMENT_MAX_BYTES
from app.shared.services.support_service import submit_help_report, validate_email_address, validate_report_text


def test_validate_email():
    assert validate_email_address("  User@Example.COM  ") == "user@example.com"
    with pytest.raises(HTTPException) as exc:
        validate_email_address("invalid-email")
    assert exc.value.status_code == 400


def test_validate_report_text():
    subj, msg = validate_report_text("  Bug with audio  ", "  Detailed steps here... ")
    assert subj == "Bug with audio"
    assert msg == "Detailed steps here..."

    with pytest.raises(HTTPException):
        validate_report_text("", "message")
    with pytest.raises(HTTPException):
        validate_report_text("subj", "")


def test_validate_support_attachment_success():
    # Valid PNG with correct magic bytes
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
    validate_support_attachment(
        filename="screenshot.png",
        content_type="image/png",
        file_size=len(png_bytes),
        file_bytes=png_bytes,
    )

    # Valid PDF with correct magic bytes
    pdf_bytes = b"%PDF-1.4 sample pdf content"
    validate_support_attachment(
        filename="document.pdf",
        content_type="application/pdf",
        file_size=len(pdf_bytes),
        file_bytes=pdf_bytes,
    )


def test_validate_support_attachment_rejects_oversized():
    fake_size = SUPPORT_ATTACHMENT_MAX_BYTES + 1
    with pytest.raises(HTTPException) as exc:
        validate_support_attachment(
            filename="big_file.png",
            content_type="image/png",
            file_size=fake_size,
        )
    assert exc.value.status_code == 413


def test_validate_support_attachment_rejects_dangerous_extensions():
    for dangerous in ["malware.exe", "script.sh", "backdoor.pdf.php", "hacked.bat", "polyglot.png.js"]:
        with pytest.raises(HTTPException) as exc:
            validate_support_attachment(
                filename=dangerous,
                content_type="image/png",
                file_size=100,
            )
        assert exc.value.status_code == 400


def test_validate_support_attachment_rejects_magic_bytes_mismatch():
    # File named .pdf but containing plain text
    fake_pdf_bytes = b"Hello I am not a real PDF file at all"
    with pytest.raises(HTTPException) as exc:
        validate_support_attachment(
            filename="fake.pdf",
            content_type="application/pdf",
            file_size=len(fake_pdf_bytes),
            file_bytes=fake_pdf_bytes,
        )
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_submit_help_report_flow():
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars().first.return_value = None
    mock_db.execute.return_value = mock_result

    with patch("app.shared.services.support_service.create_notification", new_callable=AsyncMock) as mock_notify, \
         patch("app.shared.services.support_service.send_support_inquiry_email", new_callable=AsyncMock) as mock_email:

        res = await submit_help_report(
            db=mock_db,
            email="student@test.com",
            subject="Cannot hear tutor",
            message="Audio stops playing after 2 minutes.",
            category=HelpReportCategory.BUG_REPORT,
        )

        assert res["status"] == "success"
        assert res["category"] == "bug_report"
        mock_notify.assert_awaited_once()
        mock_email.assert_awaited_once()


@pytest.mark.asyncio
async def test_honeypot_silently_drops_spam_bot():
    mock_db = AsyncMock()
    with patch("app.shared.services.support_service.create_notification", new_callable=AsyncMock) as mock_notify, \
         patch("app.shared.services.support_service.send_support_inquiry_email", new_callable=AsyncMock) as mock_email:

        res = await submit_help_report(
            db=mock_db,
            email="bot@spammer.com",
            subject="Cheap meds",
            message="Buy our stuff now!",
            honeypot="I am a spam bot filling this hidden field",
        )

        assert res["status"] == "success"
        # Neither DB notification nor email dispatch was executed
        mock_notify.assert_not_called()
        mock_email.assert_not_called()


@pytest.mark.asyncio
async def test_rejects_disposable_email_domain():
    mock_db = AsyncMock()
    with pytest.raises(HTTPException) as exc:
        await submit_help_report(
            db=mock_db,
            email="throwaway@tempmail.com",
            subject="Valid subject title",
            message="This is a valid long inquiry message.",
        )
    assert exc.value.status_code == 400
    assert "disposable" in exc.value.detail.lower()


@pytest.mark.asyncio
async def test_rate_limit_cooldown_and_duplicates():
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars().first.return_value = None
    mock_db.execute.return_value = mock_result

    with patch("app.shared.services.support_service.create_notification", new_callable=AsyncMock), \
         patch("app.shared.services.support_service.send_support_inquiry_email", new_callable=AsyncMock):

        # First submit succeeds
        await submit_help_report(
            db=mock_db,
            email="fastsender@student.edu",
            subject="First legit question",
            message="Detailed inquiry text about course materials.",
        )

        # Immediate second submit within 20s cooldown fails with 429
        with pytest.raises(HTTPException) as exc:
            await submit_help_report(
                db=mock_db,
                email="fastsender@student.edu",
                subject="Another immediate question",
                message="Another distinct inquiry text sent too fast.",
            )
        assert exc.value.status_code == 429
        assert "wait" in exc.value.detail.lower()

