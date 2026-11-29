"""
Held-out Evaluation Dataset for API Documentation Copilot.
Contains realistic, diverse Python functions covering varied architectures,
complex type hints, default values, decorators, async coroutines, and exceptions.
Used exclusively for objective benchmark evaluation, completely separate from development tests.
"""
from __future__ import annotations

from typing import Any, Dict, List

HELD_OUT_FUNCTIONS = [
    {
        "id": "fn_01_currency_converter",
        "name": "convert_currency",
        "file_path": "services/currency.py",
        "source": (
            "def convert_currency(amount: float, from_curr: str, to_curr: str = 'USD', *, round_digits: int = 2) -> float:\n"
            "    if amount < 0:\n"
            "        raise ValueError('Amount must be non-negative')\n"
            "    rates = {'EUR': 1.08, 'GBP': 1.25, 'USD': 1.0, 'JPY': 0.0067}\n"
            "    if from_curr not in rates or to_curr not in rates:\n"
            "        raise KeyError(f'Unsupported currency: {from_curr} -> {to_curr}')\n"
            "    usd_val = amount * rates[from_curr]\n"
            "    return round(usd_val / rates[to_curr], round_digits)\n"
        ),
        "expected_ast": {
            "name": "convert_currency",
            "parameters": [
                {"name": "amount", "type": "float", "default": None, "kw_only": False},
                {"name": "from_curr", "type": "str", "default": None, "kw_only": False},
                {"name": "to_curr", "type": "str", "default": "'USD'", "kw_only": False},
                {"name": "round_digits", "type": "int", "default": "2", "kw_only": True},
            ],
            "return_type": "float",
            "is_async": False,
            "calls": ["ValueError", "KeyError", "round"],
        },
        "query": "How do I convert currency amounts between EUR and USD with rounding?",
    },
    {
        "id": "fn_02_async_fetch_user",
        "name": "fetch_user_profile",
        "file_path": "auth/user_service.py",
        "source": (
            "async def fetch_user_profile(user_id: str, include_deleted: bool = False) -> Optional[dict]:\n"
            "    if not user_id:\n"
            "        raise ValueError('user_id must be provided')\n"
            "    record = await db.query(user_id)\n"
            "    if not record and not include_deleted:\n"
            "        return None\n"
            "    return {'id': user_id, 'active': not include_deleted}\n"
        ),
        "expected_ast": {
            "name": "fetch_user_profile",
            "parameters": [
                {"name": "user_id", "type": "str", "default": None, "kw_only": False},
                {"name": "include_deleted", "type": "bool", "default": "False", "kw_only": False},
            ],
            "return_type": "Optional[dict]",
            "is_async": True,
            "calls": ["ValueError", "query"],
        },
        "query": "What function asynchronously retrieves user profile data by ID?",
    },
    {
        "id": "fn_03_paginate_records",
        "name": "paginate_records",
        "file_path": "utils/pagination.py",
        "source": (
            "def paginate_records(items: list, page: int = 1, page_size: int = 20) -> tuple:\n"
            "    if page < 1:\n"
            "        raise ValueError('Page must be >= 1')\n"
            "    if page_size < 1 or page_size > 100:\n"
            "        raise ValueError('Page size must be between 1 and 100')\n"
            "    start_idx = (page - 1) * page_size\n"
            "    end_idx = start_idx + page_size\n"
            "    total_pages = (len(items) + page_size - 1) // page_size\n"
            "    return items[start_idx:end_idx], total_pages, len(items)\n"
        ),
        "expected_ast": {
            "name": "paginate_records",
            "parameters": [
                {"name": "items", "type": "list", "default": None, "kw_only": False},
                {"name": "page", "type": "int", "default": "1", "kw_only": False},
                {"name": "page_size", "type": "int", "default": "20", "kw_only": False},
            ],
            "return_type": "tuple",
            "is_async": False,
            "calls": ["ValueError", "len"],
        },
        "query": "How do I paginate a list of records with page size limits?",
    },
    {
        "id": "fn_04_sanitize_slug",
        "name": "generate_url_slug",
        "file_path": "utils/text.py",
        "source": (
            "def generate_url_slug(text: str, max_length: int = 80, separator: str = '-') -> str:\n"
            "    import re\n"
            "    cleaned = re.sub(r'[^a-zA-Z0-9\\s]', '', text).strip().lower()\n"
            "    slug = re.sub(r'\\s+', separator, cleaned)\n"
            "    return slug[:max_length].rstrip(separator)\n"
        ),
        "expected_ast": {
            "name": "generate_url_slug",
            "parameters": [
                {"name": "text", "type": "str", "default": None, "kw_only": False},
                {"name": "max_length", "type": "int", "default": "80", "kw_only": False},
                {"name": "separator", "type": "str", "default": "'-'", "kw_only": False},
            ],
            "return_type": "str",
            "is_async": False,
            "calls": ["sub", "strip", "lower", "rstrip"],
        },
        "query": "How is URL slug generation and sanitization handled?",
    },
    {
        "id": "fn_05_calculate_discount",
        "name": "apply_tier_discount",
        "file_path": "billing/pricing.py",
        "source": (
            "def apply_tier_discount(subtotal: float, tier: str, coupon_code: str = None) -> float:\n"
            "    if subtotal < 0:\n"
            "        raise ValueError('Subtotal cannot be negative')\n"
            "    discounts = {'standard': 0.0, 'gold': 0.10, 'platinum': 0.20}\n"
            "    rate = discounts.get(tier.lower(), 0.0)\n"
            "    discounted = subtotal * (1.0 - rate)\n"
            "    if coupon_code == 'SAVE5':\n"
            "        discounted = max(0.0, discounted - 5.0)\n"
            "    return round(discounted, 2)\n"
        ),
        "expected_ast": {
            "name": "apply_tier_discount",
            "parameters": [
                {"name": "subtotal", "type": "float", "default": None, "kw_only": False},
                {"name": "tier", "type": "str", "default": None, "kw_only": False},
                {"name": "coupon_code", "type": "str", "default": "None", "kw_only": False},
            ],
            "return_type": "float",
            "is_async": False,
            "calls": ["ValueError", "get", "lower", "max", "round"],
        },
        "query": "Where is customer tier discount pricing calculated?",
    },
    {
        "id": "fn_06_verify_jwt_token",
        "name": "verify_session_token",
        "file_path": "security/tokens.py",
        "source": (
            "def verify_session_token(token: str, secret_key: str, allowed_algorithms: list = None) -> dict:\n"
            "    if allowed_algorithms is None:\n"
            "        allowed_algorithms = ['HS256']\n"
            "    if not token:\n"
            "        raise PermissionError('Empty token provided')\n"
            "    import hmac\n"
            "    return {'valid': True, 'token': token}\n"
        ),
        "expected_ast": {
            "name": "verify_session_token",
            "parameters": [
                {"name": "token", "type": "str", "default": None, "kw_only": False},
                {"name": "secret_key", "type": "str", "default": None, "kw_only": False},
                {"name": "allowed_algorithms", "type": "list", "default": "None", "kw_only": False},
            ],
            "return_type": "dict",
            "is_async": False,
            "calls": ["PermissionError"],
        },
        "query": "How is token validation and algorithm verification executed?",
    },
    {
        "id": "fn_07_batch_vector_embed",
        "name": "embed_text_chunks",
        "file_path": "ai/embedding_engine.py",
        "source": (
            "def embed_text_chunks(texts: list, model_name: str = 'all-MiniLM-L6-v2', *, batch_size: int = 32) -> list:\n"
            "    if not texts:\n"
            "        return []\n"
            "    embeddings = [[0.1] * 384 for _ in texts]\n"
            "    return embeddings\n"
        ),
        "expected_ast": {
            "name": "embed_text_chunks",
            "parameters": [
                {"name": "texts", "type": "list", "default": None, "kw_only": False},
                {"name": "model_name", "type": "str", "default": "'all-MiniLM-L6-v2'", "kw_only": False},
                {"name": "batch_size", "type": "int", "default": "32", "kw_only": True},
            ],
            "return_type": "list",
            "is_async": False,
            "calls": [],
        },
        "query": "What function generates vector embeddings in batches for chunks?",
    },
    {
        "id": "fn_08_retry_request",
        "name": "execute_with_retry",
        "file_path": "network/retry.py",
        "source": (
            "async def execute_with_retry(task_callable, max_attempts: int = 3, backoff_base: float = 1.5) -> Any:\n"
            "    import asyncio\n"
            "    attempt = 0\n"
            "    while attempt < max_attempts:\n"
            "        try:\n"
            "            return await task_callable()\n"
            "        except Exception as exc:\n"
            "            attempt += 1\n"
            "            if attempt >= max_attempts:\n"
            "                raise RuntimeError(f'Exceeded {max_attempts} attempts: {exc}')\n"
            "            await asyncio.sleep(backoff_base ** attempt)\n"
        ),
        "expected_ast": {
            "name": "execute_with_retry",
            "parameters": [
                {"name": "task_callable", "type": None, "default": None, "kw_only": False},
                {"name": "max_attempts", "type": "int", "default": "3", "kw_only": False},
                {"name": "backoff_base", "type": "float", "default": "1.5", "kw_only": False},
            ],
            "return_type": "Any",
            "is_async": True,
            "calls": ["RuntimeError", "sleep"],
        },
        "query": "How is exponential backoff retry handled for asynchronous network tasks?",
    },
    {
        "id": "fn_09_mask_sensitive_headers",
        "name": "sanitize_http_headers",
        "file_path": "logging/sanitizer.py",
        "source": (
            "def sanitize_http_headers(headers: dict, redact_keys: tuple = ('authorization', 'cookie', 'x-api-key')) -> dict:\n"
            "    sanitized = {}\n"
            "    for k, v in headers.items():\n"
            "        if k.lower() in redact_keys:\n"
            "            sanitized[k] = '[REDACTED]'\n"
            "        else:\n"
            "            sanitized[k] = v\n"
            "    return sanitized\n"
        ),
        "expected_ast": {
            "name": "sanitize_http_headers",
            "parameters": [
                {"name": "headers", "type": "dict", "default": None, "kw_only": False},
                {"name": "redact_keys", "type": "tuple", "default": "('authorization', 'cookie', 'x-api-key')", "kw_only": False},
            ],
            "return_type": "dict",
            "is_async": False,
            "calls": ["items", "lower"],
        },
        "query": "How are sensitive HTTP headers like Authorization or Cookies redacted from logs?",
    },
    {
        "id": "fn_10_compute_levenshtein",
        "name": "compute_similarity_ratio",
        "file_path": "matching/diff.py",
        "source": (
            "def compute_similarity_ratio(seq_a: str, seq_b: str, case_sensitive: bool = True) -> float:\n"
            "    if not case_sensitive:\n"
            "        seq_a, seq_b = seq_a.lower(), seq_b.lower()\n"
            "    if seq_a == seq_b:\n"
            "        return 1.0\n"
            "    import difflib\n"
            "    matcher = difflib.SequenceMatcher(None, seq_a, seq_b)\n"
            "    return round(matcher.ratio(), 4)\n"
        ),
        "expected_ast": {
            "name": "compute_similarity_ratio",
            "parameters": [
                {"name": "seq_a", "type": "str", "default": None, "kw_only": False},
                {"name": "seq_b", "type": "str", "default": None, "kw_only": False},
                {"name": "case_sensitive", "type": "bool", "default": "True", "kw_only": False},
            ],
            "return_type": "float",
            "is_async": False,
            "calls": ["lower", "SequenceMatcher", "ratio", "round"],
        },
        "query": "Where is string sequence similarity ratio computed?",
    },
]

# Mutated functions for Staleness Benchmark
STALENESS_MUTATIONS = [
    {
        "id": "fn_01_currency_converter",
        "original_sig": "convert_currency(amount: float, from_curr: str, to_curr: str = 'USD', *, round_digits: int = 2) -> float",
        # Mutation: Added parameter 'fee_pct: float = 0.0'
        "mutated_source": (
            "def convert_currency(amount: float, from_curr: str, to_curr: str = 'USD', *, round_digits: int = 2, fee_pct: float = 0.0) -> float:\n"
            "    pass\n"
        ),
        "is_stale": True,
        "mutation_type": "PARAMETER_ADDED",
    },
    {
        "id": "fn_02_async_fetch_user",
        "original_sig": "fetch_user_profile(user_id: str, include_deleted: bool = False) -> Optional[dict]",
        # Mutation: user_id type changed from str to int
        "mutated_source": (
            "async def fetch_user_profile(user_id: int, include_deleted: bool = False) -> Optional[dict]:\n"
            "    pass\n"
        ),
        "is_stale": True,
        "mutation_type": "TYPE_CHANGED",
    },
    {
        "id": "fn_03_paginate_records",
        "original_sig": "paginate_records(items: list, page: int = 1, page_size: int = 20) -> tuple",
        # Mutation: page_size default changed from 20 to 50
        "mutated_source": (
            "def paginate_records(items: list, page: int = 1, page_size: int = 50) -> tuple:\n"
            "    pass\n"
        ),
        "is_stale": True,
        "mutation_type": "DEFAULT_CHANGED",
    },
    {
        "id": "fn_04_sanitize_slug",
        "original_sig": "generate_url_slug(text: str, max_length: int = 80, separator: str = '-') -> str",
        # Unmodified: Should NOT be flagged stale
        "mutated_source": (
            "def generate_url_slug(text: str, max_length: int = 80, separator: str = '-') -> str:\n"
            "    # internal body modification only, signature identical\n"
            "    pass\n"
        ),
        "is_stale": False,
        "mutation_type": "BODY_ONLY_UNCHANGED_SIGNATURE",
    },
    {
        "id": "fn_05_calculate_discount",
        "original_sig": "apply_tier_discount(subtotal: float, tier: str, coupon_code: str = None) -> float",
        # Unmodified: Signature unchanged
        "mutated_source": (
            "def apply_tier_discount(subtotal: float, tier: str, coupon_code: str = None) -> float:\n"
            "    pass\n"
        ),
        "is_stale": False,
        "mutation_type": "IDENTICAL",
    },
    {
        "id": "fn_06_verify_jwt_token",
        "original_sig": "verify_session_token(token: str, secret_key: str, allowed_algorithms: list = None) -> dict",
        # Mutation: Return type changed to bool
        "mutated_source": (
            "def verify_session_token(token: str, secret_key: str, allowed_algorithms: list = None) -> bool:\n"
            "    pass\n"
        ),
        "is_stale": True,
        "mutation_type": "RETURN_TYPE_CHANGED",
    },
]
