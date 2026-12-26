@"
# Dellivery NDR Rescue — Discovery & Scoping Note

## 1. Problem & Business Context
Dellivery fulfills deliveries for ~2,000 D2C brands. Roughly 18% of Cash-on-Delivery (COD) orders fail on the first attempt (customer unreachable, wrong address, not ordered, refused). Every failure converting to Return-to-Origin (RTO) costs the brand ₹150–₹200. Manual ops calling does not scale and drives high RTO rates.

## 2. Users & Stakeholders
* **End Customers:** COD buyers needing fast, multilingual (English, Hindi, Hinglish, Tamil) resolution on WhatsApp-style chat.
* **Dellivery Ops Team:** Agents monitoring live NDRs, taking over complex/abusive chats, and auditing TMS updates.
* **D2C Brands:** Stakeholders focused on RTO reduction, brand-safe tone, and zero unauthorized refund/discount promises.

## 3. Current Process vs. Target Workflow
* **Today:** NDR logged in TMS -> manual ops queue -> outbound phone calls -> manual TMS update.
* **Target (5-Day Pilot):** NDR fetched from TMS -> multilingual AI chat tailored to failure reason -> explicit customer confirmation -> idempotent TMS write-back + append-only timeline -> Ops Console with human takeover.

## 4. Success Metrics
* **Primary:** RTO Rate Reduction (%), Re-Attempt Delivery Success Rate (%), Rescued Shipment %.
* **Operational:** Median Time-to-Resolve, Human Takeover Rate (%), Zero Double-Reschedules under TMS faults.
* **Unit Economics:** Net ₹ Saved per Rescued Shipment = (₹150–₹200 RTO avoided) - (LLM + infra cost).

## 5. Scope & Non-Scope
* **In Scope:** Resilient TMS client (<=25 RPM, retries/backoff, pagination, read-before-retry idempotency); multilingual AI agent (incl. native Hindi/Tamil script & pincode check); PII masking & safety guardrails; Ops Console with timeline & human takeover; eval harness & /api/eval/* hooks.
* **Out of Scope (Phase 2):** Outbound voice calls for non-responders; live payment gateway settlement; official WhatsApp Business API approval.

## 6. Key Risks & Mitigations
| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| Dropped TMS write responses | Double reschedules | Deterministic idempotency keys + read-before-retry GET verification |
| 30 RPM TMS rate limit | 429 failures during eval bursts | Per-API-key async token-bucket queue capped at 25 RPM |
| LLM refund/discount promises | Brand financial liability | Strict JSON schema + deterministic outbound regex blocker |
| PII leakage to LLM/logs | Privacy violation | Selective reversible tokenization keeping city/pincode unmasked |
"@ | Set-Content -Encoding utf8 docs/discovery.md

git add .gitignore requirements.txt .env.example docs/discovery.md
git commit -m "chore: initial project setup, requirements, and M1 discovery note"
git push -u origin main