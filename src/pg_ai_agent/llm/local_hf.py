from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from pg_ai_agent.config import LLMConfig


@dataclass
class LocalHuggingFaceAdvisor:
    config: LLMConfig

    _PIPELINE_CACHE: ClassVar[dict[str, Any]] = {}

    def _load_pipeline(self):
        cached = self._PIPELINE_CACHE.get(self.config.model_id)
        if cached is not None:
            return cached

        from transformers import pipeline

        generator = pipeline(
            task="text-generation",
            model=self.config.model_id,
            device_map="auto",
        )
        self._PIPELINE_CACHE[self.config.model_id] = generator
        return generator

    def suggest(self, prompt: str) -> str:
        if not self.config.enabled:
            return "LLM disabled by configuration."

        try:
            generator = self._load_pipeline()
            out = generator(
                prompt,
                max_new_tokens=self.config.max_new_tokens,
                temperature=self.config.temperature,
                do_sample=True,
                return_full_text=False,
            )
            return out[0].get("generated_text", "")
        except Exception as exc:  # pragma: no cover - runtime/model dependent
            return f"Local LLM unavailable: {exc}"
