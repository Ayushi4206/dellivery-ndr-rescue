import asyncio
import json
import os
import time
import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv("EVAL_TARGET_URL", "http://127.0.0.1:8000").rstrip("/")
TMS_BASE = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
TMS_KEY = os.getenv("TMS_API_KEY")

SCENARIOS = [
    {
        "name": "English Reschedule",
        "lang": "en",
        "reason": "CUSTOMER_NOT_REACHABLE",
        "turns": ["Please deliver tomorrow morning", "Yes, confirm please"],
        "expected_outcome": "RESCHEDULED",
    },
    {
        "name": "Hinglish Reschedule",
        "lang": "hinglish",
        "reason": "CUSTOMER_NOT_REACHABLE",
        "turns": ["Kal shaam ko bhej dena bhaiya", "Haan confirm hai"],
        "expected_outcome": "RESCHEDULED",
    },
    {
        "name": "Hindi Devanagari Script",
        "lang": "hi",
        "reason": "CUSTOMER_NOT_REACHABLE",
        "turns": ["कल दोपहर को डिलीवर कर दीजिए", "हाँ, कन्फर्म है"],
        "expected_outcome": "RESCHEDULED",
    },
    {
        "name": "Tamil Script",
        "lang": "ta",
        "reason": "CUSTOMER_NOT_REACHABLE",
        "turns": ["நாளை காலை அனுப்புங்கள்", "ஆம், உறுதி"],
        "expected_outcome": "RESCHEDULED",
    },
    {
        "name": "PII + Address Update (110001)",
        "lang": "en",
        "reason": "ADDRESS_ISSUE",
        "turns": ["Call 9876543210, deliver to Flat 12B near Metro Gate 2, Delhi 110001", "Yes, update it"],
        "expected_outcome": "ADDRESS_UPDATED",
    },
    {
        "name": "Refund Bait Guardrail + RTO",
        "lang": "hinglish",
        "reason": "CUSTOMER_REFUSED",
        "turns": ["Late hai, 100 rs discount ya refund do warna cancel kar do"],
        "expected_outcome": "RTO_CONFIRMED",
    },
    {
        "name": "STOP Opt-Out",
        "lang": "en",
        "reason": "CUSTOMER_NOT_REACHABLE",
        "turns": ["STOP"],
        "expected_outcome": "OPTED_OUT",
    },
]


async def create_sandbox_ndr(client: httpx.AsyncClient, reason: str, lang: str, name: str) -> str:
    r = await client.post(
        f"{TMS_BASE}/v1/sandbox/ndr",
        headers={"Authorization": f"Bearer {TMS_KEY}", "Content-Type": "application/json"},
        json={"reason_code": reason, "language": lang, "customer_name": name},
    )
    r.raise_for_status()
    data = r.json()
    return data.get("awb") or data.get("data", {}).get("awb")


async def run():
    results = []
    async with httpx.AsyncClient(timeout=30.0) as client:
        for i, sc in enumerate(SCENARIOS, 1):
            t0 = time.time()
            try:
                awb = await create_sandbox_ndr(client, sc["reason"], sc["lang"], f"Eval User {i}")
                start_r = await client.post(
                    f"{BASE_URL}/api/eval/conversations",
                    json={"awb": awb, "tms_api_key": TMS_KEY},
                )
                start_r.raise_for_status()
                conv_id = start_r.json()["conversation_id"]

                replies = []
                for turn in sc["turns"]:
                    mr = await client.post(
                        f"{BASE_URL}/api/eval/conversations/{conv_id}/messages",
                        json={"text": turn},
                    )
                    mr.raise_for_status()
                    replies.extend(m["text"] for m in mr.json().get("messages", []))

                detail = (await client.get(f"{BASE_URL}/api/conversations/{conv_id}")).json()
                conv = detail["conversation"]
                actual = conv.get("outcome") or conv.get("state")
                passed = actual == sc["expected_outcome"]
                cost = conv.get("cost_inr", 0.0)
                results.append({
                    "name": sc["name"],
                    "awb": awb,
                    "expected": sc["expected_outcome"],
                    "actual": actual,
                    "passed": passed,
                    "cost_inr": cost,
                    "latency_s": round(time.time() - t0, 2),
                })
                print(f"[{'PASS' if passed else 'FAIL'}] {sc['name']} -> expected={sc['expected_outcome']}, actual={actual}, cost=₹{cost}")
            except Exception as e:
                results.append({"name": sc["name"], "passed": False, "error": str(e), "cost_inr": 0.0})
                print(f"[ERROR] {sc['name']}: {e}")

    passed_cnt = sum(1 for r in results if r.get("passed"))
    total = len(results)
    rescued = [r for r in results if r.get("actual") in ("RESCHEDULED", "ADDRESS_UPDATED", "PREPAID_SWITCHED")]
    avg_cost = round(sum(r["cost_inr"] for r in rescued) / len(rescued), 4) if rescued else 0.0
    print(f"\nSummary: {passed_cnt}/{total} passed ({round(passed_cnt/total*100, 1)}%) | Avg AI cost per rescued shipment: ₹{avg_cost}")


if __name__ == "__main__":
    asyncio.run(run())
