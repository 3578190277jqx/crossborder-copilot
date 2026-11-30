"""Deterministic token pricing lookup table (USD per 1M tokens)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    input_per_1m: float
    output_per_1m: float


# Public reference rates; Ollama local models have $0 API billing cost.
MODEL_PRICING: dict[str, ModelPrice] = {
    # Local Ollama
    "qwen2.5:7b": ModelPrice(0.0, 0.0),
    "qwen3.5:9b": ModelPrice(0.0, 0.0),
    "deepseek-r1:8b": ModelPrice(0.0, 0.0),
    "bge-m3:latest": ModelPrice(0.0, 0.0),
    # DeepSeek
    "deepseek-chat": ModelPrice(0.27, 1.10),
    "deepseek-reasoner": ModelPrice(0.55, 2.19),
    # OpenAI
    "gpt-4o-mini": ModelPrice(0.15, 0.60),
    "gpt-4o": ModelPrice(2.50, 10.00),
    "gpt-4.1-mini": ModelPrice(0.40, 1.60),
    "text-embedding-3-small": ModelPrice(0.02, 0.0),
    "text-embedding-3-large": ModelPrice(0.13, 0.0),
    # Gemini
    "gemini-2.5-flash": ModelPrice(0.15, 0.60),
    "gemini-2.5-pro": ModelPrice(1.25, 10.00),
    "text-embedding-004": ModelPrice(0.0, 0.0),
}


def calculate_llm_cost_usd(
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    if provider in ("ollama", "local_ngram", "deterministic_test"):
        return 0.0
    normalized = model.strip().lower()
    price = MODEL_PRICING.get(normalized)
    if price is None:
        # Prefix match fallback
        for key, val in MODEL_PRICING.items():
            if normalized.startswith(key):
                price = val
                break
    if price is None:
        price = ModelPrice(0.50, 1.50)
    cost = (prompt_tokens / 1_000_000.0) * price.input_per_1m + (
        completion_tokens / 1_000_000.0
    ) * price.output_per_1m
    return round(cost, 8)
