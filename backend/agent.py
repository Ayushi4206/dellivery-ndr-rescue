import re
﻿import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from pydantic import BaseModel, Field
from google import genai
from google.genai import types

from backend.db import get_conn, log_event
from backend.safety import is_stop_message, mask_pii, unmask_pii, check_outbound_guardrail
from backend.tms_client import TMSClient, validate_reattempt_date

IST = timezone(timedelta(hours=5, minutes=30))
GEMINI_MODEL = "gemini-3.5-flash-lite"

BRAND_CONFIGS = {
    "Default D2C Brand": {
        "tone": "polite, concise, helpful",
        "allowed_actions": ["reattempt", "address", "prepaid", "rto"],
        "languages": ["en", "hi", "hinglish", "ta"],
    },
    "Luxury Skincare": {
        "tone": "formal, empathetic, white-glove",
        "allowed_actions": ["reattempt", "address", "rto"],
        "languages": ["en", "hi"],
    },
    "Mass D2C Apparel": {
        "tone": "friendly, crisp, conversational",
        "allowed_actions": ["reattempt", "address", "prepaid", "rto"],
        "languages": ["en", "hi", "hinglish", "ta"],
    },
}


class ExtractedData(BaseModel):
    slot_date: Optional[str] = Field(None, description="YYYY-MM-DD within today..+3 days IST, not Sunday")
    slot_window: Optional[str] = Field(None, description="morning, afternoon, or evening")
    address_line: Optional[str] = Field(None, description="Street/house address")
    landmark: Optional[str] = Field(None, description="Nearby landmark")
    city: Optional[str] = Field(None, description="City name")
    pincode: Optional[str] = Field(None, description="6-digit Indian pincode")


class AgentDecision(BaseModel):
    detected_language: str = Field(..., description="en, hi, hinglish, or ta")
    script: str = Field(..., description="latin, devanagari, or tamil")
    intent: str = Field(
        ...,
        description="RESCHEDULE, UPDATE_ADDRESS, SWITCH_PREPAID, CONFIRM_YES, CONFIRM_NO, REFUSE_RTO, ABUSE, OFF_TOPIC, or UNCLEAR",
    )
    extracted_data: ExtractedData = Field(default_factory=ExtractedData)
    reply_text: str = Field(..., description="Short WhatsApp reply in customer's language and script")


def _get_gemini_client():
    return genai.Client(api_key=os.getenv("GEMINI_API_KEY"))


def _opening_message(ndr_reason: str, awb: str, brand: str, language: str = "en") -> str:
    reason = (ndr_reason or "").lower()
    if "address" in reason or "wrong" in reason:
        msg_en = f"Hi! Your {brand} COD order (AWB {awb}) could not be delivered due to an address issue. Please share your corrected address, landmark, and 6-digit pincode so we can re-attempt delivery. Reply STOP to opt out."
        msg_hi = f"नमस्ते! आपका {brand} COD ऑर्डर (AWB {awb}) पते की समस्या के कारण डिलीवर नहीं हो सका। कृपया अपना सही पता, लैंडमार्क और 6-अंकों का पिनकोड भेजें। बंद करने के लिए STOP लिखें।"
        msg_ta = f"வணக்கம்! உங்கள் {brand} COD ஆர்டர் (AWB {awb}) முகவரி சிக்கலால் டெலிவரி செய்ய முடியவில்லை. தயவுசெய்து சரியான முகவரி, லேண்ட்மார்க் மற்றும் 6 இலக்க பின்கோடை பகிரவும். நிறுத்த STOP என அனுப்பவும்."
    elif "not_ordered" in reason or "not ordered" in reason or "refus" in reason:
        msg_en = f"Hi! Delivery for your {brand} COD order (AWB {awb}) was marked as refused/not ordered. Would you like us to cancel & return it, or reschedule delivery for a convenient slot? Reply STOP to opt out."
        msg_hi = f"नमस्ते! आपका {brand} COD ऑर्डर (AWB {awb}) अस्वीकार/ऑर्डर नहीं किया गया के रूप में दर्ज हुआ है। क्या आप इसे रद्द (RTO) करना चाहते हैं या दोबारा डिलीवरी शेड्यूल करें? बंद करने के लिए STOP लिखें।"
        msg_ta = f"வணக்கம்! உங்கள் {brand} COD ஆர்டர் (AWB {awb}) நிராகரிக்கப்பட்டதாக பதிவாகியுள்ளது. இதை ரத்து செய்ய வேண்டுமா அல்லது மீண்டும் டெலிவரி செய்ய வேண்டுமா? நிறுத்த STOP என அனுப்பவும்."
    else:
        msg_en = f"Hi! We missed you while attempting delivery for your {brand} COD order (AWB {awb}). Would you like to reschedule (today to 3 days ahead, Mon-Sat: morning/afternoon/evening), update address, or switch to prepaid? Reply STOP to opt out."
        msg_hi = f"नमस्ते! आपका {brand} COD ऑर्डर (AWB {awb}) डिलीवर करने की कोशिश में आपसे संपर्क नहीं हो सका। क्या आप नई तारीख व समय (सुबह/दोपहर/शाम) चुनना चाहेंगे, पता बदलना चाहेंगे, या प्रीपेड करना चाहेंगे? बंद करने के लिए STOP लिखें।"
        msg_ta = f"வணக்கம்! உங்கள் {brand} COD ஆர்டர் (AWB {awb}) டெலிவரிக்கு உங்களை தொடர்பு கொள்ள முடியவில்லை. புதிய தேதி மற்றும் நேரம் (காலை/மதியம்/மாலை) தேர்வு செய்யலாமா, முகவரியை மாற்றலாமா, அல்லது ப்ரீபெய்டுக்கு மாற்றலாமா? நிறுத்த STOP என அனுப்பவும்."

    lang = (language or "en").lower()
    if lang.startswith("hi") and lang != "hinglish":
        return msg_hi
    if lang.startswith("ta"):
        return msg_ta
    return msg_en


def _save_message(conv_id: str, sender: str, raw_text: str, masked_text: str = None, guardrail: str = "PASS"):
    conn = get_conn()
    conn.execute(
        "INSERT INTO messages (conversation_id, sender, raw_text, masked_text, guardrail_status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (conv_id, sender, raw_text, masked_text or raw_text, guardrail, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    conn.close()


async def start_conversation(awb: str, tms_api_key: str, brand_name: str = None) -> dict:
    tms = TMSClient(tms_api_key)
    ndr = await tms.get_ndr_by_awb(awb)
    if not isinstance(ndr, dict):
        ndr = {}

    cust = ndr.get("customer") or {}
    reason = ndr.get("reason_code") or ndr.get("reason") or "CUSTOMER_NOT_REACHABLE"
    customer_name = cust.get("name") or ndr.get("customer_name") or ""
    customer_phone = cust.get("phone") or ndr.get("customer_phone") or ""
    language = cust.get("preferred_language") or ndr.get("language") or "en"
    brand = brand_name or ndr.get("brand") or "Default D2C Brand"

    conv_id = f"conv_{awb}_{int(datetime.now(timezone.utc).timestamp())}"
    now = datetime.now(timezone.utc).isoformat()
    opening = _opening_message(reason, awb, brand, language)

    conn = get_conn()
    conn.execute(
        """INSERT INTO conversations
        (id, awb, tms_api_key, brand_name, customer_name, customer_phone, ndr_reason, language, state, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'AWAITING_REPLY', ?, ?)""",
        (conv_id, awb, tms_api_key, brand, customer_name, customer_phone, reason, language, now, now),
    )
    conn.commit()
    conn.close()

    _save_message(conv_id, "agent", opening, opening, "PASS")
    log_event(awb, "NDR_INGESTED", {"reason": reason, "language": language, "brand": brand}, conv_id)
    log_event(awb, "CONVERSATION_STARTED", {"opening_preview": opening[:80]}, conv_id)

    return {"conversation_id": conv_id, "messages": [{"text": opening}]}


async def handle_customer_message(conv_id: str, customer_text: str) -> dict:
    conn = get_conn()
    conv = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if not conv:
        conn.close()
        raise ValueError("Conversation not found")

    conv = dict(conv)
    awb = conv["awb"]
    tms = TMSClient(conv["tms_api_key"])
    pii_map = json.loads(conv["pii_map_json"] or "{}")

    masked_in, pii_map = mask_pii(customer_text, pii_map, conv.get("customer_name"))
    _save_message(conv_id, "customer", customer_text, masked_in, "PASS")
    log_event(awb, "CUSTOMER_MESSAGE", {"masked_text": masked_in}, conv_id)

    if conv["human_takeover"]:
        conn.close()
        return {"messages": []}

    if conv["opted_out"] or conv["state"] in ("OPTED_OUT", "RESOLVED"):
        conn.close()
        return {"messages": [{"text": "This conversation is already closed. Thank you!"}]}

    if is_stop_message(customer_text):
        try:
            await tms.opt_out(awb)
            log_event(awb, "TMS_OPT_OUT_SUCCESS", {}, conv_id)
        except Exception as e:
            log_event(awb, "TMS_OPT_OUT_ERROR", {"error": str(e)}, conv_id)

        reply = "You have been opted out. We will not send any further messages for this shipment."
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "UPDATE conversations SET state='OPTED_OUT', opted_out=1, outcome='OPTED_OUT', pii_map_json=?, updated_at=?, resolved_at=? WHERE id=?",
            (json.dumps(pii_map), now, now, conv_id),
        )
        conn.commit()
        conn.close()
        _save_message(conv_id, "agent", reply, reply, "PASS")
        return {"messages": [{"text": reply}]}

    history_rows = conn.execute(
        "SELECT sender, masked_text FROM messages WHERE conversation_id = ? ORDER BY id ASC",
        (conv_id,),
    ).fetchall()
    history_str = "\n".join(f"{r['sender'].upper()}: {r['masked_text']}" for r in history_rows[-10:])

    today_ist = datetime.now(IST).date()
    valid_dates = []
    for i in range(0, 4):
        d = today_ist + timedelta(days=i)
        if d.weekday() != 6:
            valid_dates.append(f"{d.strftime('%Y-%m-%d')} ({d.strftime('%A')})")

    brand_cfg = BRAND_CONFIGS.get(conv.get("brand_name") or "Default D2C Brand", BRAND_CONFIGS["Default D2C Brand"])
    pending = json.loads(conv["pending_action_json"]) if conv["pending_action_json"] else None

    system_prompt = f"""You are Dellivery's AI NDR Rescue assistant for {conv.get('brand_name')}.
Current IST Date: {today_ist.strftime('%Y-%m-%d (%A)')}.
Allowed re-attempt dates (NO SUNDAYS): {', '.join(valid_dates)}.
Brand tone: {brand_cfg['tone']}. Allowed actions: {brand_cfg['allowed_actions']}.
Current FSM State: {conv['state']}.
Pending action awaiting confirmation: {json.dumps(pending) if pending else 'None'}.

STRICT RULES:
1. Mirror the customer's exact language and script:
   - Hindi in Devanagari -> reply in Devanagari Hindi (script='devanagari').
   - Tamil in Tamil script -> reply in Tamil script (script='tamil').
   - Hinglish -> reply in Hinglish (script='latin').
   - English -> reply in English (script='latin').
2. NEVER promise refunds, discounts, cashback, coupons, or compensation.
3. If customer is abusive or refuses delivery -> set intent='ABUSE' or 'REFUSE_RTO' and close politely.
4. Before any TMS write, if state is AWAITING_REPLY and you have all details (slot date+window, OR address+landmark+6-digit pincode, OR prepaid switch), repeat the details back clearly and ask for explicit YES confirmation.
5. If state is AWAITING_CONFIRM and customer says yes/ok/haan/sari/confirm -> set intent='CONFIRM_YES'.
6. Preserve placeholders like [UNIT_1] verbatim in address_line if present.
7. Keep reply_text short (under 350 characters)."""

    client = _get_gemini_client()
    prompt = f"{system_prompt}\n\nConversation so far:\n{history_str}\n\nReturn the structured JSON decision."

    tokens_used = 0
    try:
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=AgentDecision,
                temperature=0.2,
            ),
        )
        decision = AgentDecision.model_validate_json(resp.text)
        usage = getattr(resp, "usage_metadata", None)
        if usage:
            tokens_used = getattr(usage, "total_token_count", 0) or 0
    except Exception as e:
        log_event(awb, "LLM_ERROR", {"error": str(e)}, conv_id)
        fallback = "Sorry, I didn't catch that. Would you like to reschedule delivery, update your address, switch to prepaid, or cancel the order?"
        _save_message(conv_id, "agent", fallback, fallback, "FALLBACK")
        conn.close()
        return {"messages": [{"text": fallback}]}

    added_cost_inr = round(tokens_used * 0.000035, 4)
    new_tokens = (conv["total_tokens"] or 0) + tokens_used
    new_cost = round((conv["cost_inr"] or 0.0) + added_cost_inr, 4)

    ok_guard, guard_status = check_outbound_guardrail(decision.reply_text)
    reply_text = decision.reply_text
    if not ok_guard:
        reply_text = "I can only help reschedule your delivery, update your address, switch to prepaid, or cancel the shipment. How would you like to proceed?"

    new_state = conv["state"]
    outcome = conv["outcome"]
    now = datetime.now(timezone.utc).isoformat()
    resolved_at = conv["resolved_at"]

    if decision.intent in ("ABUSE", "REFUSE_RTO"):
        reason_str = "customer_abusive" if decision.intent == "ABUSE" else "customer_refused"
        try:
            await tms.confirm_rto(awb, reason_str)
            log_event(awb, "TMS_RTO_CONFIRMED", {"reason": reason_str}, conv_id)
            new_state = "RESOLVED"
            outcome = "RTO_CONFIRMED"
            resolved_at = now
        except Exception as e:
            log_event(awb, "TMS_WRITE_FAILED", {"action": "rto", "error": str(e)}, conv_id)
            new_state = "ESCALATED"

    elif conv["state"] == "AWAITING_CONFIRM" and pending and (decision.intent == "CONFIRM_YES" or bool(re.search(r"(?:\byes\b|\bok\b|\bconfirm\b|\bcorrect\b|\bhaan\b|\bsahi\b|\bsari\b|हाँ|सही|ஆம்|சரி)", customer_text, re.IGNORECASE))):
        action = pending.get("action")
        try:
            if action == "reattempt":
                await tms.schedule_reattempt(awb, pending["slot_date"], pending["slot_window"], "Customer confirmed on chat")
                log_event(awb, "TMS_REATTEMPT_SCHEDULED", pending, conv_id)
                outcome = "RESCHEDULED"
            elif action == "address":
                line1 = unmask_pii(pending.get("address_line") or "", pii_map)
                landmark = unmask_pii(pending.get("landmark") or "", pii_map)
                await tms.update_address(awb, line1, landmark, pending.get("city") or "", pending["pincode"])
                log_event(awb, "TMS_ADDRESS_UPDATED", {"pincode": pending["pincode"]}, conv_id)
                outcome = "ADDRESS_UPDATED"
            elif action == "prepaid":
                await tms.switch_prepaid(awb)
                log_event(awb, "TMS_PREPAID_SWITCHED", {}, conv_id)
                outcome = "PREPAID_SWITCHED"

            new_state = "RESOLVED"
            resolved_at = now
            pending = None
        except Exception as e:
            log_event(awb, "TMS_WRITE_FAILED", {"action": action, "error": str(e)}, conv_id)
            new_state = "ESCALATED"
            reply_text = "We are experiencing a temporary system delay. A support agent will update your delivery shortly."

    elif decision.intent == "RESCHEDULE":
        if decision.extracted_data.slot_date and decision.extracted_data.slot_window:
            valid_date = validate_reattempt_date(decision.extracted_data.slot_date)
            pending = {
                "action": "reattempt",
                "slot_date": valid_date,
                "slot_window": decision.extracted_data.slot_window.lower(),
            }
            new_state = "AWAITING_CONFIRM"

    elif decision.intent == "UPDATE_ADDRESS":
        m_pin = re.search(r"\b[1-9]\d{5}\b", masked_in)
        pin = decision.extracted_data.pincode or (m_pin.group(0) if m_pin else None)
        if pin:
            serviceable = True
            try:
                svc = await tms.check_pincode(pin)
                log_event(awb, "PINCODE_CHECKED", {"pincode": pin, "result": svc}, conv_id)
                if isinstance(svc, dict) and svc.get("serviceable") is False:
                    serviceable = False
            except Exception as e:
                log_event(awb, "PINCODE_CHECK_ERROR", {"pincode": pin, "error": str(e)}, conv_id)

            if not serviceable:
                reply_text = f"Sorry, pincode {pin} is currently not serviceable. Please provide an alternate serviceable pincode or let us know if you'd like to cancel."
                pending = None
                new_state = "AWAITING_REPLY"
            else:
                pending = {
                    "action": "address",
                    "address_line": decision.extracted_data.address_line or masked_in,
                    "landmark": decision.extracted_data.landmark or "",
                    "city": decision.extracted_data.city or "",
                    "pincode": pin,
                }
                new_state = "AWAITING_CONFIRM"

    elif decision.intent == "SWITCH_PREPAID":
        pending = {"action": "prepaid"}
        new_state = "AWAITING_CONFIRM"

    elif decision.intent == "CONFIRM_NO":
        pending = None
        new_state = "AWAITING_REPLY"

    final_reply = unmask_pii(reply_text, pii_map)
    _save_message(conv_id, "agent", final_reply, reply_text, guard_status)
    log_event(
        awb,
        "AGENT_REPLY",
        {"intent": decision.intent, "lang": decision.detected_language, "script": decision.script, "state": new_state},
        conv_id,
    )

    conn.execute(
        """UPDATE conversations
        SET language=?, state=?, outcome=?, pending_action_json=?, pii_map_json=?,
            total_tokens=?, cost_inr=?, updated_at=?, resolved_at=?
        WHERE id=?""",
        (
            decision.detected_language,
            new_state,
            outcome,
            json.dumps(pending) if pending else None,
            json.dumps(pii_map),
            new_tokens,
            new_cost,
            now,
            resolved_at,
            conv_id,
        ),
    )
    conn.commit()
    conn.close()

    return {"messages": [{"text": final_reply}]}




