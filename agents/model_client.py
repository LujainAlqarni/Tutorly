"""Shared runtime provider selection. Credentials are read when building a client."""
import os

from .openrouter_client import OpenRouterClient


def build_model_client():
    """Prefer Gemini when its key is nonblank, otherwise use OpenRouter.

    Selection is configuration-based, never a retry on another provider. Missing
    credentials are checked at request time so saved data/status remain readable.
    """
    if (os.getenv('GEMINI_API_KEY') or '').strip():
        from .gemini_client import GeminiClient
        return GeminiClient()
    return OpenRouterClient()
