```markdown
# System Design & Architecture — Dellivery NDR Rescue

## 1. The Core Idea (Simple Rule)
AI is great at speaking languages, but it should never be trusted to make risky operational decisions on its own. So this system splits the work cleanly in two:

- **Strict Python Rules handle safety & accuracy:** Hiding private info, catching `STOP`, checking 6-digit pincodes, shifting Sunday deliveries to Monday, requiring a customer "Yes" before saving, and retrying failed delivery-system calls.
- **Gemini AI handles conversation:** Understanding English, Hinglish, Hindi, and Tamil, figuring out what the customer wants, and writing a friendly reply.

---

## 2. How a Message Flows (Big Picture)

```text
  [Customer on WhatsApp / Voice Call]
                 │
                 ▼
  1. SAFETY SHIELD (backend/safety.py)
     • Did they say "STOP"? ──▶ Opt out immediately (AI never called)
     • Is a Human Ops agent in control? ──▶ Pause AI
     • Hide phone, email, name, flat # ──▶ Keep pincode & landmark visible
                 │
                 ▼
  2. BRAIN & RULES (backend/agent.py + Gemini)
     • Detect language & intent (Reschedule / Address / Prepaid / Cancel)
     • Block any fake refund or discount promises
     • Ask customer to confirm ("Yes") before making any change
                 │
                 ▼
  3. CRASH-PROOF TMS CONNECTOR (backend/tms_client.py)
     • Stay under 25 requests/min (safe buffer below 30/min limit)
     • If TMS crashes (500 error), wait and retry using the exact same
       Idempotency Key so the order is never rescheduled twice
                 │
                 ▼
  4. DATABASE & OPS CONSOLE (backend/db.py + frontend/index.html)
     • Save chat, masked text, ₹ cost, and full step-by-step audit timeline
     • Update live Ops Dashboard & Net ₹ Saved

# System Architecture — Dellivery NDR Rescue

                        ┌──────────────────────────────────────────┐
                        │     Dellivery TMS Sandbox API            │
                        │  (30 RPM cap, random 500s, paginated,    │
                        │   occasional lost write responses)       │
                        └────────────────────┬─────────────────────┘
                                             │
                 25 RPM Limiter + Backoff + Deterministic Idempotency-Key
                                             │
┌────────────────────────────────────────────▼────────────────────────────────────────────┐
│                             FastAPI Backend (backend/main.py)                           │
│                                                                                         │
│  ┌──────────────────────┐    ┌───────────────────────────┐    ┌──────────────────────┐  │
│  │  Safety & PII Shield │    │  Deterministic FSM Agent  │    │   Upgrades Router    │  │
│  │  (backend/safety.py) │───▶│    (backend/agent.py)     │    │ (backend/upgrades.py)│  │
│  │ • Instant STOP check │    │ • Gemini 3.5 Flash Lite   │    │ • TMS Chaos Mode     │  │
│  │ • Reversible PII map │    │ • Structured JSON Intent  │    │ • Brand Policy API   │  │
│  │ • No-Promise filter  │    │ • Confirmation Gate       │    │ • AI Voice Fallback  │  │
│  └──────────────────────┘    └─────────────┬─────────────┘    └──────────────────────┘  │
│                                            │                                            │
│                         ┌──────────────────▼──────────────────┐                         │
│                         │       SQLite (WAL Mode) DB          │                         │
│                         │ • conversations (state, pii_map, ₹) │                         │
│                         │ • messages (raw_text + masked_text) │                         │
│                         │ • timeline_events (append-only log) │                         │
│                         └──────────────────┬──────────────────┘                         │
└────────────────────────────────────────────┼────────────────────────────────────────────┘
                                             │
            ┌────────────────────────────────┴────────────────────────────────┐
            ▼                                                                 ▼
┌───────────────────────────────┐                               ┌─────────────────────────┐
│    WhatsApp Simulator UI      │                               │     Ops Console UI      │
│ • Live FSM State Stepper      │                               │ • Live Queue & Filters  │
│ • Typing Indicator & ✓✓ Ticks │                               │ • PII X-Ray Toggle      │
│ • Quick Adversarial Prompts   │                               │ • Human Takeover Lock   │
│ • AI Voice Call Modal (TTS)   │                               │ • Brand Policy Studio   │
└───────────────────────────────┘                               │ • Net ₹ Saved & Timeline│
                                                                └─────────────────────────┘