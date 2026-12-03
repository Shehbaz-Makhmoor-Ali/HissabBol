from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote
from langchain_core.tools import tool

from db import supabase


@tool
def record_transaction(
    item_description: str,
    amount: float,
    tx_type: str,
    customer_name: Optional[str] = None,
) -> str:
    """
    Record a store financial transaction in Supabase and update customer udhaar balance if applicable.
    tx_type must be one of: 'cash_sale', 'udhaar_sale', 'udhaar_payment'.
    """
    valid_types = {"cash_sale", "udhaar_sale", "udhaar_payment"}
    clean_type = tx_type.strip().lower()
    if clean_type not in valid_types:
        clean_type = "cash_sale"

    numeric_amount = float(amount)
    customer_id = None
    updated_balance = None

    if customer_name and customer_name.strip():
        clean_name = customer_name.strip()
        existing = (
            supabase.table("customers")
            .select("*")
            .ilike("name", clean_name)
            .execute()
            .data
        )

        if existing:
            cust = existing[0]
            customer_id = cust["id"]
            current_bal = float(cust.get("udhaar_balance") or 0)
            if clean_type == "udhaar_sale":
                updated_balance = current_bal + numeric_amount
            elif clean_type == "udhaar_payment":
                updated_balance = max(0.0, current_bal - numeric_amount)
            else:
                updated_balance = current_bal

            supabase.table("customers").update(
                {"udhaar_balance": updated_balance}
            ).eq("id", customer_id).execute()
        else:
            initial_bal = numeric_amount if clean_type == "udhaar_sale" else 0.0
            inserted = (
                supabase.table("customers")
                .insert({"name": clean_name, "udhaar_balance": initial_bal})
                .select("*")
                .execute()
                .data
            )
            if inserted:
                customer_id = inserted[0]["id"]
                updated_balance = initial_bal

    tx_payload = {
        "customer_id": customer_id,
        "item_description": item_description.strip(),
        "amount": numeric_amount,
        "tx_type": clean_type,
    }
    supabase.table("transactions").insert(tx_payload).execute()

    if updated_balance is not None and customer_name:
        return (
            f"Recorded {clean_type} of PKR {numeric_amount:,.0f} ({item_description}). "
            f"{customer_name.strip()}'s updated udhaar balance is PKR {updated_balance:,.0f}."
        )
    return f"Recorded {clean_type} of PKR {numeric_amount:,.0f} for {item_description}."


@tool
def update_inventory(
    item_name: str,
    quantity_change: float,
    unit: str = "pcs",
    note: str = "Ledger update",
) -> str:
    """
    Update inventory stock for an item and log a permanent entry in stock_records.
    Use positive quantity_change to add stock (restock / parchi scan) and negative to deduct stock (sales).
    """
    clean_item = item_name.strip().lower()
    clean_unit = (unit or "pcs").strip().lower()
    delta = float(quantity_change)
    now_iso = datetime.now(timezone.utc).isoformat()

    existing = (
        supabase.table("inventory")
        .select("*")
        .ilike("item_name", clean_item)
        .execute()
        .data
    )

    if existing:
        row = existing[0]
        old_qty = float(row.get("quantity") or 0)
        new_qty = max(0.0, old_qty + delta)
        final_unit = clean_unit if unit and unit != "pcs" else (row.get("unit") or clean_unit)

        supabase.table("inventory").update(
            {
                "quantity": new_qty,
                "unit": final_unit,
                "updated_at": now_iso,
            }
        ).eq("id", row["id"]).execute()
    else:
        new_qty = max(0.0, delta)
        final_unit = clean_unit
        supabase.table("inventory").insert(
            {
                "item_name": clean_item,
                "quantity": new_qty,
                "unit": final_unit,
                "low_stock_threshold": 5,
                "updated_at": now_iso,
            }
        ).execute()

    movement_type = (
        "stock_in" if delta > 0 else ("stock_out" if delta < 0 else "adjustment")
    )

    try:
        supabase.table("stock_records").insert(
            {
                "item_name": clean_item,
                "movement_type": movement_type,
                "quantity_change": delta,
                "unit": final_unit,
                "balance_after": new_qty,
                "note": (note or movement_type.replace("_", " ").title()).strip(),
            }
        ).execute()
    except Exception:
        # Keeps inventory updates working even if stock_records table is not created yet
        pass

    sign = "+" if delta > 0 else ""
    return (
        f"Stock updated for {clean_item}: {sign}{delta:g} {final_unit} "
        f"(Current stock: {new_qty:g} {final_unit})."
    )


@tool
def get_khata_summary() -> str:
    """
    Retrieve a complete summary of customer udhaar receivables, cash sales, low-stock items, and recent stock movements.
    """
    customers = (
        supabase.table("customers")
        .select("*")
        .order("udhaar_balance", desc=True)
        .execute()
        .data
        or []
    )
    transactions = (
        supabase.table("transactions")
        .select("*")
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    inventory = (
        supabase.table("inventory")
        .select("*")
        .order("item_name", desc=False)
        .execute()
        .data
        or []
    )

    total_udhaar = sum(float(c.get("udhaar_balance") or 0) for c in customers)
    total_cash = sum(
        float(t.get("amount") or 0)
        for t in transactions
        if t.get("tx_type") == "cash_sale"
    )
    low_stock = [
        f"{i['item_name']} ({i['quantity']} {i.get('unit', 'pcs')})"
        for i in inventory
        if float(i.get("quantity") or 0) <= float(i.get("low_stock_threshold") or 5)
    ]
    top_debtors = [
        f"{c['name']}: PKR {float(c['udhaar_balance']):,.0f}"
        for c in customers[:5]
        if float(c.get("udhaar_balance") or 0) > 0
    ]

    return (
        f"Total Udhaar Receivable: PKR {total_udhaar:,.0f} | "
        f"Total Cash Sales: PKR {total_cash:,.0f} | "
        f"Top Debtors: {', '.join(top_debtors) if top_debtors else 'None'} | "
        f"Low Stock Alerts: {', '.join(low_stock) if low_stock else 'None'}"
    )


@tool
def draft_whatsapp_reminder(customer_name: str) -> str:
    """
    Look up a customer's current udhaar balance and generate a polite Roman Urdu WhatsApp reminder link.
    """
    clean_name = customer_name.strip()
    existing = (
        supabase.table("customers")
        .select("*")
        .ilike("name", clean_name)
        .execute()
        .data
    )

    if not existing:
        return f"{clean_name} ka koi udhaar record nahi mila."

    cust = existing[0]
    balance = float(cust.get("udhaar_balance") or 0)
    if balance <= 0:
        return f"{cust['name']} ka koi udhaar baqi nahi hai (Balance: PKR 0)."

    msg = (
        f"Assalam-o-Alaikum {cust['name']} bhai, umeed hai aap khairiyat se honge. "
        f"Aap ka Rs. {balance:,.0f} ka khata balance baqi hai. "
        f"Meharbani farma kar jald adaigi kar dein. Shukriya — HisaabBol Kiryana Store"
    )
    wa_url = f"https://wa.me/?text={quote(msg)}"
    return f"{cust['name']} (PKR {balance:,.0f}) ke liye WhatsApp reminder tayyar hai: {wa_url}"