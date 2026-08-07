import asyncio
from google.genai import types
from app.core.llm_client import get_llm_client
from app.core.config import get_settings

async def main():
    client = get_llm_client()
    settings = get_settings()
    model = settings.GEMINI_MODEL
    
    # 1. System Instruction
    sys_ins = "You are a helpful assistant."
    c1 = await client.aio.models.count_tokens(
        model=model,
        contents="Hi",
        config=types.CountTokensConfig(system_instruction=sys_ins)
    )
    print("System Tokens:", c1.total_tokens)
    
    # 2. History
    contents = [types.Content(role="user", parts=[types.Part.from_text(text="Hello world! " * 10)])]
    c2 = await client.aio.models.count_tokens(
        model=model,
        contents=contents
    )
    print("History Tokens:", c2.total_tokens)

asyncio.run(main())
