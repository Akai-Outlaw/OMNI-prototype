# OMNI - Phase 1, commit 2: "She Thinks"
import os
import re
import asyncio
import sounddevice as sd
import time
import json
import base64
import websockets
from anthropic import Anthropic, AsyncAnthropic
from dotenv import load_dotenv
from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType


load_dotenv()


SAMPLE_RATE = 16000
BLOCK_FRAMES = 1280
CLAUDE_MODEL = "claude-sonnet-5"
SYSTEM_PROMPT = "You are OMNI. Two sentences maximum. Direct, no preamble, no lists, no markdown."


class SentenceBuffer:
    FIRST_BREAK = r"[,.!?;:]\s"
    SECOND_BREAK = r"[.!?]\s"

    def __init__(self):
        self.buf = ""
        self.is_first = True

    def push(self, delta):
        self.buf += delta
        chunks = []

        while True:
            pattern = self.FIRST_BREAK if self.is_first else self.SECOND_BREAK
            match = re.search(pattern, self.buf)
            if not match:
                break
            cut = match.end()
            chunk = self.buf[:cut]
            self.buf = self.buf[cut:]
            chunks.append(chunk)
            self.is_first = False

        return chunks

    def flush(self):
        rest = self.buf
        self.buf = ""
        self.is_first = True
        if rest:
            return [rest]
        else:
            return []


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
                t_start = time.perf_counter()
                t_first_audio = None

                print(f"\nYOU: {transcript}")

                history.append({"role": "user", "content": transcript})
                print("OMNI: ", end="", flush=True)
                buf = SentenceBuffer()
                async with claude.messages.stream(
                    model=CLAUDE_MODEL,
                    max_tokens=200,
                    system=SYSTEM_PROMPT,
                    messages=history,
                ) as llm_stream:
                    async for text in llm_stream.text_stream:
                        for chunk in buf.push(text):
                            print(chunk)
                    final = await llm_stream.get_final_message()
                    for chunk in buf.flush():
                        print(chunk)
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
