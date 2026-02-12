# ADK vs GenAI SDK：技術評估

> 本文件記錄在實作「前端委託 Tool Calling」場景時，對 Google ADK 和 google-genai SDK 兩種方案的實戰比較。

## 結論

**以目前需求而言，ADK 是 over-engineering。GenAI SDK 是更合適的選擇。**

## 數據比較

| | ADK 版 | GenAI SDK 版 |
|--|--------|-------------|
| 核心檔案 | `agent_service.py` | `agent_service_genai.py` |
| 程式碼行數 | 271 行 | 196 行 |
| 核心呼叫 | `Agent` → `InMemoryRunner` → `run_async()` 遍歷 events | `client.aio.models.generate_content()` 一次呼叫 |
| Tool 處理 | 動態生成帶 type annotation 的 Python placeholder 函數 | 直接建立 `FunctionDeclaration` |
| 對話歷史 | 建立 `InMemorySession`，注入 events | 直接傳 `contents` 陣列 |

## 實際踩到的坑

### 1. Session deepcopy 問題（僅 ADK）

`InMemorySessionService.create_session()` 回傳的是 `deepcopy`，直接修改回傳的 session 物件不會影響內部儲存。必須 hack 進 `runner.session_service.sessions[...][...][session.id]` 操作內部 dict 才能正確注入歷史訊息。

**GenAI SDK 完全不存在這個問題** — 它沒有 session 概念，直接傳完整 contents 即可。

### 2. 動態生成 placeholder 函數（僅 ADK）

ADK 的 `FunctionTool` 靠 introspect Python 函數的 type annotation 來產生 schema。為了讓前端定義的 tool 能被 ADK 使用，我們必須在 runtime 動態生成帶有正確 type annotation 的 Python 函數 — 而這些函數永遠不會被執行。

**GenAI SDK 直接建立 `FunctionDeclaration`**，不需要這一層間接。

### 3. 攔截 function_call（僅 ADK）

ADK 的設計理念是「Agent 自動執行 Tool」。我們的需求卻是「把 function_call 回傳給前端」，所以要在 event stream 中手動攔截，違背框架設計意圖。

**GenAI SDK 回傳的 response 直接包含 function_call parts**，讀取即可。

## ADK 用到的功能 vs 繞過的功能

| ADK 功能 | 用到？ | 說明 |
|----------|--------|------|
| Multi-agent 協作 | ❌ | 只有一個 agent |
| Session 持久化 | ❌ | Stateless，前端傳 history |
| Tool 自動執行 | ❌ | 反而要攔截它不讓它跑 |
| Memory / State | ❌ | |
| Event Stream | ⚠️ | 只為了攔截 function_call |
| Planner | ❌ | |
| Callbacks / Hooks | ❌ | |

## 什麼時候該用 ADK？

- ✅ 需要 **多個 Agent 互相協作**（Router → Specialist agents）
- ✅ 需要 **server-side tool 自動執行**
- ✅ 需要 **Session 持久化**（長對話記憶）
- ✅ 計畫部署到 **Vertex AI Agent Engine**
- ✅ 需要 **Callbacks / Hooks** 做 logging、guardrails 等

## 建議

- **現階段** → 使用 GenAI SDK 版本，簡潔、好維護、少踩坑
- **未來擴展** → 若需求演進到 multi-agent、server-side tool execution、session 持久化時，再遷移到 ADK

兩個版本透過 `.env` 中的 `AGENT_BACKEND` 環境變數切換，可隨時比較測試。
