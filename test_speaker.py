import os
import asyncio
import sounddevice as sd
import websockets
import json
import base64
from dotenv import load_dotenv

load_dotenv()


ELEVEN_URL = "wss://api.elevenlabs.io/v1/text-to-speech/Xb7hH8MSUJpSbSDYk0k2/stream-input?model_id=eleven_flash_v2_5&output_format=pcm_16000"


async def main():
    print("key loaded:", os.getenv("ELEVENLABS_API_KEY") is not None)

    headers = {"xi-api-key": os.getenv("ELEVENLABS_API_KEY")}

    stream = sd.RawOutputStream(
        samplerate=16000,
        channels=1,
        dtype="int16"
    )
    async with websockets.connect(ELEVEN_URL, additional_headers=headers) as ws:
        print("connected")

        init = {"text": " ", "voice_settings": {
            "stability": 0.4, "similarity_boost": 0.8}}
        await ws.send(json.dumps(init))

        content = {"text": "Hello Akai, this is OMNI speaking.", "flush": True}
        await ws.send(json.dumps(content))

        close = {"text": ""}
        await ws.send(json.dumps(close))

        with stream:
            async for raw in ws:
                data = json.loads(raw)
                if data.get("audio"):
                    audio_bytes = base64.b64decode(data.get("audio"))
                    await asyncio.to_thread(stream.write, audio_bytes)
                    print(len(audio_bytes))

try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("\nOMNI out.")
