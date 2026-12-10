"""Reference integration components; not a release-readiness claim."""

from .web_chat_adapter import (
    AdapterError,
    Capability,
    CapabilityError,
    ShapeError,
    TransportError,
    WebChatMemoryAdapter,
)

__all__ = [
    "AdapterError",
    "Capability",
    "CapabilityError",
    "ShapeError",
    "TransportError",
    "WebChatMemoryAdapter",
]
