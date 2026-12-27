# Dellivery NDR Rescue — Discovery & Scoping Note

## 1. Problem & Business Context
About 18% of Cash-on-Delivery (COD) shipments fail on the first attempt (NDR). Dellivery's 40-person NDR desk in Gurugram manually calls customers from a spreadsheet and reaches only ~35% of them—usually after the courier has already marked the shipment for return. Each Return-to-Origin (RTO) costs the brand ₹150–₹200 in two-way freight, causing brand churn.

## 2. Users & Stakeholders
* **Ritu Malhotra (Head of Last-Mile Operations):** Owns pilot success metrics, live Ops visibility, and unit economics (hard budget ceiling of **₹10 per rescued shipment** for finance).
* **Fatima (NDR Desk Lead):** Manages the 40-person Gurugram desk; needs full conversation visibility, human takeover, polite closure for abusive customers, and strict phone-number privacy.
* **Karan (TMS Engineer):** Owns the legacy TMS sandbox (30 RPM/key, paginated 50/page, unreliable webhooks requiring polling, random 500s, mandatory `Idempotency-Key` on writes, and `/v1/pincodes/{pincode}` validation).
* **End Customers:** D2C COD buyers replying in English, Hinglish (Roman script), Hindi (Devanagari), or Tamil.

## 3. Target Pilot Workflow & Constraints
* **Outreach SLA:** Reach every NDR customer within **30 minutes** of the failed attempt on chat in their language.
* **Resolutions:** Reschedule (today to +3 days IST, **no Sundays**, morning/afternoon/evening slots), address fix (house number + landmark + TMS-verified 6-digit pincode), prepaid switch, or RTO closure.
* **Non-Responders:** Send **1 reminder only**, then hand off to Ops (no spam).
* **Legal & Brand Guardrails:** No customer phone numbers or addresses in third-party AI logs; instant `STOP` opt-out via TMS opt-out endpoint; zero promises of refunds, discounts, or free delivery.

## 4. 4-Week Success Metrics
* **RTO Rate (Pilot Brands):** Reduce from **31% to below 24%**.
* **Re-Attempt Delivery Success:** Above **70%**.
* **Median Time to Resolve:** Under **2 hours**.
* **Unit Economics:** Keep AI + infra cost well under Ritu's **₹10/rescued shipment** cap (current build: ~₹0.05/shipment vs. ₹150–₹200 RTO saved).

## 5. Key Risks & Mitigations
| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **Dropped TMS 500 write responses** | Double-booked re-attempts, courier penalties | Deterministic `Idempotency-Key` + exponential backoff + 25 RPM per-key rate limiter. |
| **Webhooks dropping NDR events** | Missed NDRs, breached 30-min SLA | Paginated polling (`50/page`) against the TMS NDR feed. |
| **Invalid pincodes written to TMS** | TMS rejects address update | Pre-write validation via `GET /v1/pincodes/{pincode}` + 6-digit check. |
| **Unauthorized discounts/refunds** | Brand bills Dellivery | Deterministic FSM confirmation gate + outbound regex guardrail blocking discount/refund promises. |
| **PII leakage to third-party LLM** | Legal violation | Selective reversible masking (`[PHONE_1]`, `[NAME_1]`, `[UNIT_1]`) while preserving pincode and landmark. |
