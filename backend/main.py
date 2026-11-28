from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from agent import run_agent
from db import supabase

app = FastAPI(title="HisaabBol API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/command")
async def handle_command(
    text: str | None = Form(default=None),
    audio: UploadFile | None = File(default=None),
):
    audio_bytes = await audio.read() if audio else None
    mime_type = audio.content_type if audio and audio.content_type else "audio/webm"
    reply = run_agent(text=text, audio_bytes=audio_bytes, mime_type=mime_type)
    return {"reply": reply}


@app.get("/api/dashboard")
def get_dashboard():
    customers = (
        supabase.table("customers")
        .select("*")
        .order("udhaar_balance", desc=True)
        .execute()
        .data
    )
    inventory = (
        supabase.table("inventory")
        .select("*")
        .order("quantity", desc=False)
        .execute()
        .data
    )
    transactions = (
        supabase.table("transactions")
        .select("*")
        .order("created_at", desc=True)
        .limit(15)
        .execute()
        .data
    )
    return {
        "customers": customers,
        "inventory": inventory,
        "transactions": transactions,
    }