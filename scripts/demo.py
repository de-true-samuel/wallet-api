"""Concurrency demo: fire parallel transfers at the running API, then print reconciliation.

    docker compose up -d && make demo          (runs inside the api container)

Exit code 0 only if every expectation holds and the ledger reconciles."""

import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from wallet.db.session import get_session_factory
from wallet.services import auth_service

BASE = os.environ.get("API_URL", "http://localhost:8000")
PASSWORD = "demo-password-123"


def call(method, path, body=None, token=None, key=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def signup(prefix):
    email = f"{prefix}-{uuid.uuid4().hex[:6]}@wallets.dev"
    call("POST", "/v1/auth/register", {"email": email, "password": PASSWORD})
    _, tokens = call("POST", "/v1/auth/login", {"email": email, "password": PASSWORD})
    return tokens["access_token"]


def wallet(token):
    return call("POST", "/v1/wallets", {"currency": "USD"}, token)[1]["id"]


def balance(token, wallet_id):
    return call("GET", f"/v1/wallets/{wallet_id}", token=token)[1]["balance"]


def transfer(token, src, dst, amount, key=None):
    return call("POST", "/v1/transfers",
                {"from_wallet_id": src, "to_wallet_id": dst, "amount": amount},
                token, key or uuid.uuid4().hex)


def main() -> int:
    ok = True

    def check(label, condition, detail=""):
        nonlocal ok
        ok &= bool(condition)
        print(f"  [{'PASS' if condition else 'FAIL'}] {label} {detail}")

    admin_email = f"demo-admin-{uuid.uuid4().hex[:6]}@wallets.dev"
    auth_service.create_user(get_session_factory(), admin_email, PASSWORD, role="admin")
    admin = call("POST", "/v1/auth/login", {"email": admin_email, "password": PASSWORD})[1]
    admin_token = admin["access_token"]

    alice_t, bob_t = signup("alice"), signup("bob")
    a, b = wallet(alice_t), wallet(bob_t)
    for w in (a, b):
        call("POST", f"/v1/admin/wallets/{w}/deposit", {"amount": 10_000}, admin_token,
             uuid.uuid4().hex)

    print("\n1) 100 parallel debits of 150 from a wallet holding 10,000")
    with ThreadPoolExecutor(32) as pool:
        results = list(pool.map(lambda _: transfer(alice_t, a, b, 150), range(100)))
    codes = Counter(status for status, _ in results)
    expected = 10_000 // 150
    print(f"  outcomes: {dict(codes)}")
    check("exactly floor(10000/150) succeeded", codes[201] == expected,
          f"({codes[201]}/{expected})")
    check("alice never overdrawn", balance(alice_t, a) == 10_000 - expected * 150)

    print("\n2) 60 simultaneous A->B and 60 B->A transfers (deadlock check)")
    with ThreadPoolExecutor(32) as pool:
        jobs = [(alice_t, a, b), (bob_t, b, a)] * 60
        crossing = list(pool.map(lambda j: transfer(j[0], j[1], j[2], 1), jobs))
    check("no errors or deadlocks", {s for s, _ in crossing} <= {201, 422},
          f"({dict(Counter(s for s, _ in crossing))})")

    print("\n3) one Idempotency-Key fired 20 times")
    key, before = uuid.uuid4().hex, balance(alice_t, a)
    with ThreadPoolExecutor(20) as pool:
        replays = list(pool.map(lambda _: transfer(alice_t, a, b, 10, key), range(20)))
    check("all 20 answers identical", len({json.dumps(r[1], sort_keys=True) for r in replays}) == 1)
    check("money moved exactly once", before - balance(alice_t, a) == 10)

    print("\n4) reconciliation")
    _, report = call("GET", "/v1/admin/reconciliation", token=admin_token)
    print(json.dumps(report, indent=2))
    check("ledger reconciles (SUM(entries)==balance, total money constant)", report["ok"])
    print("\nRESULT:", "ALL CHECKS PASSED" if ok else "FAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
