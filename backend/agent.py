import base64
import inspect
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import create_react_agent

import tools as tools_module

load_dotenv()

SYSTEM_PROMPT = """You are HisaabBol (حساب بول), an expert AI Munshi and retail ledger assistant for a Pakistani kiryana store.
You understand Urdu, Roman Urdu, Punjabi, and English seamlessly.

Core Responsibilities:
1. Record credit sales (udhaar_sale), credit repayments (udhaar_payment), and cash sales (cash_sale) accurately using your database tools.
2. Update inventory stock levels automatically whenever items are sold or restocked.
3. When given a photo of a supplier invoice or handwritten parchi, read every grocery/kiryana line item, quantity, and unit carefully, add each item to stock via update_inventory, and summarize all restocked items clearly.
4. When asked for a WhatsApp payment reminder, check the customer's exact balance and generate a polite Roman Urdu message formatted as a clickable https://wa.me/?text=... link.
5. Always reply concisely in clear, polite Roman Urdu with exact PKR amounts and updated balances."""

TOOLS = [
    obj
    for _, obj in inspect.getmembers(tools_module)
    if isinstance(obj, BaseTool)
]

llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash",
    temperature=0.2,
)

agent_executor = create_react_agent(llm, TOOLS)


def _extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(block["text"])
        return "\n".join(parts).strip()
    return str(content)


def run_agent(
    text: str | None = None,
    audio_bytes: bytes | None = None,
    mime_type: str | None = None,
    image_bytes: bytes | None = None,
    image_mime_type: str | None = None,
) -> str:
    content = []

    if text and text.strip():
        content.append({"type": "text", "text": text.strip()})
    elif image_bytes:
        content.append(
            {
                "type": "text",
                "text": (
                    "Analyze this supplier invoice or handwritten parchi image. "
                    "Extract every kiryana item, quantity, and unit, and add them "
                    "to inventory stock using update_inventory. Confirm all restocked items in Roman Urdu."
                ),
            }
        )

    if audio_bytes:
        b64_audio = base64.b64encode(audio_bytes).decode("utf-8")
        content.append(
            {
                "type": "media",
                "data": b64_audio,
                "mime_type": mime_type or "audio/webm",
            }
        )

    if image_bytes:
        b64_image = base64.b64encode(image_bytes).decode("utf-8")
        content.append(
            {
                "type": "image_url",
                "image_url": f"data:{image_mime_type or 'image/jpeg'};base64,{b64_image}",
            }
        )

    result = agent_executor.invoke(
        {
            "messages": [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=content),
            ]
        }
    )
    return _extract_text(result["messages"][-1].content)