import os

from app.core.config import settings
from ats_ai.config import Settings as AtsSettings
from ats_ai.providers import BaseProvider, ClaudeProvider, ProviderError


class GeminiProvider(BaseProvider):
    name = "gemini"

    def __init__(
        self,
        ats_settings: AtsSettings,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise ProviderError("the 'google-genai' package is not installed") from exc

        key = (
            api_key
            or settings.gemini_api_key
            or os.environ.get("GEMINI_API_KEY", "")
        ).strip()
        if not key:
            raise ProviderError("GEMINI_API_KEY is not set")

        self._types = types
        self._client = genai.Client(api_key=key)
        self._settings = ats_settings
        self.model = (model or settings.gemini_model or "gemini-2.5-flash").strip()

    def complete(self, system: str, user: str) -> str:
        try:
            resp = self._client.models.generate_content(
                model=self.model,
                contents=user,
                config=self._types.GenerateContentConfig(
                    system_instruction=system,
                    temperature=self._settings.temperature,
                    max_output_tokens=self._settings.max_output_tokens,
                ),
            )
        except Exception as exc:
            raise ProviderError(f"Gemini {type(exc).__name__}") from exc

        text = getattr(resp, "text", None) or ""
        if not text.strip():
            raise ProviderError("empty response from Gemini")
        return text


def build_ats_provider(
    provider_name: str | None = None,
    model_name: str | None = None,
) -> tuple[BaseProvider, AtsSettings]:
    ats_settings = AtsSettings.from_env()
    chosen = (provider_name or settings.llm_provider or "claude").strip().lower()

    if chosen in ("claude", "anthropic"):
        api_key = settings.anthropic_api_key.strip() or None
        provider: BaseProvider = ClaudeProvider(ats_settings, api_key=api_key)
        if model_name and model_name.strip():
            provider.model = model_name.strip()
        return provider, ats_settings

    if chosen == "gemini":
        provider = GeminiProvider(ats_settings, model=model_name)
        return provider, ats_settings

    raise ProviderError(f"Unsupported LLM provider: {chosen!r}")