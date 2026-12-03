import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote
from langchain_core.tools import tool

from db import supabase

DEFAULT_CREDIT_LIMIT = 10000.0


def _normalize_pk_phone(phone: Optional[str]) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D", "", str(phone))
    if digits.startswith("03") and len(digits) == 11:
        return "92" + digits[1:]
    if digits.startswith("3") and len(digits) == 10:
        return "92" + digits
    if digits.startswith("92") and len(digits) >= 12:
        return digits
    return digits


@tool
def record_transaction(
    item_description: str,
    amount: float,
    tx_type: str,
    customer_name: Optional[str] = None,
) -> str:
    """
    Record a customer or retail sale transaction in Supabase, update customer udhaar balance,
    and check whether the customer's credit limit has been exceeded.
    tx_type must be one of: 'cash_sale', 'udhaar_sale', 'udhaar_payment'.
    """
    valid_types = {"cash_sale", "udhaar_sale", "udhaar_payment"}
    clean_type = tx_type.strip().lower()
    if clean_type not in valid_types:
        clean_type = "cash_sale"

    numeric_amount = float(amount)
    customer_id = None
    updated_balance = None
    credit_limit = DEFAULT_CREDIT_LIMIT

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
            credit_limit = float(
                cust.get("credit_limit")
                if cust.get("credit_limit") is not None
                else DEFAULT_CREDIT_LIMIT
            )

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
                .insert(
                    {
                        "name": clean_name,
                        "udhaar_balance": initial_bal,
                        "credit_limit": DEFAULT_CREDIT_LIMIT,
                    }
                )
                .select("*")
                .execute()
                .data
            )
            if inserted:
                customer_id = inserted[0]["id"]
                updated_balance = initial_bal
                credit_limit = float(inserted[0].get("credit_limit") or DEFAULT_CREDIT_LIMIT)

    tx_payload = {
        "customer_id": customer_id,
        "item_description": item_description.strip(),
        "amount": numeric_amount,
        "tx_type": clean_type,
    }
    supabase.table("transactions").insert(tx_payload).execute()

    if updated_balance is not None and customer_name:
        warning_suffix = ""
        if clean_type == "udhaar_sale" and credit_limit > 0 and updated_balance > credit_limit:
            over_by = updated_balance - credit_limit
            warning_suffix = (
                f" [CREDIT LIMIT ALERT: {customer_name.strip()}'s balance PKR {updated_balance:,.0f} "
                f"exceeds their PKR {credit_limit:,.0f} credit limit by PKR {over_by:,.0f}!]"
            )
        return (
            f"Recorded {clean_type} of PKR {numeric_amount:,.0f} ({item_description}). "
            f"{customer_name.strip()}'s updated udhaar balance is PKR {updated_balance:,.0f} "
            f"(Limit: PKR {credit_limit:,.0f}).{warning_suffix}"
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
    Update inventory stock quantity for an item and log an entry in stock_records without recording a financial expense.
    Use positive quantity_change to add stock and negative to deduct stock.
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
        pass

    sign = "+" if delta > 0 else ""
    return (
        f"Stock updated for {clean_item}: {sign}{delta:g} {final_unit} "
        f"(Current stock: {new_qty:g} {final_unit})."
    )


@tool
def record_stock_purchase(
    item_name: str,
    quantity: float,
    total_cost: float,
    unit: str = "pcs",
    supplier_name: Optional[str] = None,
) -> str:
    """
    Record a wholesale stock purchase (maal khareed): adds stock to inventory, logs a stock_in record,
    and records a 'stock_purchase' expense transaction in the general ledger.
    """
    clean_item = item_name.strip().lower()
    clean_unit = (unit or "pcs").strip().lower()
    qty = abs(float(quantity))
    cost = abs(float(total_cost))
    supplier_label = f" from {supplier_name.strip()}" if supplier_name and supplier_name.strip() else ""
    note_text = f"Wholesale purchase{supplier_label} (PKR {cost:,.0f})"

    stock_msg = update_inventory.invoke(
        {
            "item_name": clean_item,
            "quantity_change": qty,
            "unit": clean_unit,
            "note": note_text,
        }
    )

    desc = f"Wholesale: {qty:g} {clean_unit} {clean_item}{supplier_label}"
    supabase.table("transactions").insert(
        {
            "customer_id": None,
            "item_description": desc,
            "amount": cost,
            "tx_type": "stock_purchase",
        }
    ).execute()

    return f"Wholesale purchase recorded: {desc} for PKR {cost:,.0f}. {stock_msg}"


@tool
def update_customer_phone(customer_name: str, phone: str) -> str:
    """
    Save or update a customer's mobile phone number (e.g., 03001234567) in the Khata directory.
    """
    clean_name = customer_name.strip()
    clean_phone = phone.strip()
    existing = (
        supabase.table("customers")
        .select("*")
        .ilike("name", clean_name)
        .execute()
        .data
    )

    if existing:
        cust = existing[0]
        supabase.table("customers").update({"phone": clean_phone}).eq(
            "id", cust["id"]
        ).execute()
        return f"{cust['name']} ka mobile number ({clean_phone}) khata directory mein save ho gaya hai."

    supabase.table("customers").insert(
        {
            "name": clean_name,
            "udhaar_balance": 0,
            "phone": clean_phone,
            "credit_limit": DEFAULT_CREDIT_LIMIT,
        }
    ).execute()
    return f"Naya khata account {clean_name} mobile number ({clean_phone}) ke sath bana diya gaya hai."


@tool
def set_customer_credit_limit(customer_name: str, credit_limit: float) -> str:
    """
    Set or update a customer's maximum allowed udhaar credit limit in PKR.
    """
    clean_name = customer_name.strip()
    limit_val = max(0.0, float(credit_limit))
    existing = (
        supabase.table("customers")
        .select("*")
        .ilike("name", clean_name)
        .execute()
        .data
    )

    if existing:
        cust = existing[0]
        supabase.table("customers").update({"credit_limit": limit_val}).eq(
            "id", cust["id"]
        ).execute()
        curr_bal = float(cust.get("udhaar_balance") or 0)
        return (
            f"{cust['name']} ki udhaar credit limit PKR {limit_val:,.0f} set kar di gayi hai "
            f"(Current balance: PKR {curr_bal:,.0f})."
        )

    supabase.table("customers").insert(
        {
            "name": clean_name,
            "udhaar_balance": 0,
            "credit_limit": limit_val,
        }
    ).execute()
    return f"Naya khata account {clean_name} PKR {limit_val:,.0f} credit limit ke sath bana diya gaya hai."


@tool
def get_khata_summary() -> str:
    """
    Retrieve a complete financial and inventory summary including udhaar receivables, cash sales,
    wholesale purchases, net cash drawer, credit limit risk alerts, and low-stock alerts.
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
    total_receipts = sum(
        float(t.get("amount") or 0)
        for t in transactions
        if t.get("tx_type") == "udhaar_payment"
    )
    total_purchases = sum(
        float(t.get("amount") or 0)
        for t in transactions
        if t.get("tx_type") == "stock_purchase"
    )
    net_cash = (total_cash + total_receipts) - total_purchases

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
    over_limit = [
        f"{c['name']} (PKR {float(c['udhaar_balance']):,.0f} / Limit PKR {float(c.get('credit_limit') or DEFAULT_CREDIT_LIMIT):,.0f})"
        for c in customers
        if float(c.get("udhaar_balance") or 0) > float(c.get("credit_limit") or DEFAULT_CREDIT_LIMIT)
    ]

    return (
        f"Total Udhaar Receivable: PKR {total_udhaar:,.0f} | "
        f"Cash Sales: PKR {total_cash:,.0f} | "
        f"Udhaar Receipts: PKR {total_receipts:,.0f} | "
        f"Wholesale Purchases: PKR {total_purchases:,.0f} | "
        f"Net Cash Drawer: PKR {net_cash:,.0f} | "
        f"Credit Limit Exceeded: {', '.join(over_limit) if over_limit else 'None'} | "
        f"Top Debtors: {', '.join(top_debtors) if top_debtors else 'None'} | "
        f"Low Stock Alerts: {', '.join(low_stock) if low_stock else 'None'}"
    )


@tool
def draft_whatsapp_reminder(customer_name: str) -> str:
    """
    Look up a customer's current udhaar balance and phone number to generate a polite Roman Urdu WhatsApp reminder link.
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
    wa_phone = _normalize_pk_phone(cust.get("phone"))
    wa_url = (
        f"https://wa.me/{wa_phone}?text={quote(msg)}"
        if wa_phone
        else f"https://wa.me/?text={quote(msg)}"
    )
    target_note = f" ({cust['phone']})" if wa_phone else ""
    return f"{cust['name']}{target_note} — PKR {balance:,.0f} ke liye WhatsApp notice tayyar hai: {wa_url}"