"""
Google GenAI SDK 版 Agent Service — 直接呼叫 Gemini API，不經過 ADK。

與 ADK 版 (agent_service.py) 相比，這個版本：
- 不需要 Runner、Session、Event 等 ADK 概念
- 不需要動態生成 Python 函數作為 placeholder
- 直接把 OpenAI 格式的 tools 轉為 Gemini FunctionDeclaration
- 程式碼量大幅減少
"""

import base64
import os
import uuid

from google import genai
from google.genai import types

from app.models import (
    ChatRequest,
    ChatResponse,
    FunctionCallResponse,
    Message,
    TextResponse,
)


def _build_gemini_tools(request: ChatRequest) -> list[types.Tool] | None:
    """將 OpenAI 格式的 tool 定義轉為 Gemini Tool 格式。"""
    if not request.tools:
        return None

    declarations = []
    for tool_def in request.tools:
        # 轉換 properties
        properties = {}
        for prop_name, prop_info in tool_def.parameters.properties.items():
            prop_type = prop_info.get("type", "string")
            type_map = {
                "string": types.Type.STRING,
                "number": types.Type.NUMBER,
                "integer": types.Type.INTEGER,
                "boolean": types.Type.BOOLEAN,
                "array": types.Type.ARRAY,
                "object": types.Type.OBJECT,
            }
            schema_kwargs = {"type": type_map.get(prop_type, types.Type.STRING)}
            if "description" in prop_info:
                schema_kwargs["description"] = prop_info["description"]
            if "enum" in prop_info:
                schema_kwargs["enum"] = prop_info["enum"]
            properties[prop_name] = types.Schema(**schema_kwargs)

        declarations.append(
            types.FunctionDeclaration(
                name=tool_def.name,
                description=tool_def.description,
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties=properties,
                    required=tool_def.parameters.required or [],
                ),
            )
        )

    return [types.Tool(function_declarations=declarations)]


def _convert_messages(messages: list[Message]) -> list[types.Content]:
    """將 OpenAI 格式的 messages 轉為 Gemini Content 格式。"""
    import json

    contents = []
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
    return contents


async def run_agent_with_tools(request: ChatRequest) -> ChatResponse:
    """
    直接呼叫 Gemini API，不經過 ADK。

    比 ADK 版簡潔得多：
    - 不需要建立 Agent、Runner、Session
    - 不需要動態生成 placeholder 函數
    - 不需要遍歷 event stream 攔截 function_call
    """
    # 1. 建立 client
    client = genai.Client(api_key=os.environ.get("GOOGLE_API_KEY"))

    # 2. 轉換 messages 和 tools
    contents = _convert_messages(request.messages)
    tools = _build_gemini_tools(request)

    # 3. 設定 system instruction
    system_instruction = (
        "You are a helpful assistant. Use the available tools when appropriate "
        "to answer the user's questions. Always respond in the same language the user uses.\n\n"
        "IMPORTANT: When you decide to call a tool, you MUST also include a brief text message "
        "explaining what you are about to do. For example, say something like '讓我幫你查詢台北的天氣' "
        "before calling the tool. Never call a tool without providing an accompanying text explanation."
    )

    # 4. 呼叫 Gemini API — 就這麼簡單
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        tools=tools,
    )

    response = await client.aio.models.generate_content(
        model=request.model,
        contents=contents,
        config=config,
    )

    # 5. 解析回應
    if not response.candidates or not response.candidates[0].content.parts:
        return ChatResponse(
            response=TextResponse(content="No response generated.")
        )

    parts = response.candidates[0].content.parts
    collected_text = []
    function_call_response = None

    for part in parts:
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
        elif part.text:
            collected_text.append(part.text)

    # 6. 回傳結果
    if function_call_response:
        if collected_text:
            function_call_response.text = "".join(collected_text)
        return ChatResponse(response=function_call_response)

    final_text = "".join(collected_text) if collected_text else "No response generated."
    return ChatResponse(response=TextResponse(content=final_text))
