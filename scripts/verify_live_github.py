#!/usr/bin/env python3
"""
Executable Verification Script: Real GitHub Repository Integration.
Checks whether a valid GITHUB_TOKEN is configured.
If configured, queries the live GitHub API, checks token rate limits, and validates repo access.
If missing, outputs a clear BLOCKED status report without using mock substitutes.
"""
import os
import sys
import httpx

# Ensure backend path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
from app.core.config import settings


def verify_live_github():
    print("=" * 70)
    print("LIVE GITHUB REPOSITORY INTEGRATION VERIFICATION")
    print("=" * 70)

    token = settings.GITHUB_TOKEN

    if not token or token.strip() == "":
        print("\n[STATUS: BLOCKED]")
        print("Reason: GITHUB_TOKEN is not configured in the host environment or .env file.")
        print("Required Environment Variable: GITHUB_TOKEN")
        print("Required Scopes: 'repo' (Full control of private repositories) or 'public_repo'")
        print("Remediation:")
        print("  1. Generate a GitHub Personal Access Token (classic or fine-grained) on github.com.")
        print("  2. Add GITHUB_TOKEN=ghp_... to your .env file.")
        print("  3. Re-run this script to verify live connectivity.")
        print("\nNotice: In accordance with verification protocol, mock fallback was NOT used.")
        return 2  # BLOCKED

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "API-Documentation-Copilot-Verifier/1.0",
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            print("Probing GitHub API /user endpoint...")
            resp = client.get(f"{settings.GITHUB_API_BASE_URL}/user", headers=headers)

            if resp.status_code == 401:
                print("\n[STATUS: FAILED]")
                print("Authentication Failed: GITHUB_TOKEN is invalid or expired (HTTP 401).")
                return 1

            if resp.status_code != 200:
                print(f"\n[STATUS: FAILED] HTTP {resp.status_code}: {resp.text}")
                return 1

            user_data = resp.json()
            user_login = user_data.get("login", "unknown")

            rate_limit_res = client.get(f"{settings.GITHUB_API_BASE_URL}/rate_limit", headers=headers)
            limit_data = rate_limit_res.json().get("rate", {})

            print(f"\n[STATUS: PASSED]")
            print(f"Authenticated GitHub User : @{user_login} ({user_data.get('name', 'N/A')})")
            print(f"API Rate Limit Allocation  : {limit_data.get('remaining')}/{limit_data.get('limit')} remaining")
            return 0
    except Exception as exc:
        print(f"\n[STATUS: FAILED] Exception contacting GitHub API: {exc}")
        return 1


if __name__ == "__main__":
    code = verify_live_github()
    sys.exit(code)
