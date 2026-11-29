"""
LLM Client Service — Configurable provider abstraction for Claude / GPT-4 / Gemini class LLMs.
Handles API timeouts, rate limits with exponential backoff, and token cost tracking.
"""
from __future__ import annotations

import abc
import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class LLMError(Exception):
    """Base exception for LLM operations."""
    pass


class LLMTimeoutError(LLMError):
    """Raised when an LLM API call times out."""
    pass


class LLMRateLimitError(LLMError):
    """Raised when rate limits are exceeded."""
    pass


class LLMAuthError(LLMError):
    """Raised when authentication fails with LLM provider."""
    pass


class LLMConnectionError(LLMError):
    """Raised on connection issues with LLM provider."""
    pass


class LLMInvalidResponseError(LLMError):
    """Raised when response is unparseable or fails validation."""
    pass


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class LLMResponse:
    """Structured response from LLM generation."""
    content: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_seconds: float = 0.0
    raw_response: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "latency_seconds": round(self.latency_seconds, 4),
        }


# ---------------------------------------------------------------------------
# Pricing Estimates (USD per 1M tokens)
# ---------------------------------------------------------------------------

PRICING_TABLE = {
    # Anthropic models
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-3-haiku": (0.25, 1.25),
    "claude-3-opus": (15.00, 75.00),
    # OpenAI models
    "gpt-4o": (5.00, 15.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-4": (30.00, 60.00),
    # Google Gemini models (USD per 1M tokens, approximate)
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (3.50, 10.50),
    "gemini-2.0-flash": (0.075, 0.30),
    "gemini-pro": (0.50, 1.50),
}


def calculate_cost(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Calculates approximate USD cost based on token counts."""
    matched_pricing = None
    model_lower = model_name.lower()
    for key, (in_price, out_price) in PRICING_TABLE.items():
        if key in model_lower:
            matched_pricing = (in_price, out_price)
            break

    if not matched_pricing:
        # Default fallback to Claude 3.5 Sonnet / GPT-4o tier
        matched_pricing = (3.00, 15.00)

    in_cost = (prompt_tokens / 1_000_000.0) * matched_pricing[0]
    out_cost = (completion_tokens / 1_000_000.0) * matched_pricing[1]
    return round(in_cost + out_cost, 6)


# ---------------------------------------------------------------------------
# Base Provider Interface
# ---------------------------------------------------------------------------

class BaseLLMProvider(abc.ABC):
    """Abstract base class for LLM API providers."""

    @abc.abstractmethod
    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout: Optional[float] = None,
    ) -> LLMResponse:
        """Executes generation against provider API."""
        pass


# ---------------------------------------------------------------------------
# Anthropic Provider (Claude 3.5 Sonnet / Opus / Haiku)
# ---------------------------------------------------------------------------

class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude API provider."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.ANTHROPIC_API_KEY
        self.model = model or settings.LLM_MODEL or "claude-3-5-sonnet-20241022"
        self._client: Optional[Any] = None

    def _get_client(self):
        if self._client is None:
            if not self.api_key:
                raise LLMAuthError("Anthropic API key is not configured.")
            from anthropic import AsyncAnthropic
            self._client = AsyncAnthropic(api_key=self.api_key)
        return self._client

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout: Optional[float] = None,
    ) -> LLMResponse:
        import anthropic
        client = self._get_client()
        call_timeout = timeout or settings.LLM_TIMEOUT_SECONDS

        start_time = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_prompt}],
                ),
                timeout=call_timeout,
            )
            latency = time.perf_counter() - start_time

            content = ""
            if response.content:
                text_parts = [block.text for block in response.content if hasattr(block, "text")]
                content = "".join(text_parts)

            prompt_tokens = response.usage.input_tokens if hasattr(response, "usage") else 0
            completion_tokens = response.usage.output_tokens if hasattr(response, "usage") else 0
            total_tokens = prompt_tokens + completion_tokens
            cost = calculate_cost(self.model, prompt_tokens, completion_tokens)

            return LLMResponse(
                content=content,
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost,
                latency_seconds=latency,
                raw_response=response,
            )

        except asyncio.TimeoutError as e:
            raise LLMTimeoutError(f"Anthropic API call timed out after {call_timeout}s") from e
        except anthropic.APITimeoutError as e:
            raise LLMTimeoutError(f"Anthropic API timeout: {e}") from e
        except anthropic.RateLimitError as e:
            raise LLMRateLimitError(f"Anthropic rate limit exceeded: {e}") from e
        except anthropic.AuthenticationError as e:
            raise LLMAuthError(f"Anthropic authentication failed: {e}") from e
        except anthropic.APIConnectionError as e:
            raise LLMConnectionError(f"Anthropic connection error: {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code == 429:
                raise LLMRateLimitError(f"Anthropic rate limit HTTP 429: {e}") from e
            raise LLMError(f"Anthropic API error ({e.status_code}): {e}") from e
        except Exception as e:
            if isinstance(e, LLMError):
                raise
            raise LLMError(f"Unexpected error calling Anthropic API: {e}") from e


# ---------------------------------------------------------------------------
# OpenAI Provider (GPT-4o / GPT-4-turbo)
# ---------------------------------------------------------------------------

class OpenAIProvider(BaseLLMProvider):
    """OpenAI GPT-4 API provider."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model = model or settings.LLM_MODEL or "gpt-4o"
        self._client: Optional[Any] = None

    def _get_client(self):
        if self._client is None:
            if not self.api_key:
                raise LLMAuthError("OpenAI API key is not configured.")
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(api_key=self.api_key)
        return self._client

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout: Optional[float] = None,
    ) -> LLMResponse:
        import openai
        client = self._get_client()
        call_timeout = timeout or settings.LLM_TIMEOUT_SECONDS

        start_time = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                ),
                timeout=call_timeout,
            )
            latency = time.perf_counter() - start_time

            choice = response.choices[0] if response.choices else None
            content = choice.message.content if choice and choice.message else ""

            prompt_tokens = response.usage.prompt_tokens if hasattr(response, "usage") else 0
            completion_tokens = response.usage.completion_tokens if hasattr(response, "usage") else 0
            total_tokens = response.usage.total_tokens if hasattr(response, "usage") else 0
            cost = calculate_cost(self.model, prompt_tokens, completion_tokens)

            return LLMResponse(
                content=content,
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost,
                latency_seconds=latency,
                raw_response=response,
            )

        except asyncio.TimeoutError as e:
            raise LLMTimeoutError(f"OpenAI API call timed out after {call_timeout}s") from e
        except openai.APITimeoutError as e:
            raise LLMTimeoutError(f"OpenAI API timeout: {e}") from e
        except openai.RateLimitError as e:
            raise LLMRateLimitError(f"OpenAI rate limit exceeded: {e}") from e
        except openai.AuthenticationError as e:
            raise LLMAuthError(f"OpenAI authentication failed: {e}") from e
        except openai.APIConnectionError as e:
            raise LLMConnectionError(f"OpenAI connection error: {e}") from e
        except openai.APIStatusError as e:
            if e.status_code == 429:
                raise LLMRateLimitError(f"OpenAI rate limit HTTP 429: {e}") from e
            raise LLMError(f"OpenAI API error ({e.status_code}): {e}") from e
        except Exception as e:
            if isinstance(e, LLMError):
                raise
            raise LLMError(f"Unexpected error calling OpenAI API: {e}") from e


# ---------------------------------------------------------------------------
# Google Gemini Provider (gemini-1.5-flash / gemini-1.5-pro / gemini-2.0-flash)
# ---------------------------------------------------------------------------

class GeminiProvider(BaseLLMProvider):
    """Google Gemini API provider via google-generativeai SDK."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.GEMINI_API_KEY
        raw_model = model or settings.LLM_MODEL or "gemini-2.5-flash"
        # Strip 'models/' prefix if present — SDK accepts bare name
        self.model = raw_model.removeprefix("models/")
        self._client: Optional[Any] = None

    def _get_client(self):
        if self._client is None:
            if not self.api_key:
                raise LLMAuthError("Gemini API key is not configured.")
            import google.generativeai as genai
            genai.configure(api_key=self.api_key)
            self._client = genai.GenerativeModel(
                model_name=self.model,
                generation_config={
                    "temperature": 0.0,
                    "max_output_tokens": 2048,
                    "response_mime_type": "application/json",
                },
            )
        return self._client

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout: Optional[float] = None,
    ) -> LLMResponse:
        import google.generativeai as genai
        import google.api_core.exceptions as gexc

        call_timeout = timeout or settings.LLM_TIMEOUT_SECONDS
        # Rebuild client with the right temperature/max_tokens for this call
        if not self.api_key:
            raise LLMAuthError("Gemini API key is not configured.")
        genai.configure(api_key=self.api_key)
        client = genai.GenerativeModel(
            model_name=self.model,
            generation_config={
                "temperature": temperature,
                "max_output_tokens": max_tokens,
                "response_mime_type": "application/json",
            },
            system_instruction=system_prompt,
        )

        start_time = time.perf_counter()
        try:
            # google-generativeai uses sync generate_content; run in executor to avoid blocking
            loop = asyncio.get_event_loop()
            response = await asyncio.wait_for(
                loop.run_in_executor(None, lambda: client.generate_content(user_prompt)),
                timeout=call_timeout,
            )
            latency = time.perf_counter() - start_time

            content = response.text if hasattr(response, "text") else ""

            # Token counts from usage_metadata
            usage = getattr(response, "usage_metadata", None)
            prompt_tokens = getattr(usage, "prompt_token_count", 0) or 0
            completion_tokens = getattr(usage, "candidates_token_count", 0) or 0
            total_tokens = prompt_tokens + completion_tokens
            cost = calculate_cost(self.model, prompt_tokens, completion_tokens)

            return LLMResponse(
                content=content,
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost,
                latency_seconds=latency,
                raw_response=response,
            )

        except asyncio.TimeoutError as e:
            raise LLMTimeoutError(f"Gemini API call timed out after {call_timeout}s") from e
        except gexc.ResourceExhausted as e:
            raise LLMRateLimitError(f"Gemini rate limit exceeded: {e}") from e
        except gexc.Unauthenticated as e:
            raise LLMAuthError(f"Gemini authentication failed: {e}") from e
        except gexc.ServiceUnavailable as e:
            raise LLMConnectionError(f"Gemini service unavailable: {e}") from e
        except gexc.GoogleAPIError as e:
            raise LLMError(f"Gemini API error: {e}") from e
        except Exception as e:
            if isinstance(e, LLMError):
                raise
            raise LLMError(f"Unexpected error calling Gemini API: {e}") from e


# ---------------------------------------------------------------------------
# Mock Provider (For Tests and Offline Operation)
# ---------------------------------------------------------------------------

class MockLLMProvider(BaseLLMProvider):
    """Deterministic mock provider for unit tests and local runs without API keys."""

    def __init__(
        self,
        custom_responder: Optional[Callable[[str, str], str]] = None,
        model: str = "mock-claude-3-5",
    ):
        self.custom_responder = custom_responder
        self.model = model

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout: Optional[float] = None,
    ) -> LLMResponse:
        start_time = time.perf_counter()

        if self.custom_responder:
            content = self.custom_responder(system_prompt, user_prompt)
        else:
            content = '{"function_name": "mock", "description": "Mock doc", "parameters": [], "return_type": "Unknown"}'

        latency = time.perf_counter() - start_time
        prompt_tokens = len(user_prompt.split())
        completion_tokens = len(content.split())
        total_tokens = prompt_tokens + completion_tokens

        return LLMResponse(
            content=content,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=0.0,
            latency_seconds=latency,
        )


# ---------------------------------------------------------------------------
# High-Level Configurable LLM Client with Retry and Timeout
# ---------------------------------------------------------------------------

class LLMClient:
    """
    Unified LLM Client providing provider abstraction, configurable retries,
    exponential backoff for rate limits, and timeout management.
    """

    def __init__(
        self,
        provider: Optional[BaseLLMProvider] = None,
        provider_name: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        initial_backoff: float = 1.0,
    ):
        self.provider_name = (provider_name or settings.LLM_PROVIDER or "anthropic").lower()
        self.model = model or settings.LLM_MODEL
        self.timeout = timeout if timeout is not None else settings.LLM_TIMEOUT_SECONDS
        self.max_retries = max_retries if max_retries is not None else settings.LLM_MAX_RETRIES
        self.initial_backoff = initial_backoff
        self.max_concurrency = getattr(settings, "LLM_MAX_CONCURRENCY", 5)
        self._semaphore: Optional[asyncio.Semaphore] = None

        if provider is not None:
            self.provider = provider
        else:
            self.provider = self._create_provider(self.provider_name, self.model)

    def _get_semaphore(self) -> asyncio.Semaphore:
        """Lazily creates semaphore attached to current event loop."""
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.max_concurrency)
        return self._semaphore

    def _create_provider(self, name: str, model: Optional[str]) -> BaseLLMProvider:
        if name in ("anthropic", "claude"):
            return AnthropicProvider(model=model)
        elif name in ("openai", "gpt"):
            return OpenAIProvider(model=model)
        elif name in ("gemini", "google", "google-gemini"):
            return GeminiProvider(model=model)
        elif name in ("mock", "test"):
            return MockLLMProvider(model=model or "mock-model")
        else:
            logger.warning(f"Unknown LLM provider '{name}'. Falling back to Gemini.")
            return GeminiProvider(model=model)

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> LLMResponse:
        """
        Executes generation with automatic retry for rate limits and transient connection issues.
        Enforces timeout per attempt and backoff delay.
        """
        temp = temperature if temperature is not None else settings.LLM_TEMPERATURE
        tokens = max_tokens if max_tokens is not None else settings.LLM_MAX_TOKENS
        call_timeout = timeout if timeout is not None else self.timeout

        retries = 0
        backoff_delay = self.initial_backoff

        async with self._get_semaphore():
            start_t = time.perf_counter()
            while True:
                try:
                    response = await self.provider.generate(
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        temperature=temp,
                        max_tokens=tokens,
                        timeout=call_timeout,
                    )
                    try:
                        from app.core.observability import metrics_tracker
                        metrics_tracker.record_llm_call(
                            duration_seconds=time.perf_counter() - start_t,
                            prompt_tokens=response.prompt_tokens,
                            completion_tokens=response.completion_tokens,
                            cost_usd=response.cost_usd,
                            success=True,
                        )
                    except Exception:
                        pass
                    return response

                except LLMRateLimitError as exc:
                    retries += 1
                    if retries > self.max_retries:
                        logger.error(f"Rate limit retries ({self.max_retries}) exhausted: {exc}")
                        try:
                            from app.core.observability import metrics_tracker
                            metrics_tracker.record_llm_call(time.perf_counter() - start_t, success=False)
                        except Exception:
                            pass
                        raise
                    logger.warning(
                        f"Rate limit encountered. Retrying in {backoff_delay:.1f}s (attempt {retries}/{self.max_retries})..."
                    )
                    await asyncio.sleep(backoff_delay)
                    backoff_delay *= 2.0

                except LLMConnectionError as exc:
                    retries += 1
                    if retries > self.max_retries:
                        logger.error(f"Connection error retries ({self.max_retries}) exhausted: {exc}")
                        try:
                            from app.core.observability import metrics_tracker
                            metrics_tracker.record_llm_call(time.perf_counter() - start_t, success=False)
                        except Exception:
                            pass
                        raise
                    logger.warning(
                        f"Connection issue encountered ({exc}). Retrying in {backoff_delay:.1f}s (attempt {retries}/{self.max_retries})..."
                    )
                    await asyncio.sleep(backoff_delay)
                    backoff_delay *= 2.0


                except LLMTimeoutError:
                    # Timeouts are not indefinitely retried unless retries remaining
                    retries += 1
                    if retries > self.max_retries:
                        logger.error(
                            f"LLM request timed out after {call_timeout}s across {retries} attempts."
                        )
                        raise

                    logger.warning(
                        f"LLM request timed out. Retrying attempt {retries}/{self.max_retries}..."
                    )
                    await asyncio.sleep(min(0.5, self.initial_backoff))

                except Exception:
                    raise

