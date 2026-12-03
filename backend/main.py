from typing import Optional
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from agent import run_agent
from db import supabase

load_dotenv()

app = FastAPI(title="HisaabBol API", version="0.2.0")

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
    text: Optional[str] = Form(None),
    audio: Optional[UploadFile] = File(None),
    image: Optional[UploadFile] = File(None),
):
    audio_bytes = None
    mime_type = None
    if audio and audio.filename:
        raw_audio = await audio.read()
        if raw_audio:
            audio_bytes = raw_audio
            mime_type = audio.content_type or "audio/webm"

    image_bytes = None
    image_mime_type = None
    if image and image.filename:
        raw_image = await image.read()
        if raw_image:
            image_bytes = raw_image
            image_mime_type = image.content_type or "image/jpeg"

    if not (text and text.strip()) and not audio_bytes and not image_bytes:
        raise HTTPException(
            status_code=400,
            detail="Provide text, audio, or an invoice image.",
        )

    reply = run_agent(
        text=text,
        audio_bytes=audio_bytes,
        mime_type=mime_type,
        image_bytes=image_bytes,
        image_mime_type=image_mime_type,
    )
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
        .order("item_name", desc=False)
        .execute()
        .data
    )
    transactions = (
        supabase.table("transactions")
        .select("*")
        .order("created_at", desc=True)
        .execute()
        .data
    )

    try:
        stock_records = (
            supabase.table("stock_records")
            .select("*")
            .order("created_at", desc=True)
            .limit(100)
            .execute()
            .data
        )
    except Exception:
        stock_records = []

    return {
        "customers": customers or [],
        "inventory": inventory or [],
        "transactions": transactions or [],
        "stock_records": stock_records or [],
    }