# Stage 7「智能对话问答」只读评审报告

> 评审员角色：Stage 7 独立只读评审员。本报告仅读取源码 / 测试 / 文档并运行验证命令，未修改任何源码、测试或文档（唯一写入即本 review.md）。
> 评审日期：2026-11-16

## ① 评审范围与方法

**范围**：核对实现是否满足 `.trae/specs/stage7_conversational_qa/spec.md` 的全部 12 条验收标准（AC-1 ~ AC-10 为 `rule`，AC-11 / AC-12 为 `rubric`，阈值 ≥ 4）。

**方法**：
1. 通读 spec.md / tasks.md 与全部必读源码、测试、前端文件、README。
2. 运行后端全量 `pytest -q`，复现 tasks.md 声称的「89 passed 无回归」。
3. 单独运行 `pytest tests/test_chat.py -v`，核对 7 个对话用例明细与断言强度。
4. 运行前端 `npm.cmd run build`（含 `vue-tsc -b`），核对 exit 0 与产物。
5. 执行 sqlite 内存冒烟：`init_db()` 后检查表清单，确认新增 2 张表存在且 M1-M6 既有表未被改 / 删。
6. 代码走查逐条映射 AC → 证据（文件:行号）。
7. 对 AC-11 / AC-12 rubric，结合代码判断 tasks.md 自评 5/5 是否合理（是否达 ≥ 4 阈值）。

**方法限制**：本评审为只读代码 + 自动化验证，未重新执行浏览器走查。AC-9 / AC-10 / AC-11 / AC-12 中「浏览器走查」类证据以 tasks.md 自述为准，本评审通过「代码完整性 + build 通过 + 测试覆盖」交叉验证其可信度，不将「未亲自跑浏览器」判定为缺陷。

---

## ② 逐条 AC 结论表

| AC | 类型 | 结论 | 证据（文件:行号） |
|----|------|------|------------------|
| AC-1 创建会话返回非空 conv_ id | rule | **PASS** | [chat.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L33-L39) `POST /api/chat/conversations` status 201 → `ConversationOut`；[models_conversation.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_conversation.py#L23-L31) `conversation_id` 默认 `_id("conv")` 前缀；[schemas.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py#L373-L378) 含 `conversation_id/title/created_at/updated_at`；[test_chat.py](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L75-L83) 断言 201 + `startswith("conv_")` + 时间字段非空。 |
| AC-2 SSE 流式分块 | rule | **PASS** | [chat.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L75-L99) `StreamingResponse(media_type="text/event-stream")`，[_sse_format](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L69-L72) 发 `event: delta`；[rag.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L126-L133) 逐块 yield；[llm.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py#L42-L49) MockLLM.stream 切 ~5 块；[test_chat.py](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L87-L100) 断言 content-type 含 `text/event-stream`、`len(deltas)>=2`、拼接等于完整文本；前端 [chat.ts](file:///d:/code/medium/AIOps/frontend/src/api/chat.ts#L64-L114) `fetch + ReadableStream` 解析 SSE，[ChatView.vue](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L134-L143) 逐块追加 + [L223](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L223) 光标闪烁。 |
| AC-3 回答关联引用（text/source/score）且前端可展开 | rule | **PASS** | [rag.py serialize_references](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L47-L57) 含 text/score/doc_id/source/chunk_index；[L145](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L145) done 事件携带 references，[L136-L141](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L136-L141) 持久化到 `ConversationMessage.references` JSON；[schemas.py ChatReference](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py#L386-L401)；[test_chat.py](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L101-L111) 断言 done refs 非空且含 source/doc_id，持久化 assistant 消息也带 references；前端 [ChatView.vue L224-L235](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L224-L235) `<details>` 一键展开，展示 source + score + 片段文本。 |
| AC-4 不伪造：无命中不调 LLM / 兜底文案 / references 空 | rule | **PASS** | [rag.py L122-L125](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L122-L125) `if not hits` → 直接产出 `NO_HIT_FALLBACK`、**不调用 LLM**；[L140](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L140) `references or None` 存库，[L145](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L145) done 携带空列表；[SYSTEM_PROMPT L20-L24](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L20-L24) 明示不得编造；[test_chat.py L115-L135](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L115-L135) 断言回答含「未找到」、假实体 `XYZ_999` 不回显、`_done_refs==[]`、**`llm.calls == []`**、持久化 assistant references 为 None。 |
| AC-5 多轮上下文：prompt 含最近 6 轮历史 | rule | **PASS** | [rag.py L31-L32](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L31-L32) `HISTORY_ROUNDS = 6`；[fetch_history L60-L68](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L60-L68) 取最近 `6*2=12` 条消息（6 轮），按 id 正序，排除当前消息；[build_prompt L82-L87](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L82-L87) 注入【对话历史】段；[test_chat.py L139-L153](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L139-L153) 断言第二轮 prompt 含上一轮用户问题 + 助手回答 + 「对话历史」字样。 |
| AC-6 会话持久化 + 列表 + 历史消息 | rule | **PASS** | [models_conversation.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_conversation.py) 定义 `Conversation` / `ConversationMessage` 两张表；[session.py init_db L51-L64](file:///d:/code/medium/AIOps/backend/aiops_platform/db/session.py#L51-L64) 注册 `models_conversation` 并 `create_all`；sqlite 冒烟确认 28 张表含 `conversations` / `conversation_messages`，M1-M6 既有表全在；[chat.py list L42-L58](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L42-L58) 提供列表与历史消息接口；[test_chat.py L107-L111 / L192-L199](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L192-L199) 断言持久化可查。 |
| AC-7 会话列表 / 切换 / 级联删除 | rule | **PASS** | [chat.py delete L61-L66](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L61-L66) `db.delete(conv)`；[models_conversation.py L33-L35](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_conversation.py#L33-L35) `cascade="all, delete-orphan"` + [L42-L44](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_conversation.py#L42-L44) 外键；[test_chat.py L157-L188](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L157-L188) 断言删前消息 ≥2、删后 `count==0`、列表不含、访问已删会话 → 404；前端 [ChatView.vue L88-L103](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L88-L103) 删除 / [L68-L73](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L68-L73) 切换。 |
| AC-8 Mock 降级端到端可跑通；测试离线不联网 | rule | **PASS** | [llm.py get_llm L106-L111](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py#L106-L111) 无 `llm_api_key` → `MockLLM`；[conftest.py L7-L10](file:///d:/code/medium/AIOps/backend/tests/conftest.py#L7-L10) 设 `DATABASE_URL="sqlite://"`、不设 `LLM_API_KEY` → 全量测试在 Mock + 内存 sqlite + eager celery 下离线运行；[test_chat.py L61-L71](file:///d:/code/medium/AIOps/backend/tests/test_chat.py#L61-L71) 显式注入 `MockLLM / InMemoryVectorStore / FakeEmbedder`；`test_chat.py` 7 passed，全量 89 passed 均离线。 |
| AC-9 前端 /chat 页渲染与主链路 | rule | **PASS** | [router/index.ts L27](file:///d:/code/medium/AIOps/frontend/src/router/index.ts#L27) 注册 `/chat`（共 11 条路由）；[App.vue L20](file:///d:/code/medium/AIOps/frontend/src/App.vue#L20) 导航新增「智能对话」（11 链接）；[ChatView.vue](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue) 侧栏 + 消息气泡 + 输入框完整渲染；前端 `npm.cmd run build` exit 0、70 modules transformed、产出 dist。（浏览器走查证据来自 tasks.md 自述；代码 + build 交叉验证通过。） |
| AC-10 前端历史保留与会话管理 | rule | **PASS** | [ChatView.vue L163-L169](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L163-L169) `onMounted` 加载会话列表并取首会话消息 → 刷新 / 重进可恢复；[L54-L66](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L54-L66) 切换加载历史；[L148-L153](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L148-L153) 发送后从服务端回读确认持久化；[L88-L103](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L88-L103) 删除后消失。 |
| AC-11 对话体验质量（rubric ≥4） | rubric | **PASS（≥4，自评 5/5 合理）** | tasks.md TR-7.4 自评 5/5。代码佐证：流式打字机带光标闪烁动画 [ChatView.vue L223 / L397-L410](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L397-L410)；引用「引用来源（N）」一键展开定位 source + score + 原文 [L224-L235](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L224-L235)；发送中禁用输入与按钮 [L244 / L247](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L244)；空消息 400 [chat.py L85-L91](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L85-L91)；流式出错有错误提示 [ChatView.vue L145-L147 / L177](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L145-L147)；空态引导新建 [L200 / L208-L210 / L252-L255](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L200)；多轮取最近 6 轮。达 ≥4 阈值，5/5 自评合理。 |
| AC-12 风格一致性（rubric ≥4） | rubric | **PASS（≥4，自评 5/5 合理）** | tasks.md TR-7.5 自评 5/5。代码佐证：完全复用全局 `.panel / .badge / .badge-blue / .badge-green / .mono / .muted`（[ChatView.vue L181-L235](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L181-L235) 模板直接使用这些类）；仅 `<style scoped>` 增量布局 / 气泡样式 [L261-L467](file:///d:/code/medium/AIOps/frontend/src/views/ChatView.vue#L261-L467)，配色沿用 `#2563eb / #f9fafb / #e5e7eb` 全局体系；未引入新 UI 框架；路由 / 导航接入方式与现有 10 页一致；[README.md L16](file:///d:/code/medium/AIOps/README.md#L16) M8 页面清单同步为 11 页含「智能对话」。达 ≥4 阈值，5/5 自评合理。 |

**验证命令复核结果**：
- 后端全量：`pytest -q` → **89 passed in 28.20s**（exit 0，无回归，与 tasks.md 一致）。
- 对话专项：`pytest tests/test_chat.py -v` → **7 passed in 0.39s**（7 个用例全绿）。
- 前端：`npm.cmd run build`（`vue-tsc -b && vite build`）→ **exit 0**，70 modules transformed，产出 `dist/`。
- sqlite 冒烟：`init_db()` 后 28 张表，含 `conversations` / `conversation_messages`，M1-M6 既有表（anomaly_events / correlation_runs / dataset_versions / detection_runs / diagnosis_runs / knowledge_documents / task_runs 等）全部仍在。
- 表归属 grep：`conversation` 关键字仅出现在 [models_conversation.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_conversation.py)（新增）与 [session.py](file:///d:/code/medium/AIOps/backend/aiops_platform/db/session.py)（import 注册），M1-M6 既有模型文件零改动。

---

## ③ 发现的问题

### 问题 1（低 / 非阻塞）：`Conversation.updated_at` 在发送消息后不刷新，列表排序退化为按创建时间
- **位置**：[models_conversation.py L29-L31](file:///d:/code/medium/AIOps/backend/aiops_platform/db/models_conversation.py#L29-L31) 定义 `updated_at` 带 `onupdate=utcnow`；但 [rag.py stream_answer L93-L145](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/conversation/rag.py#L93-L145) 仅 `db.add` 新的 `ConversationMessage` 行，从不触碰 `Conversation` 行，SQLAlchemy 的 `onupdate` 仅在该行被 UPDATE 时触发，因此 `updated_at` 停留在会话创建时刻。
- **影响**：[chat.py L45](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/chat.py#L45) `list_conversations` 按 `updated_at desc` 排序，实际退化为按创建时间倒序，最近活跃的会话不会置顶。
- **是否违反 AC**：否。AC-7 / AC-10 的 pass condition（列表展示、切换更新、删除消失、刷新历史仍在）均满足；仅「最近活跃置顶」这一未明文要求的 UX 细节缺失。
- **严重度**：低；**是否阻塞**：否。
- **建议**（非必须，不影响本次通过）：在助手消息持久化后显式 touch 一下会话（例如 `conv.updated_at = utcnow(); db.add(conv)` 或刷新关系），使 `updated_at` 反映最后活跃时间。

### 方法说明（非缺陷）
- 本评审未重新执行浏览器走查，AC-9 / AC-10 / AC-11 / AC-12 中浏览器侧证据以 tasks.md 自述为基础，叠加本评审的代码完整性走查 + 前端 build 通过 + 后端测试覆盖交叉验证。若需 100% 浏览器证据，建议验收方补一次现场走查截图存档。

---

## ④ 整体结论

**整体结论：PASS**

- 12 条 AC 全部达成：AC-1 ~ AC-10（rule）逐条 PASS；AC-11 / AC-12（rubric）自评 5/5，经代码核验达 ≥4 阈值，自评合理。
- 后端全量 89 passed 无回归；前端 build exit 0；新增 2 张表经 `init_db` 建出且未修改 M1-M6 既有表结构与核心业务逻辑；测试全程离线（MockLLM / InMemoryVectorStore / FakeEmbedder / 内存 sqlite）。
- 发现 1 个低严重度、非阻塞的 UX 改进点（`updated_at` 未随消息刷新），不构成必须修复项，不阻塞本次通过。

**必须修复的问题清单**：无（整体 PASS）。

---

## ⑤ 结项后修复复核（2026-11-18）

结项后用户实测反馈 2 个交互缺陷（删除对话报 `net::ERR_ABORTED`、删除对话整页卡死）及 1 个同源隐患（知识库删除）。修复详情见 `tasks.md`「结项后修复（2026-11-18）」，要点：

- **前端流读取**：`frontend/src/api/chat.ts` 正常读完路径不再调用 `reader.cancel()`（改为 `releaseLock()`），仅在异常 / 中止路径 cancel；`deploy/nginx/default.conf` 为 `/api/chat/` 关闭代理缓冲。
- **确认交互**：`ChatView.vue` / `KnowledgeView.vue` 移除原生 `window.confirm`，改为页面内非阻塞确认条；全前端已无 `window.confirm` 调用。
- **复核结果**：前端 `npm.cmd run build`（含 `vue-tsc -b`）exit 0；浏览器复测删除活跃/非活跃会话、知识库删除均无卡死、无新增控制台错误、无红色横幅；后端 `pytest -q` 90 passed（后端零改动）。

上述修复不改变 12 条 AC 的达成结论，整体结论仍为 **PASS**。
