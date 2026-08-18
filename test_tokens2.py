import asyncio
from google.genai import types
from app.core.llm_client import get_llm_client
from app.core.config import get_settings
from app.agents.classroom_agent.tools import get_tutor_agent_tools

async def main():
    client = get_llm_client()
    settings = get_settings()
    model = settings.GEMINI_MODEL
    
    # 1. System Instruction Tokens
    sys_ins = "You are a helpful assistant."
    c1 = await client.aio.models.count_tokens(
        model=model,
        contents=sys_ins
    )
    print("System Tokens:", c1.total_tokens)
    
    # 2. History Tokens
    contents = [types.Content(role="user", parts=[types.Part.from_text(text="Hello world! " * 10)])]
    c2 = await client.aio.models.count_tokens(
        model=model,
        contents=contents
    )
    print("History Tokens:", c2.total_tokens)

    # 3. Tools Tokens
    tools = get_tutor_agent_tools()
    # The SDK parses types.Tool to dict. We can stringify it.
    tools_str = str([t.model_dump() for t in tools])
    c3 = await client.aio.models.count_tokens(
        model=model,
        contents=tools_str
    )
    print("Tools Tokens:", c3.total_tokens)

asyncio.run(main())
