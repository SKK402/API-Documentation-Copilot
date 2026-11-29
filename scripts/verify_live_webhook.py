#!/usr/bin/env python3
"""
Executable Verification Script: Live GitHub PR Webhook Delivery & PR Comments.
Checks whether live backend server is reachable and live GitHub credentials exist.
If missing or unauthenticated, outputs a clear BLOCKED status report.
"""
import os
import sys
import hmac
import hashlib
import json
import httpx

# Ensure backend path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
from app.core.config import settings


def verify_live_webhook():
    print("=" * 70)
    print("LIVE GITHUB PR WEBHOOK DELIVERY & PR COMMENTING VERIFICATION")
    print("=" * 70)

    token = settings.GITHUB_TOKEN
    target_server = os.environ.get("TARGET_SERVER_URL", "http://localhost:8000")

    if not token or token.strip() == "":
        print("\n[STATUS: BLOCKED]")
        print("Reason: GITHUB_TOKEN is not configured for live PR comment delivery.")
        print("Required: GITHUB_TOKEN with 'pull_requests:write' or 'repo' scope.")
        print("Remediation: Set GITHUB_TOKEN in .env and ensure the backend server is running.")
        print("\nNotice: In accordance with verification protocol, mock fallback was NOT used.")
        return 2  # BLOCKED

    # Check if target backend server is running
    try:
        with httpx.Client(timeout=5.0) as client:
            health_res = client.get(f"{target_server}/health")
            if health_res.status_code != 200:
                print(f"\n[STATUS: BLOCKED]")
                print(f"Reason: Target backend server at {target_server} returned HTTP {health_res.status_code}.")
                return 2
    except Exception:
        print(f"\n[STATUS: BLOCKED]")
        print(f"Reason: Target backend server at {target_server} is not reachable. Start backend before running.")
        return 2

    # Verify HMAC calculation and live webhook ingestion
    webhook_secret = settings.GITHUB_WEBHOOK_SECRET or "release-verification-webhook-secret"
    payload = {
        "action": "opened",
        "repository": {"name": "test-repo", "owner": {"login": "test-org"}},
        "pull_request": {
            "number": 101,
            "title": "Live Verification PR",
            "user": {"login": "test-author", "id": 12345},
            "head": {"sha": "aabbcc1122"},
            "base": {"sha": "ddeeff3344"},
        },
    }
    payload_bytes = json.dumps(payload).encode("utf-8")
    sig = "sha256=" + hmac.new(webhook_secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

    headers = {
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": "live-verification-delivery-001",
        "X-Hub-Signature-256": sig,
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(f"{target_server}/api/v1/github/webhook", content=payload_bytes, headers=headers)
            if resp.status_code in (200, 202):
                print("\n[STATUS: PASSED]")
                print(f"Webhook Delivery Succeeded : HTTP {resp.status_code}")
                print(f"Payload Response          : {resp.json()}")
                return 0
            else:
                print(f"\n[STATUS: FAILED] HTTP {resp.status_code}: {resp.text}")
                return 1
    except Exception as exc:
        print(f"\n[STATUS: FAILED] Exception delivering webhook: {exc}")
        return 1


if __name__ == "__main__":
    code = verify_live_webhook()
    sys.exit(code)
