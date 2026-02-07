"""LLM router -- unified interface via litellm with model-tier-aware routing.

Implements the paper's Table 9 finding: frontier models use file-native context,
open-source models use prompt-engineering style (full context in system prompt).
"""

from enum import Enum
from typing import Any


class ModelTier(str, Enum):
    FRONTIER = "frontier"
    FRONTIER_LAB = "frontier_lab"
    OPEN_SOURCE = "open_source"
    UNKNOWN = "unknown"


# Model name patterns to tier mapping
_TIER_PATTERNS: dict[ModelTier, list[str]] = {
    ModelTier.FRONTIER: [
        "claude-opus", "claude-4", "claude-sonnet-4",
        "gpt-5", "gpt-4o", "gpt-4-turbo",
        "gemini-2.5-pro", "gemini-pro",
    ],
    ModelTier.FRONTIER_LAB: [
        "claude-haiku", "claude-3.5-haiku", "claude-sonnet-3",
        "gpt-5-mini", "gpt-4o-mini", "gpt-4-mini",
        "gemini-2.5-flash", "gemini-flash",
    ],
    ModelTier.OPEN_SOURCE: [
        "deepseek", "kimi", "llama", "qwen", "mistral", "mixtral",
        "codellama", "phi", "yi", "internlm", "baichuan",
        "ollama", "local",
    ],
}


def detect_model_tier(model_name: str) -> ModelTier:
    """Detect model tier from model name for routing decisions."""
    name_lower = model_name.lower()
    for tier, patterns in _TIER_PATTERNS.items():
        for pattern in patterns:
            if pattern in name_lower:
                return tier
    return ModelTier.UNKNOWN


def should_use_file_native(model_name: str) -> bool:
    """Should this model use file-native (focused retrieval) or prompt-engineering style?

    Per the paper's findings (Table 9):
    - Frontier: file-native (+2.7% accuracy)
    - Frontier Lab: file-native (validate first)
    - Open Source: prompt engineering (-7.7% with file-native)
    """
    tier = detect_model_tier(model_name)
    return tier in (ModelTier.FRONTIER, ModelTier.FRONTIER_LAB, ModelTier.UNKNOWN)


async def call_llm(
    model: str,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.0,
    max_tokens: int = 2048,
    timeout: int = 60,
) -> dict[str, Any]:
    """Call an LLM via litellm. Returns {content, usage, model}.

    Uses litellm for unified API across all providers.
    """
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        import litellm  # Lazy import -- litellm is slow to load at module level
        response = await litellm.acompletion(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            api_key=api_key,
            timeout=timeout,
        )

        raw_content = response.choices[0].message.content
        # Normalize content across providers. Some providers return structured blocks.
        if isinstance(raw_content, str):
            content = raw_content
        elif isinstance(raw_content, list):
            parts: list[str] = []
            for item in raw_content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text", "")))
                else:
                    parts.append(str(item))
            content = "\n".join(p for p in parts if p).strip()
        elif raw_content is None:
            content = ""
        else:
            content = str(raw_content)
        usage = {}
        if response.usage:
            usage = {
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,
            }

        return {
            "content": content,
            "usage": usage,
            "model": response.model or model,
        }
    except Exception as e:
        from fileql.core.exceptions import LLMError
        raise LLMError(f"LLM call failed: {str(e)}")
