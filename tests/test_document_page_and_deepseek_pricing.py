import pytest
from datetime import datetime, timezone
import uuid
from app.core.llm.pricing import calculate_llm_cost, is_deepseek_peak_hour, DeepSeekPricingTier
from app.core.llm.schemas import TokenUsage
from app.core.llm.providers.deepseek_provider import _parse_token_usage, _normalize_model_name
from app.shared.services.document_progress_service import document_progress_service
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.models.project_document import ProjectDocument
from app.models.active_board_item import ActiveBoardItem


def test_deepseek_peak_hour_calculation():
    # 09:00 Beijing Time is 01:00 UTC -> Peak
    dt_peak = datetime(2026, 10, 1, 1, 0, 0, tzinfo=timezone.utc)
    assert is_deepseek_peak_hour(dt_peak) is True

    # 07:00 Beijing Time is 23:00 UTC previous day -> Off-Peak
    dt_off_peak = datetime(2026, 10, 1, 23, 0, 0, tzinfo=timezone.utc)
    assert is_deepseek_peak_hour(dt_off_peak) is False


def test_deepseek_flash_pricing_cache_hit_vs_miss():
    dt_peak = datetime(2026, 10, 1, 1, 0, 0, tzinfo=timezone.utc)
    dt_off_peak = datetime(2026, 10, 1, 23, 0, 0, tzinfo=timezone.utc)

    # Off-peak Flash with 1M cache hit tokens and 0 output
    cost_off_peak_hit = calculate_llm_cost(
        provider="deepseek",
        model="deepseek-flash",
        prompt_tokens=1_000_000,
        completion_tokens=0,
        prompt_cache_hit_tokens=1_000_000,
        prompt_cache_miss_tokens=0,
        dt=dt_off_peak
    )
    assert cost_off_peak_hit.is_peak is False
    assert cost_off_peak_hit.tier == DeepSeekPricingTier.FLASH.value
    assert pytest.approx(cost_off_peak_hit.cost_usd, 0.0001) == 0.003
    assert cost_off_peak_hit.cache_hit_ratio == 1.0

    # Peak Flash with 1M cache miss tokens and 0 output
    cost_peak_miss = calculate_llm_cost(
        provider="deepseek",
        model="deepseek-flash",
        prompt_tokens=1_000_000,
        completion_tokens=0,
        prompt_cache_hit_tokens=0,
        prompt_cache_miss_tokens=1_000_000,
        dt=dt_peak
    )
    assert cost_peak_miss.is_peak is True
    assert pytest.approx(cost_peak_miss.cost_usd, 0.0001) == 0.30

    # Off-peak Flash with 1M output tokens
    cost_off_peak_out = calculate_llm_cost(
        provider="deepseek",
        model="deepseek-chat",
        prompt_tokens=0,
        completion_tokens=1_000_000,
        dt=dt_off_peak
    )
    assert pytest.approx(cost_off_peak_out.cost_usd, 0.0001) == 0.60


def test_deepseek_pro_pricing():
    dt_peak = datetime(2026, 10, 1, 1, 0, 0, tzinfo=timezone.utc)
    dt_off_peak = datetime(2026, 10, 1, 23, 0, 0, tzinfo=timezone.utc)

    # Pro Off-peak: hit $0.022/1M, miss $0.66/1M, out $1.98/1M
    cost_pro = calculate_llm_cost(
        provider="deepseek",
        model="deepseek-reasoner",
        prompt_tokens=2_000_000,
        completion_tokens=1_000_000,
        prompt_cache_hit_tokens=1_000_000,
        prompt_cache_miss_tokens=1_000_000,
        dt=dt_off_peak
    )
    assert cost_pro.tier == DeepSeekPricingTier.PRO.value
    expected_cost = 0.022 + 0.66 + 1.98
    assert pytest.approx(cost_pro.cost_usd, 0.0001) == expected_cost

    # Pro Peak
    cost_pro_peak = calculate_llm_cost(
        provider="deepseek",
        model="deepseek-v4-pro",
        prompt_tokens=1_000_000,
        completion_tokens=0,
        prompt_cache_hit_tokens=0,
        prompt_cache_miss_tokens=1_000_000,
        dt=dt_peak
    )
    assert pytest.approx(cost_pro_peak.cost_usd, 0.0001) == 1.32


def test_parse_token_usage():
    raw_api_data = {
        "prompt_tokens": 1500,
        "completion_tokens": 200,
        "total_tokens": 1700,
        "prompt_cache_hit_tokens": 1200,
        "prompt_cache_miss_tokens": 300
    }
    usage = _parse_token_usage(raw_api_data)
    assert usage is not None
    assert usage.prompt_tokens == 1500
    assert usage.completion_tokens == 200
    assert usage.prompt_cache_hit_tokens == 1200
    assert usage.prompt_cache_miss_tokens == 300

    # Also test prompt_tokens_details fallback
    details_data = {
        "prompt_tokens": 1000,
        "completion_tokens": 50,
        "total_tokens": 1050,
        "prompt_tokens_details": {
            "cached_tokens": 800
        }
    }
    usage2 = _parse_token_usage(details_data)
    assert usage2 is not None
    assert usage2.prompt_cache_hit_tokens == 800
    assert usage2.prompt_cache_miss_tokens == 200


def test_normalize_model_name():
    assert _normalize_model_name("deepseek-flash") == "deepseek-chat"
    assert _normalize_model_name("DeepSeek-V4.1-Flash") == "deepseek-chat"
    assert _normalize_model_name("deepseek-v4-pro") == "deepseek-reasoner"
    assert _normalize_model_name("deepseek-v4-pro-0813") == "deepseek-reasoner"
    assert _normalize_model_name("deepseek-chat") == "deepseek-chat"
    assert _normalize_model_name("deepseek-reasoner") == "deepseek-reasoner"


@pytest.mark.asyncio
async def test_document_progress_service_persistence():
    from app.db.connection import SessionLocal
    from app.models.user import User
    from app.models.project import Project
    async with SessionLocal() as db:
        user_uuid = uuid.uuid4()
        user = User(
            id=user_uuid,
            email=f"test_doc_prog_{user_uuid.hex[:8]}@example.com",
            full_name="Test Student",
            is_active=True
        )
        db.add(user)
        await db.commit()

        project_uuid = uuid.uuid4()
        project = Project(
            id=project_uuid,
            user_id=user_uuid,
            name="Book Study Project"
        )
        db.add(project)
        await db.commit()

        doc_uuid = uuid.uuid4()
        doc = ProjectDocument(
            id=doc_uuid,
            user_id=user_uuid,
            project_id=project_uuid,
            filename="Test_Book.pdf",
            file_path="/tmp/test_book.pdf",
            size_bytes=1024,
            last_page_read=1
        )
        db.add(doc)
        await db.commit()

        session_uuid = uuid.uuid4()
        session = SessionModel(
            id=session_uuid,
            user_id=user_uuid,
            project_id=project_uuid,
            name="Session 1",
            learning_goal="Study book"
        )
        db.add(session)
        await db.commit()

        # Record page 17
        await document_progress_service.record_active_document_page(
            db, session_uuid, doc_uuid, 17
        )

        # Retrieve active document and page
        retrieved_doc, page = await document_progress_service.get_active_document_and_page(db, session_uuid)
        assert page == 17
        assert retrieved_doc is not None
        assert retrieved_doc.id == doc_uuid

        # Clean up
        await db.delete(session)
        await db.delete(doc)
        await db.delete(project)
        await db.delete(user)
        await db.commit()

@pytest.mark.asyncio
async def test_saved_session_cursor_wins_over_stale_board_reference():
    from unittest.mock import AsyncMock, MagicMock
    from types import SimpleNamespace
    session_id, doc_id = uuid.uuid4(), uuid.uuid4()
    db = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.first.return_value = SimpleNamespace(current_document_id=doc_id,current_page=18)
    db.execute.return_value = result
    doc = SimpleNamespace(id=doc_id,filename='book.pdf')
    db.get.return_value = doc
    active, page = await document_progress_service.get_active_document_and_page(db,session_id)
    assert active is doc
    assert page == 18
    assert db.execute.await_count == 1
