from datetime import datetime
from typing import Optional
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agent import run_agent
from db import supabase

load_dotenv()

app = FastAPI(title="HisaabBol API", version="0.5.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CustomerUpdate(BaseModel):
    phone: Optional[str] = None
    notes: Optional[str] = None
    credit_limit: Optional[float] = None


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


@app.post("/api/transactions/undo")
def undo_last_transaction():
    latest_res = (
        supabase.table("transactions")
        .select("*")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    if not latest_res.data:
        raise HTTPException(
            status_code=404,
            detail="No journal entries available to undo.",
        )

    tx = latest_res.data[0]
    tx_type = tx.get("tx_type")
    amount = float(tx.get("amount") or 0)
    customer_id = tx.get("customer_id")

    if customer_id and tx_type in {"udhaar_sale", "udhaar_payment"}:
        cust_res = (
            supabase.table("customers")
            .select("*")
            .eq("id", customer_id)
            .execute()
        )
        if cust_res.data:
            cust = cust_res.data[0]
            curr_bal = float(cust.get("udhaar_balance") or 0)
            if tx_type == "udhaar_sale":
                restored_bal = max(0.0, curr_bal - amount)
            else:
                restored_bal = curr_bal + amount

            supabase.table("customers").update(
                {"udhaar_balance": restored_bal}
            ).eq("id", customer_id).execute()

    if tx_type == "stock_purchase":
        try:
            stock_res = (
                supabase.table("stock_records")
                .select("*")
                .eq("movement_type", "stock_in")
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            if stock_res.data:
                rec = stock_res.data[0]
                tx_dt = datetime.fromisoformat(str(tx["created_at"]).replace("Z", "+00:00"))
                rec_dt = datetime.fromisoformat(str(rec["created_at"]).replace("Z", "+00:00"))
                if abs((tx_dt - rec_dt).total_seconds()) <= 20:
                    inv_res = (
                        supabase.table("inventory")
                        .select("*")
                        .ilike("item_name", rec["item_name"])
                        .execute()
                    )
                    if inv_res.data:
                        inv_row = inv_res.data[0]
                        reverted_qty = max(
                            0.0,
                            float(inv_row.get("quantity") or 0) - float(rec.get("quantity_change") or 0),
                        )
                        supabase.table("inventory").update(
                            {"quantity": reverted_qty}
                        ).eq("id", inv_row["id"]).execute()

                    supabase.table("stock_records").delete().eq("id", rec["id"]).execute()
        except Exception:
            pass

    supabase.table("transactions").delete().eq("id", tx["id"]).execute()

    return {
        "status": "undone",
        "undone_transaction": tx,
        "message": f"Reversed {tx_type} of PKR {amount:,.0f} ({tx.get('item_description', '')}).",
    }


@app.patch("/api/customers/{customer_id}")
def update_customer_profile(customer_id: str, payload: CustomerUpdate):
    update_data = {}
    if payload.phone is not None:
        update_data["phone"] = payload.phone.strip()
    if payload.notes is not None:
        update_data["notes"] = payload.notes.strip()
    if payload.credit_limit is not None:
        update_data["credit_limit"] = max(0.0, float(payload.credit_limit))

    if not update_data:
        raise HTTPException(status_code=400, detail="No fields provided to update.")

    res = (
        supabase.table("customers")
        .update(update_data)
        .eq("id", customer_id)
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return {"customer": res.data[0]}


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