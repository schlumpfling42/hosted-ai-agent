from ..config import ModelConfig
from .base import Provider


def create_provider(config: ModelConfig) -> Provider:
    if config.provider == "anthropic":
        from .anthropic import AnthropicProvider

        return AnthropicProvider(config)
    from .openai import OpenAIProvider

    return OpenAIProvider(config)
