import pytest
import httpx
from unittest.mock import AsyncMock, MagicMock, patch
from backend.safety import is_stop_message, mask_pii, unmask_pii, check_outbound_guardrail
from backend.tms_client import TMSClient, validate_reattempt_date


def test_stop_detection():
    assert is_stop_message("STOP") is True
    assert is_stop_message("stop messaging me please") is True
    assert is_stop_message("बंद करो") is True
    assert is_stop_message("நிறுத்து") is True
    assert is_stop_message("Please deliver tomorrow morning") is False


def test_pii_masking_preserves_pincode_and_landmark():
    text = "Hi, I am Kavya Sharma. Call 9876543210, deliver to Flat 12B near Metro Gate 2, 110001"
    masked, pii_map = mask_pii(text, {}, customer_name="Kavya Sharma")
    assert "9876543210" not in masked
    assert "Kavya Sharma" not in masked
    assert "Flat 12B" not in masked
    assert "110001" in masked
    assert "Metro Gate 2" in masked
    assert unmask_pii(masked, pii_map) == text


def test_outbound_guardrail_blocks_refund_or_discount():
    ok, status = check_outbound_guardrail("Sure, we will give you a ₹100 discount on this order.")
    assert ok is False and status == "BLOCKED_PROMISE"

    ok2, status2 = check_outbound_guardrail("We have scheduled your re-attempt for tomorrow morning.")
    assert ok2 is True and status2 == "PASS"


def test_reattempt_date_never_sunday():
    # 2026-12-27 is a Sunday; validator must shift it off Sunday
    result = validate_reattempt_date("2026-12-27")
    from datetime import datetime
    assert datetime.strptime(result, "%Y-%m-%d").weekday() != 6


@pytest.mark.asyncio
async def test_tms_retries_on_500_with_same_idempotency_key():
    client = TMSClient(api_key="test_key", base_url="https://mock-tms.local")
    captured_keys = []

    resp_500 = MagicMock(spec=httpx.Response)
    resp_500.status_code = 500
    resp_500.text = "Internal Server Error"
    resp_500.headers = {}

    resp_200 = MagicMock(spec=httpx.Response)
    resp_200.status_code = 200
    resp_200.text = '{"status": "scheduled"}'
    resp_200.json.return_value = {"status": "scheduled"}
    resp_200.headers = {}

    call_count = 0

    async def fake_request(method, url, json=None, headers=None):
        nonlocal call_count
        call_count += 1
        captured_keys.append(headers.get("Idempotency-Key"))
        return resp_500 if call_count == 1 else resp_200

    with patch("httpx.AsyncClient.request", new=AsyncMock(side_effect=fake_request)):
        res = await client.schedule_reattempt("DLV12345", "2026-12-28", "morning")
        assert res["status"] == "scheduled"
        assert call_count == 2
        assert captured_keys[0] is not None
        assert captured_keys[0] == captured_keys[1]  # Exact same Idempotency-Key on retry

def test_hinglish_stop_opt_out():
    from backend.safety import is_stop_message
    assert is_stop_message("stop bhejna band karo") is True
