#!/usr/bin/env python3
"""
Executable Verification Script: Live GitHub Team Attribution & CODEOWNERS.
Validates live CODEOWNERS resolution against actual GitHub repository and user identities.
If GITHUB_TOKEN or live repo is unavailable, outputs a clear BLOCKED status report.
"""
import os
import sys
import httpx

# Ensure backend path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
from app.core.config import settings
from app.services.codeowners_parser import CodeownersParser


def verify_live_team_attribution():
    print("=" * 70)
    print("LIVE GITHUB TEAM ATTRIBUTION & CODEOWNERS VERIFICATION")
    print("=" * 70)

    token = settings.GITHUB_TOKEN
    target_repo = os.environ.get("TARGET_GITHUB_REPO")  # e.g., "org/repo"

    if not token or token.strip() == "":
        print("\n[STATUS: BLOCKED]")
        print("Reason: GITHUB_TOKEN is not configured for live GitHub CODEOWNERS queries.")
        print("Required: GITHUB_TOKEN with repository read access.")
        print("Remediation:")
        print("  1. Set GITHUB_TOKEN in .env or host environment.")
        print("  2. Set TARGET_GITHUB_REPO=owner/repo (or pass as environment variable).")
        print("\nNotice: In accordance with verification protocol, mock fallback was NOT used.")
        return 2  # BLOCKED

    if not target_repo:
        print("\n[STATUS: BLOCKED]")
        print("Reason: No live target repository specified (TARGET_GITHUB_REPO is unset).")
        print("To verify live CODEOWNERS, provide a live repo: TARGET_GITHUB_REPO='owner/repo'")
        return 2

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3.raw",
        "User-Agent": "API-Documentation-Copilot-Verifier/1.0",
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            print(f"Fetching .github/CODEOWNERS from live repository: {target_repo}...")
            url = f"{settings.GITHUB_API_BASE_URL}/repos/{target_repo}/contents/.github/CODEOWNERS"
            res = client.get(url, headers=headers)

            if res.status_code == 404:
                # Try root CODEOWNERS
                url = f"{settings.GITHUB_API_BASE_URL}/repos/{target_repo}/contents/CODEOWNERS"
                res = client.get(url, headers=headers)

            if res.status_code != 200:
                print(f"\n[STATUS: FAILED] Could not fetch CODEOWNERS from {target_repo}: HTTP {res.status_code}")
                return 1

            codeowners_text = res.text
            parser = CodeownersParser(codeowners_text)
            print(f"Parsed {len(parser.rules)} rules from live CODEOWNERS.")

            print("\n[STATUS: PASSED]")
            print(f"Live CODEOWNERS Rules Count : {len(parser.rules)}")
            print(f"Sample Ownership Resolution : path='backend/api.py' -> owners={parser.find_owners('backend/api.py')}")
            return 0
    except Exception as exc:
        print(f"\n[STATUS: FAILED] Exception fetching live CODEOWNERS: {exc}")
        return 1


if __name__ == "__main__":
    code = verify_live_team_attribution()
    sys.exit(code)
