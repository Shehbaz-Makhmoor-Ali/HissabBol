# HisaabBol (حساب بول) — AI Voice Khata & Retail Inventory OS

**HisaabBol** is a multimodal, voice-first financial ledger and inventory operating system built for Pakistani *kiryana* (neighborhood grocery) retailers for the **DevFest Pakistan 2026 Buildathon**.

Shopkeepers can record credit sales (*udhaar*), cash sales (*naqad bikri*), credit recoveries (*wapsi*), and wholesale stock purchases (*maal khareed*) by speaking in **Urdu, Punjabi, or English**, typing natural-language entries, or snapping photos of handwritten supplier *parchis*—all synced in real time to an institutional fintech ledger.

---

## Core Capabilities

* **Multimodal AI Munshi (Voice, Text & Vision *Parchi* Scanner):** Powered by **Gemini 2.5 Flash** and **LangGraph**, the agent transcribes Urdu/Punjabi voice notes (`MediaRecorder` audio), parses Roman Urdu text commands, and reads handwritten or printed supplier bills (`image/*`) to extract line items and restock inventory automatically.
* **Commercial Receivables (*Khata*) & Credit Guardrails:** Tracks customer balances with configurable *udhaar* credit limits (defaulting to `PKR 10,000`), real-time utilization progress bars, and automated risk alerts when a credit sale exceeds a customer's approved limit.
* **Customer Account Drawer & Printable Statements:** Slide-over customer profiles featuring Pakistani mobile number normalization (`03XX-XXXXXXX` to `923XXXXXXXXX`), one-click pre-filled Roman Urdu WhatsApp payment reminders (`wa.me`), itemized transaction histories, and print-ready Khata statements.
* **Inventory Valuation & Full Stock Audit Log (`stock_records`):** Maintains live SKU stock levels with low-stock reorder thresholds alongside an immutable `stock_records` movement log (`stock_in` / `stock_out` deltas, running balances, and source notes) with `.CSV` export.
* **Wholesale Purchases & Cashflow Analytics:** Logs wholesale stock-in expenses (`stock_purchase`), calculates **Net Cash Drawer** (`Cash Sales + Udhaar Receipts − Wholesale Purchases`), and renders interactive cashflow volume charts via **Chart.js**.
* **End-of-Day Closing (Z-Report) & One-Click Rollback:** Reconciles daily or cumulative drawer cash against physical *galla* cash counts (computing over/short variance), generates shareable WhatsApp closing reports, and supports one-click reversal (`POST /api/transactions/undo`) of the latest entry.

---

## Architecture & Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **LLM & Orchestration** | Gemini 2.5 Flash, LangGraph (`create_react_agent`), LangChain | Multimodal audio/image/text reasoning and database tool execution |
| **Backend API** | Python, FastAPI, Uvicorn, Pydantic | REST endpoints for multimodal commands, ledger queries, and rollbacks |
| **Database** | Supabase (PostgreSQL) | Persistent storage for `customers`, `transactions`, `inventory`, and `stock_records` |
| **Frontend Ledger** | HTML5, Tailwind CSS, Lucide Icons, Chart.js, Web Speech API | Institutional fintech UI, live audio recording, Urdu TTS playback, and CSV/print exports |

---

## Project Structure

```text
HissabBol/
├── backend/
│   ├── main.py              # FastAPI server, CORS config, /api/command, /api/dashboard, /undo
│   ├── agent.py             # LangGraph ReAct agent & multimodal Gemini 2.5 Flash runner
│   ├── tools.py             # Database tools (transactions, stock_records, credit limits, WhatsApp)
│   ├── db.py                # Supabase client initialization
│   ├── requirements.txt     # Python dependencies
│   └── .env                 # Environment variables (ignored by Git)
├── frontend/
│   └── index.html           # Single-file commercial Khata dashboard & modals
├── .gitignore
└── README.md