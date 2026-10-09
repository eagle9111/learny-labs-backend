import json
from dataclasses import dataclass
from typing import Optional
import pytest
from app.agents.classroom_agent.services.hydration.config_resolver import resolve_temperature


@dataclass
class MockToolCall:
    id: str
    args: str
    name: Optional[str] = None
    thought_signature: Optional[str] = None


@pytest.mark.asyncio
async def test_resolve_temperature_math_keywords():
    temp_solve = await resolve_temperature(None, "dummy-session-id", "Can you solve problem 3 step by step?")
    assert temp_solve == 0.2

    temp_calc = await resolve_temperature(None, "dummy-session-id", "Calculate the derivative of f(x) = x^2")
    assert temp_calc == 0.2

    temp_equation = await resolve_temperature(None, "dummy-session-id", "What is the equation for kinetic energy?")
    assert temp_equation == 0.2


@pytest.mark.asyncio
async def test_resolve_temperature_chitchat():
    temp_hello = await resolve_temperature(None, "dummy-session-id", "Hello tutor, how are you today?")
    assert temp_hello == 0.7

    temp_welcome = await resolve_temperature(None, "dummy-session-id", "I am ready to start learning today.")
    assert temp_welcome == 0.7


def test_tool_call_accumulator_parallel_logic():
    # Simulates the chunk accumulation logic introduced in classroom_agent_service
    tool_call_accumulators = {}

    # Chunk 1: call 0 partial
    call_0_chunk1 = MockToolCall(
        id="call_001",
        name="manage_board_grid",
        args='{"action": "add", ',
        thought_signature=None,
    )
    # Chunk 1: call 1 partial
    call_1_chunk1 = MockToolCall(
        id="call_002",
        name="search_image",
        args='{"query": "pend',
        thought_signature=None,
    )

    for call in [call_0_chunk1, call_1_chunk1]:
        cid = str(call.id)
        if cid not in tool_call_accumulators:
            tool_call_accumulators[cid] = {
                "id": cid,
                "name": call.name,
                "args_str": "",
                "args_dict": None,
            }
        tool_call_accumulators[cid]["args_str"] += call.args

    # Chunk 2: deltas completing both calls
    call_0_chunk2 = MockToolCall(
        id="call_001",
        name=None,
        args='"content": "E=mc^2"}',
        thought_signature=None,
    )
    call_1_chunk2 = MockToolCall(
        id="call_002",
        name=None,
        args='ulum"}',
        thought_signature=None,
    )

    for call in [call_0_chunk2, call_1_chunk2]:
        cid = str(call.id)
        tool_call_accumulators[cid]["args_str"] += call.args

    parsed_0 = json.loads(tool_call_accumulators["call_001"]["args_str"])
    parsed_1 = json.loads(tool_call_accumulators["call_002"]["args_str"])

    assert parsed_0 == {"action": "add", "content": "E=mc^2"}
    assert parsed_1 == {"query": "pendulum"}

