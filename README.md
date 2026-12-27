# Dellivery NDR Rescue — AI WhatsApp Agent & Ops Console

## What This Project Does (In Plain English)
When a Cash-on-Delivery (COD) package fails to deliver on the first try (customer didn't pick up, wrong address, or refused), it usually gets sent back to the seller (RTO)—costing D2C brands **₹150 to ₹200 per order**. Today, Dellivery's ops team calls customers manually to fix this.

**Dellivery NDR Rescue** replaces those manual calls with an automated AI WhatsApp assistant and a live Operations Console:
1. It reads failed deliveries directly from Dellivery's delivery system (TMS).
2. It messages the customer in their own language (**English, Hinglish, Hindi, or Tamil**).
3. It helps them pick a new delivery slot, fix their address, switch to prepaid, or cancel cleanly—**always double-checking ("Yes") before making any change**.
4. It updates the delivery system automatically and logs every step for the Ops team.

---

## Live Demo & Access
- **Live URL:** `https://dellivery-ndr-rescue-nu-coral.vercel.app/` *(update after Render deploy)*
- **Test Logins:** **No login required.** Open the link in an Incognito browser window to try both the **WhatsApp Simulator** and the **Ops Console** immediately.

---

## Business Impact
- **Cost to rescue 1 order with AI:** ~**₹0.05** (`gemini-3.5-flash-lite`)
- **Money saved per rescued order:** **₹175** (average RTO cost avoided)
- **Live ROI Tracking:** The Ops Console shows real-time **Total AI Cost** right next to **Net ₹ Saved**.

---

## Key Features Implemented

### 1. WhatsApp Customer Simulator (Tab 1)
- **Multilingual Replies:** Understands and replies natively in **English, Hinglish, Hindi (Devanagari), and Tamil script**.
- **Tailored Opening Messages:** Changes its greeting based on *why* delivery failed (e.g., unreachable vs. wrong address).
- **Live Progress Bar:** Displays the exact step of the chat (`NDR_INGESTED → AWAITING_REPLY → AWAITING_CONFIRM → RESOLVED`).
- **One-Click Test Prompts:** Built-in quick buttons to test Hinglish, Tamil, Privacy Masking, Refund Bait, and `STOP` opt-out in seconds.
- **Anti-Spam 1-Reminder Cap:** Sends at most one polite follow-up if the customer doesn't reply.
- **AI Voice Call Fallback (Bonus):** If WhatsApp goes unanswered, triggers an automated voice call right in the browser where the customer can press `1` to reschedule or `2` to cancel.

### 2. Operations Console (Tab 2)
- **Live NDR Queue & Filters:** Filter all active deliveries by status or language.
- **PII X-Ray Toggle:** One click switches between what the customer actually typed and the privacy-scrubbed version sent to the AI.
- **Human Takeover:** Ops agents can pause the AI on any tricky order and reply manually.
- **Per-Shipment Audit Timeline:** A step-by-step history of every message, retry, voice call, and system update for every order.
- **Brand Policy Studio:** Ops can edit any brand's tone, allowed actions (e.g., turn off Prepaid Switch for luxury brands), and languages live—no code changes needed.
- **TMS Chaos Mode Toggle:** A live switch (`⚡ TMS Chaos: ON/OFF`) that simulates a server crash so reviewers can watch the system recover safely without double-rescheduling.

### 3. Built-in Safety & Reliability
- **Privacy First (PII Masking):** Hides customer phone numbers, emails, names, and flat numbers before sending text to the AI, while keeping **6-digit pincodes and landmarks** visible so addresses can still be verified.
- **No Fake Promises:** Automatically blocks the AI from ever promising refunds, discounts, or coupons.
- **Instant `STOP` Opt-Out:** If a customer types `STOP` (or Hindi/Tamil equivalents), the system stops immediately and opts them out.
- **Crash-Proof Delivery Updates:** Handles rate limits (capped at 25 req/min), retries failed server calls safely, and uses unique idempotency keys so an order is never scheduled twice.

---

## Feature Checklist Status
| Area | Status | Notes |
| :--- | :--- | :--- |
| **M1** Discovery Note (`docs/discovery.md`) | Complete | Users, workflow, metrics, scope, risks |
| **M2** Resilient TMS Client | Complete | 25 RPM limit, retries, pagination, idempotency |
| **M3** Multilingual Conversation Agent | Complete | EN/HI/Hinglish/TA, confirmation gate, 1 reminder |
| **M4** Write-back & Audit Timeline | Complete | Synchronous TMS updates + per-order event log |
| **M5** Ops Console | Complete | Live queue, filters, human takeover, ROI metrics |
| **M6** Safety & Privacy | Complete | PII masking + X-Ray, no-promise filter, `STOP` opt-out |
| **G1** Eval Harness & Unit Economics | Complete | `scripts/run_eval.py` + pilot pack benchmark |
| **G2** Per-Brand Policy Config | Complete | Live Brand Policy Studio in Ops Console |
| **Bonus** Scripts, Pincode Check, Voice Call | Complete | Native Hindi/Tamil, 6-digit pincode check, AI Voice Call |

---

## Automated Grading Hooks (`ENABLE_EVAL_HOOKS=true`)
- `POST /api/eval/conversations` — Accepts `{"awb", "tms_api_key"}`, returns `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` — Accepts `{"text"}`, completes any TMS write-back synchronously, returns `{"messages": [{"text"}]}`

---

## Quick Local Setup
1. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY` and `TMS_API_KEY`.
2. Install packages and start the app:
   ```bash
   python -m venv venv
   .\venv\Scripts\Activate.ps1   # macOS/Linux: source venv/bin/activate
   pip install -r requirements.txt
   uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers 1