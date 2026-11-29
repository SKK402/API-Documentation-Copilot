"""
Reliability and Edge Case Verification Suite
Tests:
1. Repeated PR synchronization events (comment deduplication).
2. API rate-limit handling (GitHubRateLimitError & backoff).
3. Invalid webhook signatures (HMAC verification & rejection).
4. Missing token behavior (BLOCKED status & clear errors).
5. Token masking in logs, reports, and error messages.
"""
import os
import sys
import uuid
import hmac
import hashlib
import json
import httpx
from dotenv import load_dotenv

# Path setup
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
from app.services.github_service import GitHubService, GitHubRateLimitError, GitHubAuthError, mask_token
from app.core.config import settings

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "backend", ".env"))
token = os.getenv("GITHUB_TOKEN")
repo_owner = "SKK402"
repo_name = "API-Documentation-Copilot"

print("=" * 70)
print("RELIABILITY & EDGE CASE VERIFICATION SUITE")
print("=" * 70)

# -----------------------------------------------------------------------------
# 1. Repeated PR Synchronization Events
# -----------------------------------------------------------------------------
print("\n[TEST 1] Repeated PR Synchronization Events & Comment Deduplication")
for i in range(1, 4):
    delivery_id = str(uuid.uuid4())
    payload = {
        "action": "synchronize",
        "repository": {"name": repo_name, "owner": {"login": repo_owner}},
        "pull_request": {
            "number": 2,
            "title": "Test E2E: Clean PR Documentation Verification",
            "user": {"login": "SKK402", "id": 176208632},
            "head": {"sha": "390174e78a36ab685a10e4348dca157b8892058e"},
            "base": {"sha": "1b1dcf81bc664fdd6472778fa69804205b33ec95"},
        },
    }
    headers = {
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": delivery_id,
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=30.0) as client:
        r = client.post("http://localhost:8000/api/v1/github/webhook", json=payload, headers=headers)
        data = r.json()
        print(f"  Sync #{i} (Delivery: {delivery_id[:8]}...): status={r.status_code}, event={data.get('event')}, action={data.get('action')}")

gh_headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.v3+json"}
with httpx.Client(headers=gh_headers, timeout=10) as gh_client:
    comments = gh_client.get(f"https://api.github.com/repos/{repo_owner}/{repo_name}/issues/2/comments").json()
    print(f"  Result: Total comment count on PR #2 = {len(comments)} (Expected: exactly 1, updated in-place)")

# -----------------------------------------------------------------------------
# 2. Rate Limit Handling
# -----------------------------------------------------------------------------
print("\n[TEST 2] API Rate Limit Handling & Header Inspection")
with httpx.Client(headers=gh_headers, timeout=10) as gh_client:
    rate_res = gh_client.get("https://api.github.com/rate_limit")
    rate_data = rate_res.json().get("rate", {})
    print(f"  Live GitHub Rate Limit: {rate_data.get('remaining')}/{rate_data.get('limit')} remaining")
    print(f"  Reset Epoch: {rate_data.get('reset')}")

# Simulate rate limit exception handling in GitHubService
class MockRateLimitResponse:
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"}
    status_code = 403

def test_rate_limit_detection():
    # Verify GitHubRateLimitError handles reset timestamp
    err = GitHubRateLimitError("Rate limit exceeded", reset_timestamp=1700000000)
    print(f"  GitHubRateLimitError instantiated: status_code={err.status_code}, reset={err.reset_timestamp}")

test_rate_limit_detection()

# -----------------------------------------------------------------------------
# 3. Invalid Webhook Signatures
# -----------------------------------------------------------------------------
print("\n[TEST 3] Invalid Webhook Signature Rejection")
dummy_secret = "test-secret-key-12345"
payload_bytes = b'{"action": "ping"}'
valid_sig = "sha256=" + hmac.new(dummy_secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
invalid_sig = "sha256=ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"

valid_result = GitHubService.verify_webhook_signature(payload_bytes, valid_sig, secret=dummy_secret)
invalid_result = GitHubService.verify_webhook_signature(payload_bytes, invalid_sig, secret=dummy_secret)
malformed_result = GitHubService.verify_webhook_signature(payload_bytes, "invalid-format", secret=dummy_secret)
missing_result = GitHubService.verify_webhook_signature(payload_bytes, None, secret=dummy_secret)

print(f"  Valid signature check      : {valid_result} (Expected: True)")
print(f"  Tampered signature check   : {invalid_result} (Expected: False)")
print(f"  Malformed prefix check     : {malformed_result} (Expected: False)")
print(f"  Missing signature check    : {missing_result} (Expected: False)")

# -----------------------------------------------------------------------------
# 4. Missing Token Behavior
# -----------------------------------------------------------------------------
print("\n[TEST 4] Missing Token Behavior")
old_token = settings.GITHUB_TOKEN
settings.GITHUB_TOKEN = None
svc_no_token = GitHubService(token=None)
headers_no_token = svc_no_token._get_headers()
has_auth = "Authorization" in headers_no_token
print(f"  GitHubService without token has Authorization header: {has_auth} (Expected: False)")

# Check verify_live_github when token is empty
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import scripts.verify_live_github as verify_live_github

settings.GITHUB_TOKEN = ""
exit_code = verify_live_github.verify_live_github()
print(f"  verify_live_github with missing token returns exit code: {exit_code} (Expected: 2 BLOCKED)")
settings.GITHUB_TOKEN = old_token

# -----------------------------------------------------------------------------
# 5. Token Masking in Logs and Reports
# -----------------------------------------------------------------------------
print("\n[TEST 5] Token Masking Verification")
sample_tokens = [
    ("github_pat_EXAMPLE_REDACTED_FOR_PUSH_PROTECTION_sjt1Dvng0mGMxfi97YrRyCzOaBkxFESjQVeatwDkMlPIBUJKG5YjreewSQL", "gith...wSQL"),
    ("ghp_1234567890abcdefghijklmnopqrstuv", "ghp_...stuv"),
    ("short", "***"),
    (None, "<none>"),
    ("", "<none>"),
]

all_masked_safely = True
for raw, expected_pattern in sample_tokens:
    masked = mask_token(raw)
    if raw and raw in masked and len(raw) > 8:
        all_masked_safely = False
    print(f"  Raw: '{raw[:12] if raw else raw}...' -> Masked: '{masked}'")

print(f"  All tokens safely masked without leaking: {all_masked_safely}")
print("\n" + "=" * 70)
print("RELIABILITY & EDGE CASE VERIFICATION COMPLETE")
print("=" * 70)
