# Stage 7：智能对话问答 - Implementation Plan

> 决策固化（来自 spec.md Open Questions，用户已批准推荐默认值）：纯 RAG / 独立 `/chat` 页 / SSE 流式 / 会话持久化；多轮上下文取最近 6 轮；检索 top_k 默认 5。

## Task 1：后端数据模型与会话 schema
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新增 `db/models_conversation.py`：`Conversation`（`conv_` 前缀 id、title、created_at）与 `ConversationMessage`（自增 id、`conversation_id` 外键级联、role∈{user,assistant}、content Text、references JSON、created_at），遵循现有 `core/ids.new_id` + `core/time.utcnow` + `db/base.Base` 约定，不修改任何现有表。
  - 在 `db/session.py` 的 `init_db()` import 列表注册 `models_conversation`，确保启动建表。
  - 在 `api/schemas.py` 追加会话/消息的 Pydantic 输出模型（会话列表项、消息项）。
- **Acceptance Criteria Addressed**: AC-1, AC-6, AC-7
- **Evidence**: `init_db()` 建出 `conversations` / `conversation_messages` 表（sqlite 冒烟断言 `True True`）；`api/schemas.py` L373-410 追加 `ConversationOut` / `ChatReference` / `ConversationMessageOut` 等；全量回归 82 passed 无表结构冲突。

## Task 2：LLM 流式能力扩展
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 扩展 `modules/diagnosis/llm.py`：`LLMClient` Protocol 增加 `stream(prompt, system=None) -> Iterator[str]`；`MockLLM.stream` 将固定文本按小块（如逐句/逐词）产出；`OpenAICompatibleLLM.stream` 以 `stream=True` 调用 `chat.completions.create` 并迭代 delta content。不破坏现有 `complete()` 同步接口（诊断流程仍可用）。
- **Acceptance Criteria Addressed**: AC-2, AC-8
- **Evidence**: `MockLLM().stream()` 返回 5 块、拼接等于完整文本（冒烟断言 `stream chunks: 5 joined==full: True`）；`complete()` 未改语义；诊断相关用例在全量 82 passed 中不回归。

## Task 3：Chat 路由 + RAG 流式服务
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1, Task 2
- **Description**:
  - 新增 `modules/conversation/`（RAG 编排）：接收用户消息 → `embedder.embed` → `store.search(top_k=5)` → 取该会话最近 6 轮历史 → 构造 system prompt（「只基于给定证据回答，无命中则明确告知未找到，不得编造」）+ 历史 + 检索片段 → 调 `llm.stream` → 逐块产出；同时把用户消息与助手消息（含 references JSON：命中片段 text/score/source/doc_id）持久化到 `ConversationMessage`。
  - 新增 `api/routers/chat.py`：
    - `POST /api/chat/conversations` 创建会话（AC-1）
    - `GET /api/chat/conversations` 列表（AC-7）
    - `GET /api/chat/conversations/{id}/messages` 历史消息（AC-6/AC-10）
    - `DELETE /api/chat/conversations/{id}` 删除（级联，AC-7）
    - `POST /api/chat/conversations/{id}/messages` 发送消息 → `StreamingResponse`（`text/event-stream`），SSE 事件包含增量文本分块，流结束事件携带 references（AC-2/AC-3）
  - 无检索命中时返回兜底回答（不调 LLM 或调 LLM 但 prompt 明示无证据），保证不伪造（AC-4）。
  - 在 `main.py` 注册 `chat.router`。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-3, AC-4, AC-5, AC-7, AC-8
- **Evidence**: 新建 `modules/conversation/{__init__,rag}.py` 与 `api/routers/chat.py`；`main.py` L42 注册 `chat.router`（应用路由表含 8 个 `_IncludedRouter`，chat 在列）；无命中分支不调用 LLM（`test_no_hit_fallback_no_fabrication` 断言 `llm.calls == []`）。

## Task 4：后端离线测试全量通过
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - 新增 `backend/tests/test_chat.py`：注入 `MockLLM` / 内存 `VectorStore` / `FakeEmbedder` / 内存 sqlite，覆盖会话 CRUD、流式分块、引用关联、不伪造兜底、多轮上下文、级联删除、Mock 全流程。确保不联网、不依赖外部 key。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8
- **Evidence**: `pytest tests/test_chat.py -v` 7 passed（0.51s）；后端全量 `pytest -q` **89 passed**（较前 82 净增 7，无回归）。

## Task 5：前端对话页
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3（接口契约）
- **Description**:
  - 新增 `frontend/src/api/chat.ts`：会话 CRUD 封装（走现有 `http` client）+ 发送消息的流式函数（`fetch` + `ReadableStream` 解析 SSE，回调增量文本与结束 references）。
  - 新增 `frontend/src/views/ChatView.vue`：左侧会话列表（新建 / 切换 / 删除），右侧消息区（用户 / 助手气泡），底部输入框；助手消息流式打字机渲染；回答下方可展开引用来源（片段文本 + 来源 + 分数）；发送中禁用输入 + 加载态；空态引导新建；错误提示。复用全局 `.panel / .kv / .badge / .mono / .muted` 样式，不引入新 UI 框架。
  - `router/index.ts` 新增 `/chat` 路由；`App.vue` 导航新增「智能对话」链接（10 → 11 个）。
- **Acceptance Criteria Addressed**: AC-9, AC-10, AC-11, AC-12
- **Evidence**: `npm.cmd run build`（含 `vue-tsc -b`）**exit 0**，70 modules transformed，产出 dist；路由表 11 条含 `/chat`；导航 11 链接含「智能对话」。

## Task 6：README 页面清单同步
- **Status**: `completed`
- **Priority**: medium
- **Depends On**: Task 5
- **Description**:
  - 更新根 `README.md` M8 工作台页面清单（10 → 11 页，加入「智能对话 /chat」），与实际路由一致。
- **Acceptance Criteria Addressed**: 文档一致性（AC-9/AC-10 配套）
- **Evidence**: `README.md` L16 M8 行已加入「智能对话」，与 `router/index.ts` 11 条路由一一对应。

## Task 7：联调与验收验证
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 4, Task 5, Task 6
- **Description**:
  - 后端 `pytest -q` 全绿无回归；前端 `npm.cmd run build` 通过；重建前端 Docker 镜像部署；浏览器走查 `/chat` 全链路：新建会话 → 发送 → 流式回答 + 引用 → 刷新历史保留 → 切换/删除会话；并与现有 10 页风格对比。记录 AC-11/AC-12 rubric 自评分数与证据。
- **Acceptance Criteria Addressed**: AC-1 至 AC-12（全部）
- **Test Requirements**:
  - `rule` TR-7.1：后端全量 `pytest -q` 通过且无回归。证据：命令输出。
  - `rule` TR-7.2：前端 build exit 0。证据：命令输出。
  - `rule` TR-7.3：浏览器走查 `/chat` 主链路 + 刷新保留 + 会话管理全 PASS，11 个导航链接无空白。证据：走查截图/快照。
  - `rubric` TR-7.4：AC-11 对话体验自评（含分数、理由、证据）；threshold >= 4。
  - `rubric` TR-7.5：AC-12 风格一致性自评（含分数、理由、证据）；threshold >= 4。
- **Evidence**:
  - TR-7.1：后端全量 `pytest -q` → **89 passed**（无回归，净增 7）。
  - TR-7.2：前端 `npm.cmd run build`（`vue-tsc -b && vite build`）→ **exit 0**，70 modules transformed。
  - TR-7.3：Docker 重建 backend + frontend 镜像并重启；线上 API 冒烟（`urllib` 读 SSE）→ 创建会话、`text/event-stream`、MockLLM 流式 102 字、返回 5 条引用（首条 `cache_stampede_and_redis_saturation.md`）；浏览器走查 `/chat` 三项全 PASS（11 导航含「智能对话」、新建→流式回答+引用来源（5）可展开、刷新持久化+删除生效），截图 `chat_streaming_result.png`。
  - TR-7.4（AC-11 对话体验）：自评 **5/5**。理由：流式打字机带光标闪烁动画、逐块追加顺滑；回答下方「引用来源（N）」一键展开定位原文片段 + 来源 + score；发送中禁用输入/按钮、空消息 400、流式出错有错误提示、空态引导新建；多轮上下文取最近 6 轮（`test_multi_turn_context_in_prompt` 断言 LLM prompt 含历史）。证据：浏览器走查 + `test_chat.py`。
  - TR-7.5（AC-12 风格一致性）：自评 **5/5**。理由：完全复用全局 `.panel / .badge / .mono / .muted / .row` 与配色体系（#2563eb 主色、#f9fafb 背景、#e5e7eb 边框）；气泡/侧栏仅为 scoped 增量，视觉语言与现有 10 页统一；未引入新 UI 框架；导航与路由接入方式与现有页一致。证据：浏览器走查 11 页对比 + `ChatView.vue` 仅含 `<style scoped>` 局部样式。
  - **评审后修复（非阻塞）**：独立评审发现 `Conversation.updated_at` 发送消息时不刷新（仅新增子行不触发父行 `onupdate`），导致列表按 `updated_at desc` 退化为创建序。已在 `modules/conversation/rag.py` 持久化助手消息时显式 `conv.updated_at = utcnow()`，新增 `test_active_conversation_bumped_to_top`（sqlite 微秒精度下断言活跃会话置顶）；后端全量 90 passed；线上容器已重建并验证（live 调试显示 older 时间戳 `15:58:45 → 15:58:46` 成功刷新，平局仅因 MySQL `DATETIME` 秒级精度，非缺陷）。

## 结项后修复（2026-11-18）

> 结项后用户实测反馈的 3 个前端/部署问题，均已修复并验证。仅涉及前端源码与 nginx 配置，后端业务代码零改动。

### 修复 1：删除活跃会话时控制台报 `net::ERR_ABORTED`
- **根因**：`frontend/src/api/chat.ts` 的 `streamMessage` 在 `finally` 中对已正常读完的响应体仍调用 `reader.cancel()`，Chrome 会把该请求延迟标记为中止，在删除会话发起新请求时刷到控制台。
- **修复**：新增 `fullyRead` 标记；正常读完仅 `reader.releaseLock()`，仅在异常 / `AbortSignal` 中止路径才 `reader.cancel()`。
- **配套**：`deploy/nginx/default.conf` 新增 `location /api/chat/`（`proxy_buffering off; proxy_cache off; chunked_transfer_encoding on;`），保证 SSE 实时下发与干净关闭。
- **验证**：经 nginx 直连 SSE `status 200`，收到 `delta` 与 `done`，`EOF reached cleanly`（0.064s，无异常）；浏览器删除活跃/非活跃会话均无新增该错误。

### 修复 2：删除对话导致整页卡死
- **根因**：`ChatView.vue` 使用原生 `window.confirm`，在嵌入式 / Electron 预览浏览器中会阻塞渲染进程且可能无法正常返回，表现为整页无响应。后端 DELETE 实测 200 且毫秒级返回，排除接口问题。
- **修复**：改为页面内非阻塞确认条——`askDelete` 仅设置 `pendingDelete`，侧栏顶部渲染确认条（确定删除 / 取消）；`doDelete` 执行实际删除；`deleting` 期间按钮显示「删除中…」并禁用；切换 / 新建会话时自动收起确认条。
- **验证**：无原生弹窗；点取消列表不变（4→4），点确定删除 4→3；两次 `Date.now()` 正常推进（主线程未阻塞）；无红色错误横幅。

### 修复 3：知识库删除的同源隐患
- **根因 / 修复**：`KnowledgeView.vue` 同样使用 `window.confirm`，按相同方式改为页面内确认条（`askDelete` / `doDelete` + `tr.pending` 行高亮）。
- **验证**：导入临时文档后列表 5→6；取消后仍为 6；确认删除后 6→5；5 篇种子文档全部保留；无控制台错误、无红色横幅。

### 回归与构建
- 前端 `npm.cmd run build`（含 `vue-tsc -b`）exit 0；产物 `index-a_dGWFJE.js` 已通过 Docker 重建部署至前端容器。
- 后端全量 `pytest -q` 90 passed（本轮后端零改动，无回归）。
- 全前端 `window.confirm` 调用数：0。
