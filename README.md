# Agent Proxy

FastAPI 後端，實現 **前端委託 Tool Calling** 架構。支援兩種後端實作供比較。

前端傳送 OpenAI 格式的 tool 定義 + 訊息歷史，LLM（Gemini）決定要呼叫哪個 tool，將 `function_call` 回傳給前端執行。

## 架構流程

```
前端 → POST /chat {messages, tools}
  → LLM 分析意圖，決定呼叫哪個 tool
  → 回傳 {type: "function_call", name, args, id, text}

前端執行 tool → POST /chat {messages (含 tool_result), tools}
  → LLM 用 tool 結果產生最終回覆
  → 回傳 {type: "text", content: "..."}
```

## 快速開始

### 1. 安裝相依套件

```bash
uv sync
```

### 2. 設定環境變數

編輯 `.env`，填入你的 [Google AI Studio API Key](https://aistudio.google.com/apikey)：

```env
GOOGLE_GENAI_USE_VERTEXAI=FALSE
GOOGLE_API_KEY=your-api-key-here
AGENT_BACKEND=adk          # adk 或 genai
```

### 3. 啟動 Server

```bash
uv run uvicorn app.main:app --reload --port 8000
```

Server 啟動後可至 http://localhost:8000/docs 查看 Swagger UI。

## 後端比較：ADK vs GenAI SDK

本專案提供兩種後端實作，透過 `.env` 中的 `AGENT_BACKEND` 切換：

### 差異對照

| | ADK 版 (`agent_service.py`) | GenAI SDK 版 (`agent_service_genai.py`) |
|--|------|------|
| 程式碼行數 | 261 行 | 188 行 |
| 核心呼叫方式 | `Agent` → `InMemoryRunner` → `run_async()` 遍歷 events | `client.aio.models.generate_content()` 一次呼叫 |
| Tool 處理 | 動態生成帶 type annotation 的 Python 函數，讓 ADK introspect | 直接建立 `FunctionDeclaration`，傳給 API |
| Session 管理 | 建立 `InMemorySession`，注入歷史 events | 不需要，直接傳 contents |
| Function Call 攔截 | 遍歷 event stream，攔截 `function_call` event | 直接讀取 response parts |
| 擴展性 | 支援 multi-agent、session 持久化、callbacks | 輕量，純 API 呼叫 |
| 適用場景 | 複雜 agent 系統、需要 ADK 生態整合 | 簡單 tool calling proxy、快速原型 |

### ADK 版獨有優勢

- Multi-agent 協作（Router → Specialist agents）
- Session 持久化（長對話記憶）
- Tool 自動執行（server-side tool execution）
- Callbacks / Hooks
- 未來部署到 Vertex AI Agent Engine

### GenAI SDK 版獨有優勢

- 程式碼更簡潔，易於理解和維護
- 沒有 Runner / Session / Event 等抽象層開銷
- 依賴更少，啟動更快
- 對 API 行為有完整控制

## API

### `GET /health`

健康檢查，回傳包含 `backend` 欄位顯示目前使用的版本。

```json
{"status": "ok", "backend": "adk"}
```

### `POST /chat`

主要對話端點。

**Request Body：**

```json
{
  "messages": [
    {"role": "user", "content": "台北天氣如何？"}
  ],
  "tools": [
    {
      "name": "get_weather",
      "description": "取得指定城市的天氣資訊",
      "parameters": {
        "type": "object",
        "properties": {
          "city": {"type": "string", "description": "城市名稱"}
        },
        "required": ["city"]
      }
    }
  ],
  "model": "gemini-2.0-flash"
}
```

**Response — LLM 決定呼叫 tool 時：**

```json
{
  "response": {
    "type": "function_call",
    "id": "call_abc123",
    "name": "get_weather",
    "arguments": {"city": "台北"},
    "text": "讓我幫你查詢台北的天氣資訊。",
    "thought_signature": "base64_encoded_string..."
  }
}
```

> **Gemini 2.5+ 注意：** `thought_signature` 是 Gemini 2.5 Pro 以上模型的必要欄位。前端必須在送回 tool result 時原封不動帶回這個字段，否則會報 400 錯誤。

**Response — LLM 回傳文字時：**

```json
{
  "response": {
    "type": "text",
    "content": "台北目前天氣晴，氣溫 22 度。"
  }
}
```

### 訊息格式（OpenAI 相容）

| 欄位 | 說明 |
|------|------|
| `role` | `"user"` / `"assistant"` / `"tool"` |
| `content` | 文字內容（assistant 呼叫 tool 時為 `null`） |
| `tool_calls` | assistant 的 tool 呼叫（`[{id, name, arguments, thought_signature?}]`） |
| `tool_call_id` | tool result 對應的 function_call id |
| `name` | tool 名稱（role 為 `"tool"` 時使用） |

### 完整 tool calling 範例

**Step 1：** 使用者提問 + 附帶 tools

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [{"role": "user", "content": "台北天氣如何？"}],
    "tools": [{
      "name": "get_weather",
      "description": "取得天氣",
      "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
    }]
  }'
# → {"response": {"type": "function_call", "id": "...", "name": "get_weather", "arguments": {"city": "台北"}, "text": "...", "thought_signature": "abc123..."}}
```

**Step 2：** 前端執行 tool 後，送回結果繼續對話

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [
      {"role": "user", "content": "台北天氣如何？"},
      {"role": "assistant", "content": null, "tool_calls": [{"id": "call_1", "name": "get_weather", "arguments": {"city": "台北"}, "thought_signature": "abc123..."}]},
      {"role": "tool", "tool_call_id": "call_1", "name": "get_weather", "content": "{\"temperature\": 22, \"condition\": \"晴天\"}"}
    ],
    "tools": [{
      "name": "get_weather",
      "description": "取得天氣",
      "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
    }]
  }'
# → {"response": {"type": "text", "content": "台北目前天氣晴朗，氣溫約 22 度。"}}
```

> **重要：** Step 2 的 `tool_calls` 中必須包含 Step 1 回傳的 `thought_signature`，否則 Gemini 2.5+ 會報 400 錯誤。

## 專案結構

```
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI 入口（透過 AGENT_BACKEND 切換版本）
│   ├── models.py                # Pydantic request/response schemas
│   ├── agent_service.py         # ADK 版核心邏輯
│   └── agent_service_genai.py   # GenAI SDK 版核心邏輯
├── .env                         # 環境變數（API Key + 後端選擇）
├── .gitignore
├── pyproject.toml
└── README.md
```
