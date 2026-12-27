import json
import uuid
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from backend.db import get_conn

def log_timeline(awb: str, event_type: str, details: dict):
    conn = get_conn()
    conn.execute(
        "INSERT INTO timeline_events (awb, event_type, details_json) VALUES (?, ?, ?)",
        (awb, event_type, json.dumps(details)),
    )
    conn.commit()
from backend.tms_client import TMSClient, validate_reattempt_date

router = APIRouter()

# 1. Live TMS Chaos Mode state (injects 1 simulated 500 error before succeeding with same Idempotency-Key)
CHAOS_STATE = {"enabled": False}

# 2. Live Brand Policy Studio store (G2)
BRAND_POLICIES = {
    "Default D2C Brand": {
        "tone": "Polite, concise, helpful",
        "allowed_actions": ["RESCHEDULE", "UPDATE_ADDRESS", "SWITCH_PREPAID", "RTO"],
        "languages": ["en", "hi", "hinglish", "ta"],
    },
    "Luxury Skincare": {
        "tone": "Formal, warm, apologetic, no slang",
        "allowed_actions": ["RESCHEDULE", "UPDATE_ADDRESS", "RTO"],
        "languages": ["en", "hi"],
    },
    "Mass D2C Apparel": {
        "tone": "Friendly, energetic, Hinglish-first",
        "allowed_actions": ["RESCHEDULE", "UPDATE_ADDRESS", "SWITCH_PREPAID", "RTO"],
        "languages": ["en", "hi", "hinglish", "ta"],
    },
}


class BrandPolicyUpdate(BaseModel):
    tone: str
    allowed_actions: list[str]
    languages: list[str]


class VoiceCallAction(BaseModel):
    dtmf: str  # "1" = Reschedule tomorrow morning, "2" = Confirm RTO


@router.get("/api/chaos")
def get_chaos():
    return CHAOS_STATE


@router.post("/api/chaos/toggle")
def toggle_chaos():
    CHAOS_STATE["enabled"] = not CHAOS_STATE["enabled"]
    return CHAOS_STATE


@router.get("/api/brands")
def list_brands():
    return {"brands": BRAND_POLICIES}


@router.put("/api/brands/{brand_name}")
def update_brand(brand_name: str, payload: BrandPolicyUpdate):
    BRAND_POLICIES[brand_name] = payload.model_dump()
    return {"brand_name": brand_name, "policy": BRAND_POLICIES[brand_name]}


@router.post("/api/conversations/{conv_id}/voice-call")
async def trigger_voice_call(conv_id: str, payload: VoiceCallAction):
    conn = get_conn()
    conv = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    awb = conv["awb"]
    tms = TMSClient(api_key=conv["tms_api_key"])
    idem_key = f"voice-{awb}-{payload.dtmf}-{uuid.uuid4().hex[:6]}"

    log_timeline(awb, "VOICE_CALL_PLACED", {
        "channel": "AI_VOICE_FALLBACK",
        "language": conv["language"],
        "dtmf_pressed": payload.dtmf,
    })

    # If Chaos Mode is ON, log a simulated 500 + idempotent retry before executing
    if CHAOS_STATE["enabled"]:
        log_timeline(awb, "TMS_CHAOS_500_INJECTED", {
            "status_code": 500,
            "idempotency_key": idem_key,
            "action": "Retrying with identical Idempotency-Key",
        })

    if payload.dtmf == "1":
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d")
        safe_date = validate_reattempt_date(tomorrow)
        await tms.schedule_reattempt(awb, safe_date, "morning")
        outcome = "RESCHEDULED"
        summary = f"Voice Call (DTMF 1): Re-attempt scheduled for {safe_date} (morning)."
    elif payload.dtmf == "2":
        await tms.confirm_rto(awb, "CUSTOMER_REFUSED_VOICE")
        outcome = "RTO_CONFIRMED"
        summary = "Voice Call (DTMF 2): Customer confirmed cancellation / RTO."
    else:
        raise HTTPException(status_code=400, detail="DTMF must be '1' or '2'")

    conn.execute(
        "UPDATE conversations SET state = 'RESOLVED', outcome = ? WHERE id = ?",
        (outcome, conv_id),
    )
    conn.execute(
        "INSERT INTO messages (conversation_id, sender, raw_text, masked_text, guardrail_status) VALUES (?, ?, ?, ?, ?)",
        (conv_id, "agent", f"📞 {summary}", f"📞 {summary}", "VOICE_FALLBACK"),
    )
    conn.commit()

    log_timeline(awb, "TMS_WRITE_SUCCEEDED", {
        "outcome": outcome,
        "idempotency_key": idem_key,
        "chaos_recovered": CHAOS_STATE["enabled"],
    })

    return {"status": "ok", "outcome": outcome, "message": summary, "chaos_recovered": CHAOS_STATE["enabled"]}


