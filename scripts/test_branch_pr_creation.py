import os
import sys
import httpx
import json
import base64
from dotenv import load_dotenv

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "backend", ".env"))
token = os.getenv("GITHUB_TOKEN")
headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github.v3+json",
}
client = httpx.Client(headers=headers, timeout=30)
repo = "SKK402/API-Documentation-Copilot"

print("=" * 70)
print("BRANCH AND PR CREATION TEST")
print("=" * 70)

# 1. Base Commit
base_ref = client.get(f"https://api.github.com/repos/{repo}/git/ref/heads/main").json()
base_sha = base_ref["object"]["sha"]
print("\n[STEP 1] BASE COMMIT")
print(f"Base Ref: refs/heads/main")
print(f"Base SHA: {base_sha}")

# 2. Create Branch
branch_name = "test-e2e-clean-pr-verification"
ref_payload = {"ref": f"refs/heads/{branch_name}", "sha": base_sha}

check_ref = client.get(f"https://api.github.com/repos/{repo}/git/ref/heads/{branch_name}")
if check_ref.status_code == 200:
    print(f"\n[STEP 2] Branch {branch_name} already exists. Using existing ref.")
    branch_ref_response = check_ref.json()
else:
    create_ref = client.post(f"https://api.github.com/repos/{repo}/git/refs", json=ref_payload)
    print(f"\n[STEP 2] Branch Creation HTTP Status: {create_ref.status_code}")
    branch_ref_response = create_ref.json()

print("Branch Ref API Response:")
print(json.dumps(branch_ref_response, indent=2))

# 3. Add clean Python file to branch
clean_code = '''"""
Clean helper utility module for documentation verification testing.
"""


def format_status_badge(service_name: str, is_active: bool = True) -> str:
    """
    Formats a markdown badge string representing the operational status of a service.

    Parameters:
        service_name: The display name of the target service.
        is_active: Boolean flag indicating if service is active.

    Returns:
        A formatted markdown string badge.
    """
    status_label = "ACTIVE" if is_active else "INACTIVE"
    return f"[{service_name}]: {status_label}"
'''
file_path = "backend/app/services/clean_helper.py"
encoded_content = base64.b64encode(clean_code.encode("utf-8")).decode("utf-8")

get_f = client.get(f"https://api.github.com/repos/{repo}/contents/{file_path}?ref={branch_name}")
commit_payload = {
    "message": "test: add clean helper module with complete documentation",
    "content": encoded_content,
    "branch": branch_name,
}
if get_f.status_code == 200:
    commit_payload["sha"] = get_f.json()["sha"]

commit_resp = client.put(f"https://api.github.com/repos/{repo}/contents/{file_path}", json=commit_payload)
print(f"\n[STEP 3] Commit File HTTP Status: {commit_resp.status_code}")
commit_data = commit_resp.json()
head_sha = commit_data.get("commit", {}).get("sha", base_sha)
print(f"Head SHA: {head_sha}")

# 4. Create Pull Request
# Check if PR already exists
existing_prs = client.get(f"https://api.github.com/repos/{repo}/pulls?head=SKK402:{branch_name}&state=all").json()
if existing_prs and len(existing_prs) > 0:
    pr_data = existing_prs[0]
    print(f"\n[STEP 4] PR already exists for branch {branch_name}")
else:
    pr_payload = {
        "title": "Test E2E: Clean PR Documentation Verification",
        "head": branch_name,
        "base": "main",
        "body": "Automated clean PR to verify documentation verification passes with state: success in blocking mode.",
    }
    create_pr = client.post(f"https://api.github.com/repos/{repo}/pulls", json=pr_payload)
    print(f"\n[STEP 4] PR Creation HTTP Status: {create_pr.status_code}")
    pr_data = create_pr.json()

pr_number = pr_data.get("number")
pr_url = pr_data.get("html_url")
print("PR Creation Details:")
print(f"  PR Number : {pr_number}")
print(f"  PR URL    : {pr_url}")
print(f"  Base SHA  : {pr_data.get('base', {}).get('sha')}")
print(f"  Head SHA  : {pr_data.get('head', {}).get('sha')}")
print(f"  PR State  : {pr_data.get('state')}")
