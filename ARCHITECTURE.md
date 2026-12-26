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

```mermaid
flowchart LR
    subgraph C["1. Customer Channels"]
        WA["WhatsApp Chat\n(EN / HI / Hinglish / TA)"]
        VC["AI Voice Call Fallback\n(TTS + Keypad 1 / 2)"]
    end

    subgraph S["2. Safety & Privacy Shield (Python)"]
        STOP["Instant STOP Opt-Out\n(Pre-LLM, ₹0 cost)"]
        PII["Selective PII Masker\nHides phone/name/flat\nKeeps pincode & landmark"]
        GUARD["No-Promise Filter\nBlocks fake refunds/discounts"]
    end

    subgraph B["3. Deterministic Brain (FSM + Gemini)"]
        LLM["Gemini 3.5 Flash Lite\nDetects language & intent\nDrafts brand-toned reply"]
        GATE["Mandatory Confirmation Gate\nWaits for explicit 'Yes'\nbefore any TMS write"]
    end

    subgraph T["4. Crash-Proof TMS Layer"]
        RL["25 RPM Rate Limiter\n+ Backoff + Idempotency-Key\n+ Chaos 500 Simulator"]
        TMS[("Dellivery TMS API\n30 RPM · Random 500s")]
    end

    subgraph O["5. Data & Ops Console"]
        DB[("SQLite WAL DB\nconversations\nmessages (raw + masked)\ntimeline_events")]
        OPS["Ops Console UI\nPII X-Ray · Human Takeover\nBrand Studio · Net ₹ Saved"]
    end

    WA & VC --> STOP --> PII --> LLM --> GUARD --> GATE
    GATE -->|"Confirmed"| RL <--> TMS
    GATE --> DB
    RL --> DB
    DB <--> OPS
    OPS -.->|"Human Takeover\n(Pauses AI)"| GATE