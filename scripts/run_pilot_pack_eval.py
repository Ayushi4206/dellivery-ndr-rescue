import glob
import json
import os
import sys
from collections import Counter
from backend.safety import is_stop_message, mask_pii, check_outbound_guardrail


def run_pilot_pack_benchmark():
    files = glob.glob("data/**/*conv*.json*", recursive=True) + glob.glob("*conv*.json*")
    if not files:
        print("No local pilot-pack conversation file found in data/.")
        print("Place the extracted pilot pack JSON/JSONL inside a data/ folder and re-run:")
        print("  python scripts/run_pilot_pack_eval.py")
        return

    path = files[0]
    records = []
    with open(path, "r", encoding="utf-8") as f:
        if path.endswith(".jsonl"):
            records = [json.loads(line) for line in f if line.strip()]
        else:
            raw = json.load(f)
            records = raw if isinstance(raw, list) else raw.get("conversations", raw.get("items", []))

    lang_counts = Counter()
    stop_detected = 0
    pii_masked_count = 0
    total_turns = 0

    for rec in records:
        lang = rec.get("language", "unknown")
        lang_counts[lang] += 1
        msgs = rec.get("messages") or rec.get("turns") or []
        for m in msgs:
            text = m.get("text") or m.get("content") or (m if isinstance(m, str) else "")
            if not text:
                continue
            total_turns += 1
            if is_stop_message(text):
                stop_detected += 1
            masked, pii_map = mask_pii(text, {})
            if pii_map:
                pii_masked_count += 1

    print(f"=== Pilot Pack Benchmark ({len(records)} conversations, {total_turns} turns) ===")
    print(f"Source file: {path}")
    print("Language breakdown:", dict(lang_counts))
    print(f"Deterministic STOP opt-outs caught: {stop_detected}")
    print(f"Turns with PII safely masked before LLM: {pii_masked_count}")


if __name__ == "__main__":
    run_pilot_pack_benchmark()
