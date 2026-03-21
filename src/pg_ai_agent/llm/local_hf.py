from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from pg_ai_agent.config import LLMConfig


@dataclass
class LocalHuggingFaceAdvisor:
    config: LLMConfig

    _PIPELINE_CACHE: ClassVar[dict[str, Any]] = {}

    def _cache_key(self) -> str:
        adapter = (self.config.adapter_path or "").strip()
        return f"{self.config.model_id}::adapter={adapter}"

    def _load_pipeline(self):
        cache_key = self._cache_key()
        cached = self._PIPELINE_CACHE.get(cache_key)
        if cached is not None:
            return cached

        adapter_path = (self.config.adapter_path or "").strip()
        if adapter_path:
            from peft import PeftModel
            from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline

            tokenizer = AutoTokenizer.from_pretrained(self.config.model_id, use_fast=True, local_files_only=True)
            if tokenizer.pad_token is None:
                tokenizer.pad_token = tokenizer.eos_token

            base_model = AutoModelForCausalLM.from_pretrained(self.config.model_id, local_files_only=True)
            model = PeftModel.from_pretrained(base_model, adapter_path)
            generator = pipeline(
                task="text-generation",
                model=model,
                tokenizer=tokenizer,
                device_map="auto",
            )
        else:
            from transformers import pipeline

            generator = pipeline(
                task="text-generation",
                model=self.config.model_id,
                device_map="auto",
                local_files_only=True,
            )

        self._PIPELINE_CACHE[cache_key] = generator
        return generator

    def suggest(self, prompt: str) -> str:
        if not self.config.enabled:
            return "LLM disabled by configuration."

        try:
            generator = self._load_pipeline()
            do_sample = self.config.temperature > 0
            gen_kwargs = {
                "max_new_tokens": self.config.max_new_tokens,
                "return_full_text": False,
                "do_sample": do_sample,
            }
            if do_sample:
                gen_kwargs["temperature"] = self.config.temperature

            out = generator(prompt, **gen_kwargs)
            return out[0].get("generated_text", "")
        except Exception as exc:  # pragma: no cover - runtime/model dependent
            return f"Local LLM unavailable: {exc}"
