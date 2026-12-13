"""Centralized Google Gemini client with fallback, retries, and usage tracking."""

import os, time, json, hashlib
from config import (
    GEMINI_API_KEY, GEMINI_MODEL, GEMINI_TIMEOUT_SECONDS, GEMINI_MAX_RETRIES,
    GEMINI_BUDGET_USD, DEFAULT_MODEL_CANDIDATES,
    GEMINI_INPUT_PRICE_PER_1M, GEMINI_OUTPUT_PRICE_PER_1M,
)

try:
    from google import genai
    from google.genai import types
    SDK_AVAILABLE = True
except Exception:
    SDK_AVAILABLE = False


class TokenTracker:
    def __init__(self):
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.errors = 0
        self.model_used = None

    def record(self, in_tok, out_tok):
        self.calls += 1
        self.input_tokens += in_tok or 0
        self.output_tokens += out_tok or 0

    def to_dict(self):
        total = self.input_tokens + self.output_tokens
        cost = (self.input_tokens / 1e6) * GEMINI_INPUT_PRICE_PER_1M + (self.output_tokens / 1e6) * GEMINI_OUTPUT_PRICE_PER_1M
        return {
            "model": self.model_used,
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": total,
            "estimated_cost_usd": round(cost, 6),
        }


tracker = TokenTracker()


class GeminiClient:
    def __init__(self):
        self.enabled = bool(GEMINI_API_KEY) and SDK_AVAILABLE
        self.client = None
        self.model = None
        self._cache = {}
        if self.enabled:
            try:
                self.client = genai.Client(api_key=GEMINI_API_KEY)
                self._select_model()
            except Exception as e:
                self.enabled = False
                self._error = str(e)

    def _select_model(self):
        if GEMINI_MODEL:
            self.model = GEMINI_MODEL
            tracker.model_used = self.model
            return
        # verify a supported model with a tiny request
        for cand in DEFAULT_MODEL_CANDIDATES:
            try:
                resp = self.client.models.generate_content(model=cand, contents="ping")
                if resp is not None:
                    self.model = cand
                    tracker.model_used = cand
                    # record usage if available
                    self._record_usage(resp)
                    return
            except Exception:
                continue
        # fallback to first candidate without verification
        self.model = DEFAULT_MODEL_CANDIDATES[0]
        tracker.model_used = self.model

    def _record_usage(self, resp):
        try:
            um = getattr(resp, "usage_metadata", None)
            if um is not None:
                tracker.record(getattr(um, "prompt_token_count", 0), getattr(um, "candidates_token_count", 0))
        except Exception:
            pass

    def _cache_key(self, prompt, media_hash=None):
        h = hashlib.sha256((prompt or "").encode()).hexdigest()
        if media_hash:
            h += ":" + media_hash
        return h

    def generate_json(self, prompt, media=None, media_hash=None, fallback=None):
        """Return (obj, used_gemini_bool). Falls back to fallback on failure."""
        if not self.enabled:
            return fallback, False
        key = self._cache_key(prompt, media_hash)
        if key in self._cache:
            return self._cache[key], True
        # simple budget guard
        try:
            cur_cost = (tracker.input_tokens / 1e6) * GEMINI_INPUT_PRICE_PER_1M + (tracker.output_tokens / 1e6) * GEMINI_OUTPUT_PRICE_PER_1M
            if cur_cost >= GEMINI_BUDGET_USD:
                return fallback, False
        except Exception:
            pass

        last_err = None
        for attempt in range(GEMINI_MAX_RETRIES):
            try:
                contents = prompt
                if media:
                    # media is a list of (mime, bytes) or file paths; pass as parts
                    parts = [prompt]
                    for m in media:
                        parts.append(m)
                    contents = parts
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config={"response_mime_type": "application/json"} if "json" in prompt.lower() else None,
                )
                self._record_usage(resp)
                text = getattr(resp, "text", None)
                if not text:
                    raise ValueError("empty response")
                obj = json.loads(text)
                self._cache[key] = obj
                return obj, True
            except Exception as e:
                last_err = e
                time.sleep(2 ** attempt)
        tracker.errors += 1
        return fallback, False

    def verify_connectivity(self):
        if not self.enabled:
            return False, "Gemini disabled (no API key or SDK)."
        try:
            resp = self.client.models.generate_content(model=self.model, contents="Reply with the JSON {\"ok\": true}")
            self._record_usage(resp)
            return True, "ok"
        except Exception as e:
            return False, str(e)


client = GeminiClient()
