#!/usr/bin/env python3
"""
Master Live Integration Verification Runner.
Executes all individual live verification checks and aggregates results.
"""
import subprocess
import sys
import os

SCRIPTS = [
    ("Real Claude/OpenAI LLM Integration", "verify_live_llm.py"),
    ("Real GitHub Repository Integration", "verify_live_github.py"),
    ("GitHub PR Webhook & Commenting", "verify_live_webhook.py"),
    ("Live Team Attribution & CODEOWNERS", "verify_live_team_attribution.py"),
]


def run_all_live_verifications():
    print("#" * 75)
    print("API DOCUMENTATION COPILOT — LIVE INTEGRATIONS READINESS RUNNER")
    print("#" * 75)

    base_dir = os.path.dirname(os.path.abspath(__file__))
    results = []

    for name, script_name in SCRIPTS:
        script_path = os.path.join(base_dir, script_name)
        print(f"\n>>> Running: {name} ({script_name})...")
        res = subprocess.run([sys.executable, script_path], capture_output=True, text=True)
        print(res.stdout.strip())
        if res.stderr.strip():
            print(res.stderr.strip())

        if res.returncode == 0:
            status = "PASSED"
        elif res.returncode == 2:
            status = "BLOCKED"
        else:
            status = "FAILED"
        results.append((name, status))

    print("\n" + "=" * 75)
    print("LIVE INTEGRATIONS READINESS SUMMARY")
    print("=" * 75)
    for name, status in results:
        print(f"{name:<45} : {status}")
    print("=" * 75)

    # Return non-zero if any failed or blocked
    if any(s == "FAILED" for _, s in results):
        return 1
    if any(s == "BLOCKED" for _, s in results):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(run_all_live_verifications())
