"""
FastAPI 入口 — Agent Proxy Server

提供 POST /chat endpoint，接收前端 OpenAI 格式的 messages + tools，
透過 LLM 決定要呼叫哪個 tool，回傳 function_call 或 text 給前端。

透過環境變數 AGENT_BACKEND 切換後端實作：
- "adk"   → 使用 Google ADK（預設）
- "genai" → 使用 google-genai SDK 直接呼叫 Gemini API
"""

import os

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.models import ChatRequest, ChatResponse

# 根據環境變數選擇後端
AGENT_BACKEND = os.environ.get("AGENT_BACKEND", "adk").lower()

if AGENT_BACKEND == "genai":
    from app.agent_service_genai import run_agent_with_tools
else:
    from app.agent_service import run_agent_with_tools

print(f"🚀 Agent backend: {AGENT_BACKEND}")

app = FastAPI(
    title="Agent Proxy",
    description=f"LLM Agent Proxy (backend: {AGENT_BACKEND}) — delegates tool execution to the frontend",
    version="0.2.0",
)

# CORS — 允許前端跨域存取
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check():
    return {"status": "ok", "backend": AGENT_BACKEND}


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    接收前端訊息 + tools 定義，回傳 function_call 或 text。

    Request body:
    - messages: OpenAI 格式的訊息歷史
    - tools: OpenAI 格式的 tool 定義
    - model: Gemini model 名稱 (預設 gemini-2.0-flash)

    Response:
    - type: "function_call" → 前端需執行該 tool 並送回結果
    - type: "text" → 最終回覆文字
    """
    try:
        result = await run_agent_with_tools(request)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
