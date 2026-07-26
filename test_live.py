import asyncio
import os
from dotenv import load_dotenv
load_dotenv()
from google import genai
from google.genai import types

async def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig()
    )
    async with client.aio.live.connect(model="gemini-3.1-pro-live-preview", config=config) as session:
        print("Connected!")
        # Let's send a fake audio chunk so Gemini triggers interim_input_transcription
        # Actually it's easier to just check frontend Web Speech API
if __name__ == "__main__":
    pass
