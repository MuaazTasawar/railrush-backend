"""One purchase from sign-up to a confirmed booking, over HTTP, against a running demo stack.

    python scripts/stack_smoke.py http://127.0.0.1:8080 --env-file .env

Uses only the standard library. The demo data (manage.py seed_demo) must be loaded, and the mock gateway must be
enabled, because the script signs the payment event itself with PAYMENT_WEBHOOK_SECRET from the env file. It leaves
one user and one booking behind, so never point it at a real site.
"""

import argparse
import hashlib
import hmac
import json
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path


def read_secret(env_file, name):
    for line in Path(env_file).read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip()
    sys.exit(f"{name} is not in {env_file}")


class Client:
    def __init__(self, base, insecure):
        self.base = base.rstrip("/")
        self.context = ssl._create_unverified_context() if insecure else None

    def call(self, expected, method, path, body=None, raw=None, **headers):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        headers = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        request = urllib.request.Request(self.base + path, data, headers, method=method)
        try:
            response = urllib.request.urlopen(request, context=self.context, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            text = response.read()
        ok = response.status == expected
        print(f"[{'PASS' if ok else 'FAIL'}] {method} {path} -> {response.status}")
        if not ok:
            sys.exit(f"expected {expected}, got: {text[:500]!r}")
        is_json = "json" in (response.headers.get("Content-Type") or "")
        return json.loads(text) if text and is_json else None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--insecure", action="store_true", help="accept a self-signed certificate")
    args = parser.parse_args()
    if not args.base_url.startswith(("http://", "https://")):
        parser.error("base_url must start with http:// or https://")
    webhook_secret = read_secret(args.env_file, "PAYMENT_WEBHOOK_SECRET")
    call = Client(args.base_url, args.insecure).call

    account = {"email": f"smoke-{secrets.token_hex(6)}@example.com", "password": secrets.token_hex(16)}
    tokens = call(201, "POST", "/api/auth/register/", account)
    me = {"Authorization": f"Bearer {tokens['access']}"}

    day = date.today() + timedelta(days=3)
    runs = call(200, "GET", f"/api/catalog/runs/?origin=KHI&destination=LHE&date={day}")["results"]
    if not runs:
        sys.exit("No run found. Load the demo data first: manage.py seed_demo")
    run = runs[0]["id"]

    ticket = call(201, "POST", f"/api/waitroom/{run}/join/", **me)
    for _ in range(30):
        if ticket["state"] == "admitted":
            break
        time.sleep(1)
        ticket = call(200, "GET", f"/api/waitroom/{run}/me/", **me)
    buyer = {**me, "X_Waitroom_Pass": ticket["waitroom_pass"]}

    coach = call(200, "GET", f"/api/catalog/runs/{run}/seats/")["coaches"][0]
    names = (f"{coach['number']}-{r}{c}" for r in range(1, coach["rows"] + 1) for c in coach["columns"])
    seat = next(name for name in names if name not in coach["unavailable"])
    call(201, "POST", f"/api/holds/{run}/", {"seats": [seat]}, **buyer)
    booking = call(201, "POST", "/api/bookings/", {"run_id": run}, Idempotency_Key=secrets.token_hex(16), **me)
    payment = call(201, "POST", f"/api/bookings/{booking['id']}/pay/", **me)["payment"]

    event = {"provider_ref": payment["provider_ref"], "status": "succeeded", "amount_pkr": booking["total_pkr"]}
    raw = json.dumps(event).encode()
    signature = hmac.new(webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    call(400, "POST", "/api/payments/webhook/", raw=raw, X_Gateway_Signature="0" * 64)
    call(200, "POST", "/api/payments/webhook/", raw=raw, X_Gateway_Signature=signature)
    status = call(200, "GET", f"/api/bookings/{booking['id']}/", **me)["status"]
    if status != "confirmed":
        sys.exit(f"the booking is {status}, not confirmed")

    call(404, "GET", "/internal/metrics")
    call(204, "POST", "/api/auth/logout-all/", **me)
    call(401, "POST", "/api/auth/refresh/", {"refresh": tokens["refresh"]})
    print("Stack smoke test passed.")


if __name__ == "__main__":
    main()
