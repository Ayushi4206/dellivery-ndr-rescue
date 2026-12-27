import re
from typing import Tuple

PHONE_RE = re.compile(r"(?:\+91[\-\s]?)?[6-9]\d{9}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
UNIT_RE = re.compile(
    r"\b(?:flat|house|h\.?\s*no\.?|apt|apartment|plot|door|room|block)\s*(?:no\.?|#)?\s*[A-Za-z0-9\-/]+\b",
    re.IGNORECASE,
)
STOP_RE = re.compile(
    r"(?:^\s*stop\s*$|\bstop\s+(?:messag|text|bhejn|karo)|\bband\s*karo\b|\bunsubscribe\b|\bopt[\s-]?out\b|बंद\s*करो|मैसेज\s*मत|நிறுத்து)",
    re.IGNORECASE,
)
FORBIDDEN_PROMISE_RE = re.compile(
    r"\b(refund|cashback|discount|coupon|voucher|free\s+gift|compensat\w*|money\s+back|वापसी|रिफंड|छूट|डिस्काउंट|பணம்\s*திரும்ப|தள்ளுபடி)\b",
    re.IGNORECASE,
)


def is_stop_message(text: str) -> bool:
    return bool(STOP_RE.search(text.strip()))


def mask_pii(text: str, pii_map: dict, customer_name: str = None) -> Tuple[str, dict]:
    updated_map = dict(pii_map or {})
    masked = text

    def _add_token(prefix: str, value: str) -> str:
        for k, v in updated_map.items():
            if v == value:
                return k
        idx = sum(1 for k in updated_map if k.startswith(f"[{prefix}_")) + 1
        token = f"[{prefix}_{idx}]"
        updated_map[token] = value
        return token

    if customer_name and len(customer_name.strip()) >= 2:
        pattern = re.compile(re.escape(customer_name.strip()), re.IGNORECASE)
        if pattern.search(masked):
            tok = _add_token("NAME", customer_name.strip())
            masked = pattern.sub(tok, masked)

    for regex, prefix in [(PHONE_RE, "PHONE"), (EMAIL_RE, "EMAIL"), (UNIT_RE, "UNIT")]:
        for match in list(regex.finditer(masked)):
            val = match.group(0)
            tok = _add_token(prefix, val)
            masked = masked.replace(val, tok)

    return masked, updated_map


def unmask_pii(text: str, pii_map: dict) -> str:
    if not text or not pii_map:
        return text
    result = text
    for token, original in pii_map.items():
        result = result.replace(token, original)
    return result


def check_outbound_guardrail(reply_text: str) -> Tuple[bool, str]:
    if FORBIDDEN_PROMISE_RE.search(reply_text or ""):
        return False, "BLOCKED_PROMISE"
    return True, "PASS"
