"""
FastAPI 入口 — ADK Agent Proxy Server

提供 POST /chat endpoint，接收前端 OpenAI 格式的 messages + tools，
透過 ADK Agent 決定要呼叫哪個 tool，回傳 function_call 或 text 給前端。
"""

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.agent_service import run_agent_with_tools
from app.models import ChatRequest, ChatResponse

app = FastAPI(
    title="ADK Agent Proxy",
    description="Google ADK Agent that delegates tool execution to the frontend",
    version="0.1.0",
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
    return {"status": "ok"}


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
