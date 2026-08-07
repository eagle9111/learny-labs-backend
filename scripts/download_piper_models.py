#!/usr/bin/env python3
import os
import urllib.request
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MODELS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../models/piper"))

# List of Piper models to download (Male and Female for each language where available)
VOICES = [
    # English
    "en_US-lessac-medium",       # Female
    "en_US-kusal-medium",        # Male
    # Arabic
    "ar_JO-kareem-low",          # Male (No female piper voice available currently)
    # Spanish
    "es_ES-carlfm-x_low",        # Male
    "es_ES-sharvard-medium",     # Female
    # French
    "fr_FR-gilles-low",          # Male
    "fr_FR-upmc-medium",         # Female
    # German
    "de_DE-thorsten-medium",     # Male
    "de_DE-kerstin-low"          # Female
]

BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"

def download_models(custom_voices=None):
    os.makedirs(MODELS_DIR, exist_ok=True)
    
    voices_to_download = custom_voices if custom_voices else VOICES
    
    for voice_id in voices_to_download:
        parts = voice_id.split("-")
        lang_locale = parts[0]
        speaker = parts[1]
        quality = parts[2]
        
        path_prefix = f"{lang_locale.split('_')[0]}/{lang_locale}/{speaker}/{quality}/{voice_id}"
        
        onnx_url = f"{BASE_URL}/{path_prefix}.onnx"
        json_url = f"{BASE_URL}/{path_prefix}.onnx.json"
        
        onnx_path = os.path.join(MODELS_DIR, f"{voice_id}.onnx")
        json_path = os.path.join(MODELS_DIR, f"{voice_id}.onnx.json")
        
        if not os.path.exists(onnx_path):
            logger.info(f"Downloading ONNX model for {voice_id}...")
            try:
                urllib.request.urlretrieve(onnx_url, onnx_path)
            except Exception as e:
                logger.error(f"Failed to download {onnx_url}: {e}")
                
        if not os.path.exists(json_path):
            logger.info(f"Downloading JSON config for {voice_id}...")
            try:
                urllib.request.urlretrieve(json_url, json_path)
            except Exception as e:
                logger.error(f"Failed to download {json_url}: {e}")

    logger.info(f"All models verified in {MODELS_DIR}")

if __name__ == "__main__":
    import sys
    custom_args = sys.argv[1:]
    if custom_args:
        logger.info(f"Downloading custom voices: {custom_args}")
        download_models(custom_args)
    else:
        download_models()
