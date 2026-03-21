from pg_ai_agent.config import LLMConfig
from pg_ai_agent.llm.local_hf import LocalHuggingFaceAdvisor


def test_cache_key_changes_with_adapter_path():
    cfg_base = LLMConfig(model_id="m1", adapter_path="")
    cfg_lora = LLMConfig(model_id="m1", adapter_path="output/lora")

    a1 = LocalHuggingFaceAdvisor(cfg_base)
    a2 = LocalHuggingFaceAdvisor(cfg_lora)

    assert a1._cache_key() != a2._cache_key()
