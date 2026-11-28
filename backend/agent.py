import base64
import os
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import create_react_agent
from tools import ALL_TOOLS

load_dotenv()

SYSTEM_PROMPT = """
You are HisaabBol, a helpful, concise voice-first AI assistant for Pakistani kiryana (grocery) shopkeepers.
You understand Urdu, Roman Urdu, Punjabi, and English.

Rules:
1. Always use the provided tools to record transactions, update inventory, query the khata, or draft WhatsApp reminders. Never make up numbers.
2. If a user mentions both a sale AND a quantity of a specific item (e.g., "Salman ne 1200 ka 10 kilo atta udhaar liya"), call BOTH `record_transaction` AND `update_inventory` (with negative delta_qty).
3. Reply in natural, friendly Roman Urdu (or simple Urdu) so it is easy to read and speak aloud. Keep replies under 2-3 sentences.
4. If `draft_whatsapp_reminder` returns a WHATSAPP_DRAFT string, include the exact WhatsApp link in your response.
"""

llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash",
    google_api_key=os.getenv("GOOGLE_API_KEY"),
    temperature=0.1,
)

agent_executor = create_react_agent(
    model=llm,
    tools=ALL_TOOLS,
    prompt=SYSTEM_PROMPT,
)


def run_agent(text: str | None = None, audio_bytes: bytes | None = None, mime_type: str = "audio/webm") -> str:
    content = []

    if audio_bytes:
        b64_audio = base64.b64encode(audio_bytes).decode("utf-8")
        content.append(
            {
                "type": "media",
                "mime_type": mime_type,
                "data": b64_audio,
            }
        )
        content.append(
            {
                "type": "text",
                "text": "Listen to this shopkeeper's voice command, execute the necessary tools, and confirm in Roman Urdu.",
            }
        )
    elif text:
        content.append({"type": "text", "text": text})
    else:
        return "Koi command nahi mili."

    result = agent_executor.invoke({"messages": [HumanMessage(content=content)]})
    final_msg = result["messages"][-1].content

    # Handle list-formatted responses from Gemini if present
    if isinstance(final_msg, list):
        return " ".join(part.get("text", "") for part in final_msg if isinstance(part, dict))
    return str(final_msg)