# Phase 0: Verifiy Enviornment 
import os
from dotenv import load_dotenv
from anthropic import Anthropic
load_dotenv()

client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

response = client.messages.create(
    model="claude-sonnet-5",
    max_tokens=200,
    messages=[
        {"role": "user", "content": "Relay with one sentence comfirming you're working."}
    ]
)
print(response)

# Phase 1: 
