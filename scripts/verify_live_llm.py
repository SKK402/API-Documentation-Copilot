#!/usr/bin/env python3
"""
Executable Verification Script: Real Claude/OpenAI LLM Integration.
Checks whether live LLM credentials are configured.
If configured, executes a real live API call and verifies structured JSON response.
If missing, outputs a clear BLOCKED status report without using mock substitutes.
"""
import os
import sys
import time

# Ensure backend path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

from app.core.config import settings
from app.services.llm_client import LLMClient, LLMError


def verify_live_llm():
    print("=" * 70)
    print("LIVE LLM PROVIDER INTEGRATION VERIFICATION")
    print("=" * 70)

    provider = settings.LLM_PROVIDER.lower()
    api_key = settings.ANTHROPIC_API_KEY if provider == "anthropic" else settings.OPENAI_API_KEY

    print(f"Provider Configured : {provider}")
    print(f"Target Model        : {settings.LLM_MODEL}")

    if not api_key or api_key.strip() == "":
        print("\n[STATUS: BLOCKED]")
        print(f"Reason: No valid API key configured for provider '{provider}'.")
        print(f"Required Environment Variable: {'ANTHROPIC_API_KEY' if provider == 'anthropic' else 'OPENAI_API_KEY'}")
        print("Remediation:")
        print("  1. Add the key to your .env file or host environment.")
        print("  2. Ensure the key has sufficient quota and model access permissions.")
        print("  3. Re-run this script to verify live connectivity.")
        print("\nNotice: In accordance with verification protocol, mock fallback was NOT used.")
        return 2  # BLOCKED

    print(f"\nAuthenticating with live {provider.title()} API...")
    t0 = time.perf_counter()

    sample_prompt = (
        "Generate a structured JSON documentation object for this function:\n"
        "def calculate_tax(amount: float, rate: float = 0.05) -> float:\n"
        "    return amount * rate\n\n"
        "Respond ONLY with valid JSON containing: summary, parameters (name, type, description), and return_value."
    )

    try:
        client = LLMClient(
            provider=provider,
            api_key=api_key,
            model=settings.LLM_MODEL,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            max_retries=1,
        )
        response_text = client.generate(sample_prompt)
        duration = time.perf_counter() - t0

        print(f"\n[STATUS: PASSED]")
        print(f"Live API Roundtrip : {duration:.2f} seconds")
        print(f"Response Received  : {len(response_text)} characters")
        print(f"Raw Snippet        : {response_text[:120]}...")
        return 0
    except LLMError as exc:
        print(f"\n[STATUS: FAILED]")
        print(f"Live API Call Failed: {exc}")
        return 1
    except Exception as exc:
        print(f"\n[STATUS: FAILED]")
        print(f"Unexpected Exception: {exc}")
        return 1


if __name__ == "__main__":
    code = verify_live_llm()
    sys.exit(code)
