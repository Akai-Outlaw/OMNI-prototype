# OMNI - Phase 1, commit 1: "Ears"
import os

import asyncio
import sounddevice as sd
from anthropic import Anthropic
from dotenv import load_dotenv
from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType

load_dotenv()

SAMPLE_RATE = 16000
BLOCK_FRAMES = 1280


# --- Phase 0: Environment proof.
def verify_environment():
    client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model="claude-sonnet-5",
        max_tokens=200,
        messages=[
            {"role": "user", "content": "Reply with one sentence confirming you're working."}
        ],
    )
    print(response.content[0].text)


# --- Phase 1 ---
async def main():
    loop = asyncio.get_running_loop()
    audio_queue = asyncio.Queue()

    def audio_callback(indata, frames, time_info, status):
        loop.call_soon_threadsafe(audio_queue.put_nowait, bytes(indata))

    stream = sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=BLOCK_FRAMES,
        callback=audio_callback,
    )

    deepclient = AsyncDeepgramClient()

    def on_message(msg):
        if getattr(msg, "event", None) == "EndOfTurn":
            print(msg.transcript)

    async with deepclient.listen.v2.connect(
        model="flux-general-en",
        encoding="linear16",
        sample_rate=str(SAMPLE_RATE),
    ) as conn:
        conn.on(EventType.MESSAGE, on_message)
        conn.on(EventType.ERROR, lambda e: print(f"[deepclient] {e}"))

        async def pump():
            while True:
                chunk = await audio_queue.get()
                await conn._send(chunk)

        with stream:
            await asyncio.gather(conn.start_listening(), pump())
try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("\nOMNI out.")
