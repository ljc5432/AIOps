# Stage 7：智能对话问答 - Product Requirements Document

## Overview
- **Summary**: 新增独立的「智能对话」页面。用户以自然语言提问，系统基于知识库（M5）语义检索相关片段，由 LLM（M6 客户端复用）生成回答并展示引用来源；支持流式（打字机）输出、多轮上下文、会话持久化与历史回看。
- **Purpose**: 将现有知识库从「导入 / 检索」升级为「可对话问答」，降低使用者获取运维与故障知识的门槛；坚持不伪造证据，回答可追溯到知识库来源片段。
- **Target Users**: 平台使用者（运维 / 开发），需要查询已入库的故障知识、运行手册、处置经验等内容。

## Goals
- G1：用户可在独立对话页发起自然语言提问，获得基于知识库的回答。
- G2：回答流式输出（打字机效果），等待期间有即时反馈。
- G3：回答附带引用来源（知识库片段 + 文档来源 + 分数），可展开查看，回答可追溯。
- G4：支持多轮对话，同一提问链路上下文连续。
- G5：会话与消息持久化，刷新 / 重进不丢失，可回看与切换历史会话。
- G6：无 LLM API key 时降级为 Mock，保证端到端流程可跑通（含离线测试）。

## Non-Goals
- 不做工具调用 / 查询平台运行时数据（检测结果、拓扑、指标、诊断报告等）——首期为纯 RAG 问答。
- 不做多 Agent 自主协作（沿用蓝图「首期不建设复杂多 Agent」约束）。
- 不做语音 / 图片输入，仅文本问答。
- 不做用户鉴权与多租户隔离（沿用平台现状）。
- 不做对话内容的长期向量记忆（memory），仅会话内上下文。
- 不修改 M1–M6 现有表结构与检测 / 关联 / 诊断核心业务逻辑。

## Background & Context
- 后端已有可复用 LLM 客户端：`get_llm()` 返回 `LLMClient`，当前仅 `complete(prompt, system) -> str` 同步接口，无流式入口；无 `llm_api_key` 时降级为确定性 `MockLLM`（[llm.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py) L14-16、L65-84）。本期需扩展流式能力。
- 知识库检索可直接复用：`get_knowledge_store`（`VectorStore.search(qvec, top_k)`）与 `get_knowledge_embedder`（`embedder.embed([q])`），返回 `SearchHit(text, score, doc_id, source, chunk_index)`，已有内存与 Qdrant 两种实现（[store.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/store.py) L56-79、L128-150）；现有只读端点 `GET /api/knowledge/search`（[knowledge.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/knowledge.py) L122-149）。
- LLM 配置集中在 [config.py](file:///d:/code/medium/AIOps/backend/aiops_platform/config.py) L56-63：`llm_base_url / llm_api_key / llm_model(deepseek-chat) / llm_temperature(0.2) / llm_timeout / llm_max_retries`。
- 前端现状：[router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts) 注册 10 条路由，无 chat；API 经 [client.ts](file:///d:/code/medium/AIOps/frontend/src/api/client.ts) 的 `http<T>` 统一封装；全局 [style.css](file:///d:/code/medium/AIOps/frontend/src/style.css) 提供 `.panel / .tbl / .kv / .badge-* / .mono / .muted` 等可复用类。
- 蓝图划分为 Stage 0–5，无对话阶段；[2-1 总体技术架构](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-1总体技术架构与技术选型.md) L123-137 明确首期不建设复杂多 Agent 自主协作。本 Stage 7 为蓝图外的增量功能。
- 沿用全项目硬约束：不伪造证据；测试离线（pytest `task_always_eager` + 内存 sqlite + MockLLM / 内存 VectorStore）；PowerShell 5 用 `;` 不用 `&&`、`npm.cmd` 不用 `npm.ps1`。

## Functional Requirements
- **FR-1 会话管理**：后端提供创建会话、发送消息、列出会话、获取会话消息、删除会话的能力。
- **FR-2 RAG 回答**：收到用户消息后，对 query 做 embedding，检索知识库 top-k 片段，构造含片段与「仅基于证据、不得编造」约束的 prompt，调用 LLM 生成回答。
- **FR-3 流式输出**：回答以 SSE 流式返回前端；LLM 无 key 降级 Mock 时也能模拟流式（分块返回固定文本）。
- **FR-4 引用来源**：每次回答关联本次检索命中的片段（text / score / doc_id / source），前端可展开查看原文片段。
- **FR-5 多轮上下文**：同一会话内，后续提问携带该会话最近若干轮历史消息作为 LLM 上下文，保持连续。
- **FR-6 会话持久化**：会话与消息存入数据库（新增表，不改现有表），刷新 / 重进可恢复历史。
- **FR-7 不伪造约束**：LLM 仅基于检索片段回答；无相关命中时明确告知「知识库中未找到相关内容」，不得编造实体、指标值或日志。
- **FR-8 前端独立对话页**：新增 `/chat` 路由与导航入口；包含会话列表侧栏、消息区（用户 / 助手气泡）、输入框、流式打字机渲染、引用来源展开、新建 / 切换 / 删除会话。
- **FR-9 前端状态反馈**：无会话时引导新建；发送中禁用输入并显示加载态；流式中断或请求错误有明确提示。
- **FR-10 风格一致**：复用全局样式与组件模式，不引入新的 UI 框架。

## Non-Functional Requirements
- **NFR-1 可测试**：LLM 与检索均可注入（MockLLM / 内存 VectorStore），pytest 覆盖会话 CRUD、RAG 回答、流式分块、不伪造断言、多轮上下文，离线全绿。
- **NFR-2 性能**：单次问答首 token 延迟可接受；流式分块及时推送，前端无明显卡顿。
- **NFR-3 健壮性**：LLM / 检索失败返回明确错误而非吞异常；SSE 连接中断前端可提示并允许重试。
- **NFR-4 安全**：不向前端暴露 API key；用户输入仅作为数据传入 prompt，system prompt 明确「只基于给定证据回答」。
- **NFR-5 兼容**：不修改现有表结构与核心逻辑；新增持久化表通过模型创建 / 迁移纳入现有数据库初始化流程。

## Constraints
- **Technical**：复用 FastAPI + SQLAlchemy + 现有 LLMClient / Embedder / VectorStore；流式采用 SSE（`StreamingResponse`，`text/event-stream`）；前端复用 Vue 3 与现有 `http` 封装，流式用 `fetch` + `ReadableStream` 解析 SSE。
- **Business**：不伪造证据——回答必须可追溯到知识库片段；首期纯 RAG，不做工具调用。
- **Dependencies**：依赖 M5 知识库（需已导入文档才有内容可答）与 M6 LLM 客户端。
- 沿用全项目硬约束：不改 M1–M6 表结构；测试离线。

## Assumptions
- 知识库已导入至少一份文档（否则回答「未找到相关内容」）。
- LLM 配置可用（DeepSeek）；无 key 时 Mock 降级保证流程可跑通。
- 目标浏览器支持 `fetch` + `ReadableStream`（现代浏览器均支持）。

## Acceptance Criteria

### AC-1: 创建会话
- **Type**: `rule`
- **Given**: 后端服务运行
- **When**: 调用创建会话接口
- **Then**: 返回会话 id 与创建时间等元信息
- **Pass Condition**: 接口 200 且响应含非空会话 id
- **Evidence**: pytest 用例断言 + 浏览器走查

### AC-2: 流式回答
- **Type**: `rule`
- **Given**: 存在一个会话且知识库有相关文档
- **When**: 向该会话发送一条消息
- **Then**: 后端以 SSE 流式返回助手回答，前端逐字（分块）渲染
- **Pass Condition**: 前端在回答完成前可见逐步增长的文本，最终文本完整
- **Evidence**: pytest 断言流式分块 + 浏览器走查截图

### AC-3: 引用来源展示
- **Type**: `rule`
- **Given**: 一次问答命中了知识库片段
- **When**: 回答完成
- **Then**: 前端展示本次检索命中的来源片段（text / score / source），可展开查看
- **Pass Condition**: 回答区下方出现引用列表，至少含片段文本与来源
- **Evidence**: 浏览器走查 + pytest 断言回答关联检索 hits

### AC-4: 不伪造 / 无命中兜底
- **Type**: `rule`
- **Given**: 知识库为空或检索无相关命中
- **When**: 发送任意提问
- **Then**: 回答明确告知知识库未找到相关内容，且不出现编造的实体 / 指标值
- **Pass Condition**: 离线测试断言回答含兜底文案且不含虚构数据；Mock 下 prompt 不含注入的假事实
- **Evidence**: pytest 用例断言

### AC-5: 多轮上下文
- **Type**: `rule`
- **Given**: 同一会话已进行至少一轮问答
- **When**: 发送第二条消息（指代上一轮，如「它的原因是什么」）
- **Then**: 后端构造的 LLM prompt 包含上一轮的用户与助手消息
- **Pass Condition**: 离线 Mock 断言传入 LLM 的消息列表含历史轮次
- **Evidence**: pytest 用例断言 prompt 上下文

### AC-6: 会话持久化
- **Type**: `rule`
- **Given**: 已创建会话并发送过消息
- **When**: 刷新页面或重启后端进程后重新进入
- **Then**: 会话与历史消息仍可列出与查看
- **Pass Condition**: 列出会话接口返回该会话，获取消息接口返回历史消息
- **Evidence**: pytest 用例（进程内新建库后再查询）+ 浏览器走查刷新

### AC-7: 会话列表与删除
- **Type**: `rule`
- **Given**: 存在多个会话
- **When**: 列出、切换、删除会话
- **Then**: 列表正常展示；切换后消息区更新；删除后会话及其消息不再出现
- **Pass Condition**: 删除后列表与消息查询均不含该会话
- **Evidence**: pytest 用例断言级联删除 + 浏览器走查

### AC-8: Mock 降级全流程
- **Type**: `rule`
- **Given**: 未配置 `llm_api_key`（MockLLM）
- **When**: 新建会话并发送消息
- **Then**: 端到端流程可跑通，流式返回固定文本并附带引用，不报错
- **Pass Condition**: SSE 流完整结束且前端显示回答与引用
- **Evidence**: pytest 全量在无 key 配置下通过 + 浏览器走查（开发环境无 key 时）

### AC-9: 前端对话页渲染与主链路
- **Type**: `rule`
- **Given**: 前端已构建部署
- **When**: 进入 `/chat` 并新建会话发送一条消息
- **Then**: 页面渲染非空白；消息区出现用户气泡与助手流式回答；引用来源可见
- **Pass Condition**: 浏览器中观察到完整链路无控制台应用级报错
- **Evidence**: 浏览器走查截图

### AC-10: 前端历史保留与会话管理
- **Type**: `rule`
- **Given**: 已有历史会话
- **When**: 刷新页面后进入 `/chat`
- **Then**: 侧栏列出历史会话，点击可回看消息；删除后消失
- **Pass Condition**: 刷新后历史仍在，切换 / 删除行为正确
- **Evidence**: 浏览器走查

### AC-11: 对话体验质量
- **Type**: `rubric`
- **Dimension**: 对话交互体验（流式流畅度、引用可追溯性、错误反馈及时性）
- **Scale**: 1-5
- **Anchors**: 1 = 无流式或引用缺失，错误无提示；3 = 有流式但卡顿，引用可看但不易定位；5 = 流式顺滑、引用可一键展开定位原文、错误有清晰提示与重试
- **Pass Threshold**: >= 4
- **Evidence**: 浏览器走查主观评估 + 截图

### AC-12: 风格一致性
- **Type**: `rubric`
- **Dimension**: 与现有 10 页的视觉 / 交互风格一致性
- **Scale**: 1-5
- **Anchors**: 1 = 引入新 UI 框架或完全独立样式，视觉割裂；3 = 复用部分样式但布局 / 间距不统一；5 = 完全复用全局 `.panel / .kv / .badge` 等类，布局配色与现有页一致
- **Pass Threshold**: >= 4
- **Evidence**: 浏览器走查 10 页 + 对话页截图对比

## Open Questions（待确认，已给出推荐默认值）
- [ ] **Q1 能力范围**：首期确认为「纯 RAG 问答」（不做工具调用 / 不查平台运行时数据）？**推荐：是**。
- [ ] **Q2 页面形态**：确认为独立 `/chat` 页 + 导航入口（M8 扩为 10 页）？**推荐：是**。
- [ ] **Q3 流式输出**：本期做 SSE 流式（打字机）？**推荐：是**。
- [ ] **Q4 会话持久化**：新增会话 / 消息表持久化（不改现有表）？**推荐：是**。
- [ ] **Q5 多轮上下文窗口**：携带最近几轮历史？**推荐：最近 6 轮**（或按 token 截断，待 Plan 定）。
- [ ] **Q6 检索 top_k**：默认检索片段数？**推荐：5**（与现有 `/api/knowledge/search` 默认一致）。
- [ ] **Q7 页面上下文感知**：是否需要让对话能引用用户当前正在看的诊断报告 / 检测结果等页面上下文？**推荐：首期不做**，纯独立对话。
