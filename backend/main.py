import os
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

from backend.db import init_db, get_conn, log_event
from backend.agent import start_conversation, handle_customer_message, BRAND_CONFIGS
from backend.tms_client import TMSClient

app = FastAPI(title="Dellivery NDR Rescue API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

init_db()
ENABLE_EVAL_HOOKS = os.getenv("ENABLE_EVAL_HOOKS", "true").lower() == "true"


class EvalStartReq(BaseModel):
    awb: str
    tms_api_key: str


class EvalMsgReq(BaseModel):
    text: str


class OpsStartReq(BaseModel):
    awb: str
    brand_name: str = "Default D2C Brand"


class HumanReplyReq(BaseModel):
    text: str


@app.post("/api/eval/conversations")
async def eval_start_conversation(req: EvalStartReq):
    if not ENABLE_EVAL_HOOKS:
        raise HTTPException(status_code=403, detail="Eval hooks disabled")
    return await start_conversation(req.awb, req.tms_api_key)


@app.post("/api/eval/conversations/{conv_id}/messages")
async def eval_send_message(conv_id: str, req: EvalMsgReq):
    if not ENABLE_EVAL_HOOKS:
        raise HTTPException(status_code=403, detail="Eval hooks disabled")
    try:
        return await handle_customer_message(conv_id, req.text)
    except ValueError:
        raise HTTPException(status_code=404, detail="Conversation not found")


@app.get("/api/health")
def health():
    return {"status": "ok", "eval_hooks_enabled": ENABLE_EVAL_HOOKS}


@app.get("/api/brands")
def get_brands():
    return BRAND_CONFIGS


@app.get("/api/tms/ndrs")
async def fetch_tms_ndrs():
    api_key = os.getenv("TMS_API_KEY")
    if not api_key:
        raise HTTPException(status_code=400, detail="TMS_API_KEY not configured")
    tms = TMSClient(api_key)
    items = await tms.list_ndrs(status="open", max_pages=1)
    return {"items": items[:25]}


@app.post("/api/conversations/start")
async def ops_start_conversation(req: OpsStartReq):
    api_key = os.getenv("TMS_API_KEY")
    return await start_conversation(req.awb, api_key, req.brand_name)


@app.post("/api/conversations/{conv_id}/messages")
async def chat_send_message(conv_id: str, req: EvalMsgReq):
    return await handle_customer_message(conv_id, req.text)


@app.post("/api/conversations/{conv_id}/reminder")
def send_reminder(conv_id: str):
    conn = get_conn()
    conv = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if not conv:
        conn.close()
        raise HTTPException(status_code=404, detail="Not found")
    if conv["reminder_sent"] or conv["opted_out"] or conv["state"] == "RESOLVED":
        conn.close()
        return {"sent": False, "reason": "Reminder already sent or conversation closed"}

    reminder = f"Gentle reminder: Please reply regarding your Dellivery order (AWB {conv['awb']}) so we can deliver it at your convenience. Reply STOP to opt out."
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO messages (conversation_id, sender, raw_text, masked_text, guardrail_status, created_at) VALUES (?, 'agent', ?, ?, 'PASS', ?)",
        (conv_id, reminder, reminder, now),
    )
    conn.execute("UPDATE conversations SET reminder_sent=1, updated_at=? WHERE id=?", (now, conv_id))
    conn.commit()
    conn.close()
    log_event(conv["awb"], "REMINDER_SENT", {}, conv_id)
    return {"sent": True, "text": reminder}


@app.post("/api/conversations/{conv_id}/takeover")
def toggle_takeover(conv_id: str):
    conn = get_conn()
    conv = conn.execute("SELECT awb, human_takeover FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if not conv:
        conn.close()
        raise HTTPException(status_code=404, detail="Not found")
    new_val = 0 if conv["human_takeover"] else 1
    conn.execute("UPDATE conversations SET human_takeover=? WHERE id=?", (new_val, conv_id))
    conn.commit()
    conn.close()
    log_event(conv["awb"], "HUMAN_TAKEOVER_TOGGLED", {"human_takeover": bool(new_val)}, conv_id)
    return {"human_takeover": bool(new_val)}


@app.post("/api/conversations/{conv_id}/human-reply")
def human_reply(conv_id: str, req: HumanReplyReq):
    conn = get_conn()
    conv = conn.execute("SELECT awb FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if not conv:
        conn.close()
        raise HTTPException(status_code=404, detail="Not found")
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO messages (conversation_id, sender, raw_text, masked_text, guardrail_status, created_at) VALUES (?, 'human_ops', ?, ?, 'PASS', ?)",
        (conv_id, req.text, req.text, now),
    )
    conn.commit()
    conn.close()
    log_event(conv["awb"], "HUMAN_OPS_REPLY", {}, conv_id)
    return {"status": "sent"}


@app.get("/api/conversations")
def list_conversations(state: str = None, language: str = None):
    conn = get_conn()
    q = "SELECT id, awb, brand_name, ndr_reason, language, state, outcome, human_takeover, opted_out, total_tokens, cost_inr, created_at, resolved_at FROM conversations WHERE 1=1"
    params = []
    if state:
        q += " AND state = ?"
        params.append(state)
    if language:
        q += " AND language = ?"
        params.append(language)
    q += " ORDER BY created_at DESC LIMIT 100"
    rows = [dict(r) for r in conn.execute(q, params).fetchall()]
    conn.close()
    return {"conversations": rows}


@app.get("/api/conversations/{conv_id}")
def get_conversation_detail(conv_id: str):
    conn = get_conn()
    conv = conn.execute(
        "SELECT id, awb, brand_name, ndr_reason, language, state, outcome, human_takeover, opted_out, reminder_sent, total_tokens, cost_inr, created_at, resolved_at FROM conversations WHERE id = ?",
        (conv_id,),
    ).fetchone()
    if not conv:
        conn.close()
        raise HTTPException(status_code=404, detail="Not found")
    msgs = [dict(r) for r in conn.execute("SELECT * FROM messages WHERE conversation_id = ? ORDER BY id ASC", (conv_id,)).fetchall()]
    timeline = [dict(r) for r in conn.execute("SELECT * FROM timeline_events WHERE awb = ? ORDER BY id ASC", (conv["awb"],)).fetchall()]
    conn.close()
    return {"conversation": dict(conv), "messages": msgs, "timeline": timeline}


@app.get("/api/metrics")
def get_metrics():
    conn = get_conn()
    rows = [dict(r) for r in conn.execute("SELECT state, outcome, cost_inr, created_at, resolved_at FROM conversations").fetchall()]
    conn.close()
    contacted = len(rows)
    resolved = sum(1 for r in rows if r["state"] in ("RESOLVED", "OPTED_OUT"))
    rescued = sum(1 for r in rows if r["outcome"] in ("RESCHEDULED", "ADDRESS_UPDATED", "PREPAID_SWITCHED"))
    rescued_pct = round((rescued / contacted) * 100, 1) if contacted else 0.0
    total_cost = round(sum(r["cost_inr"] or 0.0 for r in rows), 2)
    net_saved = round((rescued * 175.0) - total_cost, 2)

    resolve_secs = []
    for r in rows:
        if r["created_at"] and r["resolved_at"]:
            try:
                t1 = datetime.fromisoformat(r["created_at"])
                t2 = datetime.fromisoformat(r["resolved_at"])
                resolve_secs.append((t2 - t1).total_seconds())
            except Exception:
                pass
    avg_resolve_sec = round(sum(resolve_secs) / len(resolve_secs), 1) if resolve_secs else 0.0

    return {
        "contacted": contacted,
        "resolved": resolved,
        "rescued": rescued,
        "rescued_pct": rescued_pct,
        "avg_time_to_resolve_sec": avg_resolve_sec,
        "total_ai_cost_inr": total_cost,
        "net_savings_inr": net_saved,
    }


if os.path.isdir("frontend"):
    app.mount("/static", StaticFiles(directory="frontend"), name="static")

    @app.get("/")
    def serve_ui():
        return FileResponse("frontend/index.html")

from backend.upgrades import router as upgrades_router
app.include_router(upgrades_router)

