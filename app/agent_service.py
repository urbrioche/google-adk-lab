"""
ADK Agent Service — 動態建立 Agent，攔截 function_call events。

核心邏輯：
1. 將前端 OpenAI 格式的 tool 定義轉為 ADK FunctionTool（placeholder stub）
2. 將前端 message history 轉為 ADK Content 格式
3. 執行 runner.run_async()，遍歷 events 攔截 function_call
"""

import base64
import uuid

from google.adk.agents import Agent
from google.adk.runners import InMemoryRunner
from google.genai import types

from app.models import (
    ChatRequest,
    ChatResponse,
    FunctionCallResponse,
    Message,
    TextResponse,
    ToolDefinition,
)


def _build_placeholder_func(tool_def: ToolDefinition):
    """
    為每個前端 tool 定義建立一個 placeholder Python 函數。

    ADK 自動從函數的 name、docstring、signature 產生 schema 給 LLM。
    我們動態建立有正確 type annotation 的函數，讓 ADK 能正確生成 declaration。
    """
    import inspect

    # Map OpenAI types to Python types
    type_map = {
        "string": str,
        "number": float,
        "integer": int,
        "boolean": bool,
        "array": list,
        "object": dict,
    }

    # Build parameters for the function signature
    params = []
    for prop_name, prop_info in tool_def.parameters.properties.items():
        prop_type = prop_info.get("type", "string")
        python_type = type_map.get(prop_type, str)

        if prop_name in tool_def.parameters.required:
            param = inspect.Parameter(
                name=prop_name,
                kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=python_type,
            )
        else:
            param = inspect.Parameter(
                name=prop_name,
                kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=python_type,
                default=None,
            )
        params.append(param)

    # Build docstring from tool description + parameter descriptions
    docstring_lines = [tool_def.description, "", "Args:"]
    for prop_name, prop_info in tool_def.parameters.properties.items():
        prop_type = prop_info.get("type", "string")
        prop_desc = prop_info.get("description", "")
        docstring_lines.append(f"    {prop_name} ({prop_type}): {prop_desc}")
    docstring = "\n".join(docstring_lines)

    # Create the function dynamically
    def placeholder(**kwargs) -> dict:
        return {"status": "pending", "message": "Delegated to frontend"}

    # Set proper function metadata for ADK introspection
    placeholder.__name__ = tool_def.name
    placeholder.__qualname__ = tool_def.name
    placeholder.__doc__ = docstring
    placeholder.__signature__ = inspect.Signature(
        parameters=params,
        return_annotation=dict,
    )

    return placeholder



def _convert_messages_to_contents(
    messages: list[Message],
) -> tuple[list[types.Content], types.Content | None]:
    """
    將 OpenAI 格式的 messages 轉為 ADK Content 格式。

    Returns:
        (history, new_message):
            history: 歷史訊息列表（不含最後一條 user 訊息）
            new_message: 最後一條要處理的訊息
    """
    contents: list[types.Content] = []

    for msg in messages:
        if msg.role == "user":
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part(text=msg.content or "")],
                )
            )
        elif msg.role == "assistant":
            if msg.tool_calls:
                # Assistant 決定呼叫 tool — 轉為 function_call parts
                parts = []
                for tc in msg.tool_calls:
                    part_kwargs = {
                        "function_call": types.FunctionCall(
                            id=tc.id,
                            name=tc.name,
                            args=tc.arguments,
                        )
                    }
                    # Gemini 2.5+ thought_signature round-trip
                    if tc.thought_signature:
                        part_kwargs["thought_signature"] = base64.b64decode(tc.thought_signature)
                    parts.append(types.Part(**part_kwargs))
                contents.append(types.Content(role="model", parts=parts))
            elif msg.content:
                contents.append(
                    types.Content(
                        role="model",
                        parts=[types.Part(text=msg.content)],
                    )
                )
        elif msg.role == "tool":
            # Tool result — 轉為 function_response
            import json

            try:
                response_data = json.loads(msg.content) if msg.content else {}
            except json.JSONDecodeError:
                response_data = {"result": msg.content}

            contents.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            function_response=types.FunctionResponse(
                                id=msg.tool_call_id or "",
                                name=msg.name or "",
                                response=response_data,
                            )
                        )
                    ],
                )
            )

    # 分離： history = 除了最後一條之外, new_message = 最後一條
    if not contents:
        return [], None

    return contents[:-1], contents[-1]


async def run_agent_with_tools(request: ChatRequest) -> ChatResponse:
    """
    建立 ADK Agent，送入訊息，攔截 function_call 或取得文字回覆。

    流程：
    1. 將 tools 定義轉為 ADK FunctionTool
    2. 建立 Agent + InMemoryRunner
    3. runner.run_async() 執行 agent
    4. 遍歷 events：
       - 含 function_call → 回傳 FunctionCallResponse
       - 含 text → 回傳 TextResponse
    """
    from google.adk.events import Event

    # 1. Build tools
    adk_tools = [_build_placeholder_func(t) for t in request.tools]

    # 2. Build agent
    agent = Agent(
        name="proxy_agent",
        model=request.model,
        instruction=(
            "You are a helpful assistant. Use the available tools when appropriate to answer the user's questions. "
            "Always respond in the same language the user uses.\n\n"
            "IMPORTANT: When you decide to call a tool, you MUST also include a brief text message explaining "
            "what you are about to do. For example, say something like '讓我幫你查詢台北的天氣' before calling the tool. "
            "Never call a tool without providing an accompanying text explanation to the user."
        ),
        description="A proxy agent that delegates tool execution to the frontend.",
        tools=adk_tools,
    )

    # 3. Convert messages
    history, new_message = _convert_messages_to_contents(request.messages)

    if new_message is None:
        return ChatResponse(
            response=TextResponse(content="No messages provided.")
        )

    # 4. Create runner and session
    app_name = "adk_proxy"
    user_id = "frontend_user"
    session_id = str(uuid.uuid4())

    runner = InMemoryRunner(agent=agent, app_name=app_name)
    session = await runner.session_service.create_session(
        app_name=app_name,
        user_id=user_id,
        session_id=session_id,
    )

    # Inject history into session as events
    # 注意：InMemorySessionService.create_session() 回傳的是 deepcopy，
    # 直接修改不會影響內部儲存。必須直接操作 service 內部的 sessions dict。
    if history:
        internal_session = runner.session_service.sessions[app_name][user_id][session.id]
        invocation_id = str(uuid.uuid4())
        for content in history:
            event = Event(
                invocation_id=invocation_id,
                author="user" if content.role == "user" else "proxy_agent",
                content=content,
            )
            internal_session.events.append(event)

    # 5. Run agent and intercept events
    collected_text = []
    function_call_response = None

    async for event in runner.run_async(
        session_id=session.id,
        user_id=user_id,
        new_message=new_message,
    ):
        # Check for function_call in event
        if event.content and event.content.parts:
            for part in event.content.parts:
                # Intercept function_call
                if part.function_call:
                    fc = part.function_call
                    sig = None
                    if part.thought_signature:
                        sig = base64.b64encode(part.thought_signature).decode("ascii")
                    function_call_response = FunctionCallResponse(
                        id=fc.id or str(uuid.uuid4()),
                        name=fc.name,
                        arguments=dict(fc.args) if fc.args else {},
                        thought_signature=sig,
                    )
                # Collect text (only from model, skip user echo)
                elif part.text and event.author != "user":
                    collected_text.append(part.text)

    # 6. Return response — function_call takes priority
    if function_call_response:
        # 附帶 LLM 的文字說明（告訴使用者接下來要做什麼）
        if collected_text:
            function_call_response.text = "".join(collected_text)
        return ChatResponse(response=function_call_response)

    final_text = "".join(collected_text) if collected_text else "No response generated."
    return ChatResponse(response=TextResponse(content=final_text))

