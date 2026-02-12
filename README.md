# ADK Agent Proxy

基於 [Google Agent Development Kit (ADK)](https://google.github.io/adk-docs/) 的 FastAPI 後端，實現 **前端委託 Tool Calling** 架構。

前端傳送 OpenAI 格式的 tool 定義 + 訊息歷史，ADK Agent（Gemini）決定要呼叫哪個 tool，將 `function_call` 回傳給前端執行。

## 架構流程

```
前端 → POST /chat {messages, tools}
  → ADK Agent 分析意圖，決定呼叫哪個 tool
  → 回傳 {type: "function_call", name, args, id}

前端執行 tool → POST /chat {messages (含 tool_result), tools}
  → ADK Agent 用 tool 結果產生最終回覆
  → 回傳 {type: "text", content: "..."}
```

## 快速開始

### 1. 安裝相依套件

```bash
uv sync
```

### 2. 設定環境變數

複製 `.env` 並填入你的 [Google AI Studio API Key](https://aistudio.google.com/apikey)：

```env
GOOGLE_GENAI_USE_VERTEXAI=FALSE
GOOGLE_API_KEY=your-api-key-here
```

### 3. 啟動 Server

```bash
uv run uvicorn app.main:app --reload --port 8000
```

Server 啟動後可至 http://localhost:8000/docs 查看 Swagger UI。

## API

### `GET /health`

健康檢查。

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
    "arguments": {"city": "台北"}
  }
}
```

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
| `tool_calls` | assistant 的 tool 呼叫（`[{id, name, arguments}]`） |
| `tool_call_id` | tool result 對應的 function_call id |
| `name` | tool 名稱（role 為 `"tool"` 時使用） |

### 完整 tool calling 範例

**Step 1：** 使用者提問 + 附帶 tools

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [{"role": "user", "content": "台北天氣如何？"}],
    "tools": [{"name": "get_weather", "description": "取得天氣", "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}]
  }'
# → {"response": {"type": "function_call", "id": "call_1", "name": "get_weather", "arguments": {"city": "台北"}}}
```

**Step 2：** 前端執行 tool 後，送回結果繼續對話

```bash
curl -s -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [
      {"role": "user", "content": "台北天氣如何？"},
      {"role": "assistant", "content": null, "tool_calls": [{"id": "call_1", "name": "get_weather", "arguments": {"city": "台北"}}]},
      {"role": "tool", "tool_call_id": "call_1", "name": "get_weather", "content": "{\"temperature\": 22, \"condition\": \"晴天\"}"}
    ],
    "tools": [{"name": "get_weather", "description": "取得天氣", "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}]
  }'
# → {"response": {"type": "text", "content": "台北目前天氣晴朗，氣溫約 22 度。"}}
```

## 技術細節

- **動態 Tool 生成** — 前端傳入的 tool 定義會被轉為帶有正確 type annotation 的 Python 函數，讓 ADK 能自動 introspect 產生 schema
- **Function Call 攔截** — 遍歷 `runner.run_async()` 的 events，攔截 `function_call` 回傳給前端，不在後端執行
- **Stateless** — 每次 request 都建立新的 session，前端負責傳送完整訊息歷史

## 專案結構

```
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI 入口 + CORS
│   ├── models.py            # Pydantic request/response schemas
│   └── agent_service.py     # ADK Agent 核心邏輯
├── .env                     # 環境變數（API Key）
├── .gitignore
├── pyproject.toml
└── README.md
```
