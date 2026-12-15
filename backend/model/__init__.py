"""M2 model layer: ModelProvider contract, DeepSeek httpx client and offline fakes."""

from backend.model.fake import (
    FakeModelProvider,
    ScriptedModelProvider,
    proposal_response,
    scripted_error_response,
    tool_call_response,
)
from backend.model.provider import (
    DEEPSEEK_MODEL_ID,
    ChatMessage,
    DeepSeekProvider,
    ModelErrorInfo,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
    ModelUsage,
    ToolSchema,
)

__all__ = [
    "DEEPSEEK_MODEL_ID",
    "ChatMessage",
    "DeepSeekProvider",
    "FakeModelProvider",
    "ModelErrorInfo",
    "ModelProvider",
    "ModelRequest",
    "ModelResponse",
    "ModelToolCall",
    "ModelUsage",
    "ScriptedModelProvider",
    "ToolSchema",
    "proposal_response",
    "scripted_error_response",
    "tool_call_response",
]
