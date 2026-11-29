import os
import sys
import httpx
import json
import base64
import time
from dotenv import load_dotenv

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "backend", ".env"))
token = os.getenv("GITHUB_TOKEN")
headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github.v3+json",
}
client = httpx.Client(headers=headers, timeout=20)
repo = "SKK402/API-Documentation-Copilot"
branch_name = "test-e2e-clean-pr-verification"
file_path = "backend/app/services/clean_helper.py"

clean_code = '''"""
Clean helper utility module for documentation verification testing.
"""


def get_api_service_version() -> str:
    """Returns the current API service release version identifier."""
    return "1.0.0"
# Live webhook trigger comment
'''
encoded = base64.b64encode(clean_code.encode("utf-8")).decode("utf-8")
get_f = client.get(f"https://api.github.com/repos/{repo}/contents/{file_path}?ref={branch_name}").json()

commit_payload = {
    "message": "test: trigger live GitHub webhook delivery for PR synchronize",
    "content": encoded,
    "branch": branch_name,
    "sha": get_f["sha"],
}
c_res = client.put(f"https://api.github.com/repos/{repo}/contents/{file_path}", json=commit_payload)
print(f"Commit push status: {c_res.status_code}")
new_sha = c_res.json().get("commit", {}).get("sha")
print(f"New Commit SHA: {new_sha}")

print("Waiting 6 seconds for GitHub webhook dispatch...")
time.sleep(6)

deliveries = client.get(f"https://api.github.com/repos/{repo}/hooks/718347438/deliveries").json()
print(f"\nTotal deliveries received: {len(deliveries)}")
for d in deliveries[:5]:
    print(f"Delivery {d.get('id')}: Event={d.get('event')}, Status={d.get('status')}, HTTP={d.get('status_code')}, DeliveredAt={d.get('delivered_at')}")

# Inspect the most recent delivery in detail
latest_id = deliveries[0]["id"]
detail = client.get(f"https://api.github.com/repos/{repo}/hooks/718347438/deliveries/{latest_id}").json()
print(f"\nDetailed Delivery ID: {latest_id}")
print(f"  Event       : {detail.get('event')}")
print(f"  GUID / ID   : {detail.get('guid')}")
print(f"  Status Code : {detail.get('status_code')}")
print(f"  HMAC-SHA256 : {detail.get('request', {}).get('headers', {}).get('X-Hub-Signature-256')}")
print(f"  User-Agent  : {detail.get('request', {}).get('headers', {}).get('User-Agent')}")
print(f"  Response    : {detail.get('response', {}).get('payload')}")
