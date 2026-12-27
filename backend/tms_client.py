import asyncio
import hashlib
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import httpx

IST = timezone(timedelta(hours=5, minutes=30))
TMS_BASE_URL = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")


class PerKeyRateLimiter:
    def __init__(self, max_requests: int = 25, window_seconds: float = 60.0):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._timestamps = defaultdict(deque)
        self._locks = defaultdict(asyncio.Lock)

    async def acquire(self, api_key: str):
        async with self._locks[api_key]:
            now = time.monotonic()
            q = self._timestamps[api_key]
            while q and now - q[0] >= self.window_seconds:
                q.popleft()
            if len(q) >= self.max_requests:
                sleep_time = self.window_seconds - (now - q[0]) + 0.1
                await asyncio.sleep(max(sleep_time, 0.1))
                now = time.monotonic()
                while q and now - q[0] >= self.window_seconds:
                    q.popleft()
            q.append(time.monotonic())


rate_limiter = PerKeyRateLimiter(max_requests=25, window_seconds=60.0)


def validate_reattempt_date(date_str: str) -> str:
    today = datetime.now(IST).date()
    try:
        target = datetime.strptime(date_str, "%Y-%m-%d").date()
    except Exception:
        target = today + timedelta(days=1)

    if target < today:
        target = today
    if target > today + timedelta(days=3):
        target = today + timedelta(days=3)
    if target.weekday() == 6:
        target = target + timedelta(days=1)
        if target > today + timedelta(days=3):
            target = target - timedelta(days=2)
    return target.strftime("%Y-%m-%d")


class TMSClient:
    def __init__(self, api_key: str, base_url: str = TMS_BASE_URL):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    def _headers(self, idempotency_key: str = None) -> dict:
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    async def _request(self, method: str, path: str, json_body: dict = None, idempotency_key: str = None, max_retries: int = 5):
        url = f"{self.base_url}{path}"
        backoff = 0.6
        async with httpx.AsyncClient(timeout=15.0) as client:
            for attempt in range(1, max_retries + 1):
                await rate_limiter.acquire(self.api_key)
                try:
                    resp = await client.request(
                        method, url, json=json_body, headers=self._headers(idempotency_key)
                    )
                    if resp.status_code == 429:
                        retry_after = float(resp.headers.get("Retry-After", backoff))
                        await asyncio.sleep(min(retry_after, 5.0))
                        continue
                    if resp.status_code >= 500:
                        if attempt == max_retries:
                            resp.raise_for_status()
                        await asyncio.sleep(backoff)
                        backoff = min(backoff * 2, 6.0)
                        continue
                    resp.raise_for_status()
                    return resp.json() if resp.text else {}
                except (httpx.TimeoutException, httpx.NetworkError):
                    if attempt == max_retries:
                        raise
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 6.0)

    async def get_ndr_by_awb(self, awb: str) -> dict:
        data = await self._request("GET", f"/v1/ndr?awb={awb}")
        if isinstance(data, dict) and "items" in data and data["items"]:
            return data["items"][0]
        if isinstance(data, dict) and "data" in data and data["data"]:
            return data["data"][0]
        return data

    async def list_ndrs(self, status: str = "open", max_pages: int = 2) -> list:
        results = []
        page = 1
        while page and page <= max_pages:
            data = await self._request("GET", f"/v1/ndr?status={status}&page={page}&per_page=50")
            items = data.get("items") or data.get("data") or []
            results.extend(items)
            page = data.get("next_page")
        return results

    async def get_shipment(self, awb: str) -> dict:
        return await self._request("GET", f"/v1/shipments/{awb}")

    async def check_pincode(self, pincode: str) -> dict:
        return await self._request("GET", f"/v1/pincodes/{pincode}")

    def _make_idem_key(self, awb: str, action: str, payload: str) -> str:
        raw = f"{awb}:{action}:{payload}"
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    async def schedule_reattempt(self, awb: str, date_str: str, slot: str, note: str = "Rescheduled via AI"):
        valid_date = validate_reattempt_date(date_str)
        slot_clean = slot.lower() if slot.lower() in ("morning", "afternoon", "evening") else "morning"
        idem_key = self._make_idem_key(awb, "reattempt", f"{valid_date}:{slot_clean}")
        return await self._request(
            "POST",
            f"/v1/shipments/{awb}/reattempt",
            json_body={"date": valid_date, "slot": slot_clean, "note": note},
            idempotency_key=idem_key,
        )

    async def update_address(self, awb: str, line1: str, landmark: str, city: str, pincode: str):
        idem_key = self._make_idem_key(awb, "address", f"{line1}:{pincode}")
        return await self._request(
            "POST",
            f"/v1/shipments/{awb}/address",
            json_body={"line1": line1, "landmark": landmark or "", "city": city or "", "pincode": pincode},
            idempotency_key=idem_key,
        )

    async def switch_prepaid(self, awb: str):
        idem_key = self._make_idem_key(awb, "payment-mode", "prepaid")
        return await self._request(
            "POST",
            f"/v1/shipments/{awb}/payment-mode",
            json_body={"mode": "prepaid"},
            idempotency_key=idem_key,
        )

    async def confirm_rto(self, awb: str, reason: str):
        idem_key = self._make_idem_key(awb, "rto", reason[:30])
        return await self._request(
            "POST",
            f"/v1/shipments/{awb}/rto",
            json_body={"reason": reason},
            idempotency_key=idem_key,
        )

    async def opt_out(self, awb: str):
        idem_key = self._make_idem_key(awb, "opt-out", "stop")
        return await self._request(
            "POST",
            f"/v1/shipments/{awb}/opt-out",
            json_body={},
            idempotency_key=idem_key,
        )
