from pydantic import BaseModel


class ToolParameter(BaseModel):
    """OpenAI-compatible tool parameter schema."""
    type: str = "object"
    properties: dict = {}
    required: list[str] = []


class ToolDefinition(BaseModel):
    """OpenAI-compatible tool definition."""
    name: str
    description: str
    parameters: ToolParameter


class ToolCall(BaseModel):
    """A tool call from the assistant."""
    id: str
    name: str
    arguments: dict
    thought_signature: str | None = None  # Gemini 2.5+ thought signature (base64)


class Message(BaseModel):
    """
    OpenAI-compatible message format.
    - role: "user" | "assistant" | "tool"
    - content: text content (None when assistant does tool_calls)
    - tool_calls: list of ToolCall (only for assistant role)
    - tool_call_id: corresponding function_call id (only for tool role)
    - name: tool name (only for tool role)
    """
    role: str
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    name: str | None = None


class ChatRequest(BaseModel):
    """Request body for POST /chat."""
    messages: list[Message]
    tools: list[ToolDefinition] = []
    model: str = "gemini-2.0-flash"


class FunctionCallResponse(BaseModel):
    """Response when LLM decides to call a tool."""
    type: str = "function_call"
    id: str
    name: str
    arguments: dict
    text: str | None = None  # LLM 附帶的文字說明
    thought_signature: str | None = None  # Gemini 2.5+ thought signature (base64)


class TextResponse(BaseModel):
    """Response when LLM returns text."""
    type: str = "text"
    content: str


class ChatResponse(BaseModel):
    """Unified chat response."""
    response: FunctionCallResponse | TextResponse
