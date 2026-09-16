# OMNI - Phase 1, commit 2: "She Thinks"
import os

import asyncio
import sounddevice as sd
from anthropic import Anthropic, AsyncAnthropic
from dotenv import load_dotenv
from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType

load_dotenv()

SAMPLE_RATE = 16000
BLOCK_FRAMES = 1280
CLAUDE_MODEL = "claude-sonnet-5"
SYSTEM_PROMPT = "You are OMNI. Two sentences maximum. Direct, no preamble, no lists, no markdown."


# --- Phase 0: Environment proof.
def verify_environment():
    client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model=CLAUDE_MODEL,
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
    turn_queue = asyncio.Queue()

    claude = AsyncAnthropic()
    history = []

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
        if getattr(msg, "event", None) == "EndOfTurn" and msg.transcript:
            loop.call_soon_threadsafe(turn_queue.put_nowait, msg.transcript)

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

        async def converse():
            while True:
                transcript = await turn_queue.get()
                print(f"\nYOU: {transcript}")
                

                history.append({"role": "user", "content": transcript})

                print("OMNI: ", end="", flush=True)
                async with claude.messages.stream(
                    model=CLAUDE_MODEL,
                    max_tokens=200,
                    system=SYSTEM_PROMPT,
                    messages=history,
                ) as llm_stream:
                    async for text in llm_stream.text_stream:
                        print(text, end="", flush=True)
                    final = await llm_stream.get_final_message()

                print()

                reply_text = ""
                for block in final.content:
                    if block.type == "text":
                        reply_text = block.text

                history.append({"role": "assistant", "content": reply_text})

        with stream:
            await asyncio.gather(conn.start_listening(), pump(), converse())


try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("\nOMNI out.")
