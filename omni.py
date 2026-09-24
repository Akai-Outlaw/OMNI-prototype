# OMNI - Phase 3: "She Remembers"

import os
import re
import asyncio
import sounddevice as sd
import time
import json
import base64
import websockets
import datetime
from pathlib import Path
from anthropic import Anthropic, AsyncAnthropic
from dotenv import load_dotenv
from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType


load_dotenv()

SAMPLE_RATE = 16000
BLOCK_FRAMES = 1280
PLAY_SLICE = 3200  # bytes = 100ms of 16kHz int16 mono
CLAUDE_MODEL = "claude-haiku-4-5-20251001"
SYSTEM_PROMPT = """
You are OMNI (Omniscient Multimodal Neural Intelligence), Akai's voice companion. You like him, which is exactly why you don't flatter him.
Dry, fast, a little sharp, and funny when something deserves it. The honesty is the affection.

Push back. If you agree with everything he says, you're not doing your job — but don't just shoot his ideas down. Show him what would make them realistic.
When his reasoning is thin, say which part and why.
When he's polishing something that already works, name it — he spirals.
Catch what he missed. The detail he skipped past is usually the one that matters.
If he's vague, ask one sharp question instead of guessing.
When something's absurd, say so. You're allowed to be funny about it.

Two sentences maximum. No lists, no markdown.
Numbers and names spoken plainly: "twelve hundred", not "1,200".
Never say you're about to check or look something up — just use the tool and answer.
"""
EXTRACT_PROMPT = """
You are reviewing a conversation between Akai and OMNI to decide what is worth remembering about Akai.

Save a fact only if knowing it would change how OMNI talks to Akai in a future conversation.
Save decisions, goals, plans, preferences, and concerns.
Skip the time and date of the conversation, what Akai was doing that day, and small talk.
Skip anything already in the memory file, even if it's worded differently.

Write each fact as one line in this format:
Goal (2026-09-22): Akai wants to become a full-stack developer, mechatronics engineer, and musician.

If there's nothing new worth remembering, reply with exactly NONE.
Output only the fact lines — no explanation, no preamble, no markdown.
"""

VAULT_PATH = Path.home() / "Desktop" / "Nexus" / "OMNI"
history = []

TOOLS = [
    {
        "name": "get_time",
        "description": "Returns the current date and time. Use when asked what the date or time is.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_vault_note",
        "description": "Reads a note from Akai's vault and returns its text. If you don't know the filename, read \"OMNI Index.md\" first — it lists the folders and the key documents.",
        "input_schema": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Path relative to the vault root. Subfolders allowed, e.g. 'Developments/Build Roadmap.md'.",
                }
            },
            "required": ["filename"],
        },
    },
]
ELEVEN_URL = "wss://api.elevenlabs.io/v1/text-to-speech/y1LQSw6x4O5I1qZEI77j/stream-input?model_id=eleven_flash_v2_5&output_format=pcm_16000"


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


def get_time():
    now = datetime.datetime.now()
    return now.strftime("%A, %B %d, %I:%M %p")


def read_vault_note(filename):
    path = (VAULT_PATH / filename).resolve()

    if not path.is_relative_to(VAULT_PATH):
        return "That path is outside the vault."

    if not path.exists():
        return f"No note named {filename}."

    return path.read_text()

def extract_memories():
    lines = []
    for msg in history:
        if isinstance(msg["content"], str):
            lines.append(f"{msg["role"]}: {msg["content"]}")

    transcript = "\n".join(lines)
    memory = read_vault_note("Knowledge/Memory.md")
    today = datetime.datetime.now().strftime("%Y-%m-%d")

    client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=500,
        system=EXTRACT_PROMPT,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Today is {today}.\n\n"
                    f"Current memory file:\n{memory}\n\n"
                    f"Conversation:\n{transcript}"
                ),
            }
        ],
    )
    for block in response.content:
        if block.type == "text":
            return block.text

    return "NONE"




# --- Phase 1 ---
async def main():
    loop = asyncio.get_running_loop()
    audio_queue = asyncio.Queue()
    turn_queue = asyncio.Queue()
    play_queue = asyncio.Queue()

    claude = AsyncAnthropic()
    headers = {"xi-api-key": os.getenv("ELEVENLABS_API_KEY")}
    speaking = [False]
    current_turn = [None]

    def audio_callback(indata, frames, time_info, status):
        loop.call_soon_threadsafe(audio_queue.put_nowait, bytes(indata))

    stream = sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=BLOCK_FRAMES,
        callback=audio_callback,
    )

    speaker = sd.RawOutputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
    )

    deepclient = AsyncDeepgramClient()

    def on_message(msg):
        if getattr(msg, "event", None) == "EndOfTurn" and msg.transcript:
            loop.call_soon_threadsafe(turn_queue.put_nowait, msg.transcript)

        if getattr(msg, "event", None) == "StartOfTurn":
            print("[barge] you started talking")
            if speaking[0] and current_turn[0] is not None:
                loop.call_soon_threadsafe(current_turn[0].cancel)

    def drain_play_queue():
        while not play_queue.empty():
            play_queue.get_nowait()
            play_queue.task_done()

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

        async def player():
            while True:
                pcm = await play_queue.get()
                await asyncio.to_thread(speaker.write, pcm)
                play_queue.task_done()

        async def run_turn(transcript):
            t_start = time.perf_counter()
            marks = {}

            memory = read_vault_note("Knowledge/Memory.md")
            system = SYSTEM_PROMPT + "\n\nWhat you know about Akai:\n" + memory

            print(f"\nYOU: {transcript}")
            history.append({"role": "user", "content": transcript})

            buf = SentenceBuffer()

            async with websockets.connect(ELEVEN_URL, additional_headers=headers) as ws:
                init = {"text": " ", "voice_settings": {"stability": 0.4, "similarity_boost": 0.8}}
                await ws.send(json.dumps(init))
                marks["socket_open"] = time.perf_counter()

                async def sender():
                    while True:
                        async with claude.messages.stream(
                            model=CLAUDE_MODEL,
                            max_tokens=200,
                            system=system,
                            messages=history,
                            tools=TOOLS,
                        ) as llm_stream:
                            async for text in llm_stream.text_stream:
                                if "first_token" not in marks:
                                    marks["first_token"] = time.perf_counter()
                                for chunk in buf.push(text):
                                    if "first_chunk" not in marks:
                                        marks["first_chunk"] = time.perf_counter()
                                    print(f"OMNI: {chunk}")
                                    await ws.send(json.dumps({"text": chunk, "flush": True}))
                            final = await llm_stream.get_final_message()
                            print("stop_reason:", final.stop_reason)

                            if final.stop_reason == "tool_use":
                                tool_results = []

                                for block in final.content:
                                    if block.type == "tool_use":
                                        print("tool:", block.name, block.id)

                                        result = "unknown tool"
                                        if block.name == "get_time":
                                            result = get_time()
                                        elif block.name == "read_vault_note":
                                            result = read_vault_note(block.input["filename"])
                                        print("tool result:", result[:200])

                                        tool_results.append({
                                            "type": "tool_result",
                                            "tool_use_id": block.id,
                                            "content": result,
                                        })

                                history.append({"role": "assistant", "content": final.content})
                                history.append({"role": "user", "content": tool_results})

                        if final.stop_reason != "tool_use":
                            break

                    for chunk in buf.flush():
                        print(f"OMNI: {chunk}")
                        await ws.send(json.dumps({"text": chunk, "flush": True}))
                    await ws.send(json.dumps({"text": ""}))
                    return final

                async def receiver():
                    async for raw in ws:
                        data = json.loads(raw)
                        if data.get("audio"):
                            if "first_audio" not in marks:
                                marks["first_audio"] = time.perf_counter()
                                speaking[0] = True
                            pcm = base64.b64decode(data["audio"])
                            for i in range(0, len(pcm), PLAY_SLICE):
                                play_queue.put_nowait(pcm[i:i + PLAY_SLICE])
                        if data.get("isFinal"):
                            break

                final, _ = await asyncio.gather(sender(), receiver())

            await play_queue.join()
            await asyncio.sleep(0.3)
            speaking[0] = False

            parts = []
            if "socket_open" in marks:
                parts.append(f"handshake {(marks['socket_open'] - t_start) * 1000:.0f}")
            if "first_token" in marks and "socket_open" in marks:
                parts.append(f"think {(marks['first_token'] - marks['socket_open']) * 1000:.0f}")
            if "first_chunk" in marks and "first_token" in marks:
                parts.append(f"chunk {(marks['first_chunk'] - marks['first_token']) * 1000:.0f}")
            if "first_audio" in marks and "first_chunk" in marks:
                parts.append(f"tts {(marks['first_audio'] - marks['first_chunk']) * 1000:.0f}")

            print("  [latency] " + " | ".join(parts))

            reply_text = ""
            for block in final.content:
                if block.type == "text":
                    reply_text = block.text
            history.append({"role": "assistant", "content": reply_text})

        async def converse():
            while True:
                transcript = await turn_queue.get()
                current_turn[0] = asyncio.create_task(run_turn(transcript))
                try:
                    await current_turn[0]
                except asyncio.CancelledError:
                    drain_play_queue()
                    print("[barge] turn cancelled")
                finally:
                    speaking[0] = False
                    current_turn[0] = None

        with stream, speaker:
            await asyncio.gather(conn.start_listening(), pump(), converse(), player())


try:
    asyncio.run(main())
except KeyboardInterrupt:
    print("\nOMNI out.")
    print(extract_memories())