from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from langchain_core.tools import tool
from db import supabase


@tool
def record_transaction(
    item_description: str,
    amount: float,
    tx_type: str,
    customer_name: str = "Walk-in",
) -> str:
    """
    Record a cash sale, udhaar (credit) sale, or udhaar payment received.
    tx_type MUST be one of: 'cash_sale', 'udhaar_sale', 'udhaar_payment'.
    """
    valid_types = {"cash_sale", "udhaar_sale", "udhaar_payment"}
    if tx_type not in valid_types:
        return f"Invalid tx_type. Must be one of {valid_types}."

    customer_id = None
    new_balance = 0.0

    if customer_name and customer_name.lower() != "walk-in":
        res = (
            supabase.table("customers")
            .select("*")
            .ilike("name", customer_name.strip())
            .execute()
        )
        if res.data:
            customer = res.data[0]
            customer_id = customer["id"]
            current_bal = float(customer["udhaar_balance"])
        else:
            created = (
                supabase.table("customers")
                .insert({"name": customer_name.strip(), "udhaar_balance": 0})
                .execute()
            )
            customer_id = created.data[0]["id"]
            current_bal = 0.0

        if tx_type == "udhaar_sale":
            new_balance = current_bal + amount
        elif tx_type == "udhaar_payment":
            new_balance = max(0.0, current_bal - amount)
        else:
            new_balance = current_bal

        supabase.table("customers").update(
            {"udhaar_balance": new_balance, "updated_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", customer_id).execute()

    supabase.table("transactions").insert(
        {
            "customer_id": customer_id,
            "item_description": item_description,
            "amount": amount,
            "tx_type": tx_type,
        }
    ).execute()

    return (
        f"Recorded {tx_type} of Rs. {amount:.0f} for '{item_description}' "
        f"(Customer: {customer_name}, Updated Udhaar Balance: Rs. {new_balance:.0f})."
    )


@tool
def update_inventory(item_name: str, delta_qty: float, unit: str = "pcs") -> str:
    """
    Update stock quantity for an item. Use negative delta_qty for sales (e.g., -10)
    and positive delta_qty for restocking (e.g., +20).
    """
    res = (
        supabase.table("inventory")
        .select("*")
        .ilike("item_name", item_name.strip())
        .execute()
    )

    if res.data:
        item = res.data[0]
        new_qty = max(0.0, float(item["quantity"]) + delta_qty)
        threshold = float(item["low_stock_threshold"])
        supabase.table("inventory").update(
            {"quantity": new_qty, "updated_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", item["id"]).execute()
    else:
        new_qty = max(0.0, delta_qty)
        threshold = 5.0
        supabase.table("inventory").insert(
            {
                "item_name": item_name.strip(),
                "quantity": new_qty,
                "unit": unit,
                "low_stock_threshold": threshold,
            }
        ).execute()

    alert = " [LOW STOCK ALERT]" if new_qty <= threshold else ""
    return f"Inventory updated: {item_name} is now {new_qty} {unit}.{alert}"


@tool
def query_khata(query_type: str, customer_name: str = "") -> str:
    """
    Query the shop's ledger.
    query_type MUST be one of: 'today_sales', 'customer_balance', 'top_udhaar', 'low_stock'.
    """
    if query_type == "today_sales":
        start_of_day = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        res = (
            supabase.table("transactions")
            .select("amount, tx_type")
            .gte("created_at", start_of_day)
            .execute()
        )
        cash = sum(float(r["amount"]) for r in res.data if r["tx_type"] == "cash_sale")
        udhaar = sum(float(r["amount"]) for r in res.data if r["tx_type"] == "udhaar_sale")
        collected = sum(float(r["amount"]) for r in res.data if r["tx_type"] == "udhaar_payment")
        return (
            f"Today's Summary -> Cash Sales: Rs. {cash:.0f}, "
            f"Udhaar Sales: Rs. {udhaar:.0f}, Udhaar Collected: Rs. {collected:.0f}."
        )

    if query_type == "customer_balance" and customer_name:
        res = (
            supabase.table("customers")
            .select("name, udhaar_balance")
            .ilike("name", f"%{customer_name.strip()}%")
            .execute()
        )
        if not res.data:
            return f"No customer found matching '{customer_name}'."
        c = res.data[0]
        return f"{c['name']} has an udhaar balance of Rs. {float(c['udhaar_balance']):.0f}."

    if query_type == "top_udhaar":
        res = (
            supabase.table("customers")
            .select("name, udhaar_balance")
            .gt("udhaar_balance", 0)
            .order("udhaar_balance", desc=True)
            .limit(5)
            .execute()
        )
        if not res.data:
            return "No pending udhaar balances."
        lines = [f"{r['name']}: Rs. {float(r['udhaar_balance']):.0f}" for r in res.data]
        return "Top Udhaar Balances: " + ", ".join(lines)

    if query_type == "low_stock":
        res = supabase.table("inventory").select("*").execute()
        low = [
            f"{r['item_name']} ({r['quantity']} {r['unit']})"
            for r in res.data
            if float(r["quantity"]) <= float(r["low_stock_threshold"])
        ]
        return "Low stock items: " + (", ".join(low) if low else "None.")

    return "Unsupported query_type."


@tool
def draft_whatsapp_reminder(customer_name: str) -> str:
    """
    Generate a polite Urdu/Roman-Urdu WhatsApp payment reminder link for a customer.
    """
    res = (
        supabase.table("customers")
        .select("name, phone, udhaar_balance")
        .ilike("name", f"%{customer_name.strip()}%")
        .execute()
    )
    if not res.data:
        return f"Customer '{customer_name}' not found."

    c = res.data[0]
    bal = float(c["udhaar_balance"])
    if bal <= 0:
        return f"{c['name']} has no pending udhaar balance."

    msg = (
        f"Assalam-o-Alaikum {c['name']} bhai, umeed hai aap khairiyat se honge. "
        f"Aap ka Rs. {bal:.0f} ka khata baqi hai. Meherbani farma kar waqt milne par "
        f"ada kar dein. Shukriya!"
    )
    phone = (c.get("phone") or "").replace("+", "").replace(" ", "")
    wa_link = f"https://wa.me/{phone}?text={quote(msg)}"
    return f"WHATSAPP_DRAFT|{c['name']}|{bal:.0f}|{wa_link}|{msg}"


ALL_TOOLS = [
    record_transaction,
    update_inventory,
    query_khata,
    draft_whatsapp_reminder,
]