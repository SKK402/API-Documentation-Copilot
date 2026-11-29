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
branch_name = "test-e2e-clean-pr-verification"

# Update clean Python file to have zero-arg function with docstring
clean_code = '''"""
Clean helper utility module for documentation verification testing.
"""


def get_api_service_version() -> str:
    """Returns the current API service release version identifier."""
    return "1.0.0"
'''
file_path = "backend/app/services/clean_helper.py"
encoded_content = base64.b64encode(clean_code.encode("utf-8")).decode("utf-8")

get_f = client.get(f"https://api.github.com/repos/{repo}/contents/{file_path}?ref={branch_name}")
commit_payload = {
    "message": "test: update clean helper with zero-arg fully documented function",
    "content": encoded_content,
    "branch": branch_name,
    "sha": get_f.json()["sha"],
}

commit_resp = client.put(f"https://api.github.com/repos/{repo}/contents/{file_path}", json=commit_payload)
print(f"Commit File HTTP Status: {commit_resp.status_code}")
head_sha = commit_resp.json()["commit"]["sha"]
print(f"New Head SHA: {head_sha}")
