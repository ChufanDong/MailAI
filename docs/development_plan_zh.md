# 开发计划（中文版）

## 范围与原则

- 保持 `ai_worker.py` 仅承担编排职责；业务逻辑放在 `app/services/*`。
- 严格执行文档中的“仅显式用户动作可触发状态变更”规则。
- 以可确定、可复现的服务端行为优先，不依赖模型主观推断。
- 按阶段交付，每阶段都包含可度量的验收检查。

## Phase 1 — 稳定化

### 目标

- 降低回归风险，让行为可审计、可预测。
- 消除隐藏状态变更与重复变更路径。

### 实施计划

- 增加面向关键工作流的服务层测试：
  - `app/services/read_state_service.py`
  - `app/services/brief_params_service.py`
  - `app/services/brief_service.py`
  - `app/services/chat_tools_service.py`
- 为已读/未读变更引入审计日志：
  - 在 DB 层增加审计持久化（`app/db.py` 新表 + helper）
  - 从单一变更入口写入日志（`read_state_service` / IMAP sync wrapper）
  - 审计字段包含 actor/source（dashboard 单个/批量、chat tool）、目标 id、变更前后状态、时间戳、结果/错误。
- 完成变更路径中心化：
  - 校验所有路由/工具的变更路径统一走 mutation service。
  - 移除 mutation service 之外对 `imap_seen` 的直接写入。
- 拆分前端脚本，降低耦合：
  - 从 `static/index.html` 提取到 `static/js/` 模块（inbox、brief、chat、config、api-client）。
  - 保持现有 DOM ID 与 API 合同不变，避免 UX/API 回归。

### 验收

- precedence/mutation/tool-guard 的单元测试通过。
- 每次已读/未读成功/失败尝试都写入审计记录。
- summarize/brief/fulltext fetch 路径不会产生 mutation 审计记录。
- 前端功能一致性人工冒烟通过：fetch、list、select-all、read/unread、brief、chat。

## Phase 2 — 动作提取

### 目标

- 将邮件内容转化为可复用的结构化动作对象。

### 实施计划

- 定义标准动作 schema 与版本机制（文档 + 服务模型）：
  - 包含任务、截止时间、事件、负责人、来源邮件 id、置信度、紧急度等字段。
- 增加提取流水线服务（新建 `app/services/action_extraction_service.py`）：
  - 截止时间提取
  - 任务提取
  - 紧急度评分
  - 可确定性的后置校验/归一化
- 在 DB 中持久化动作数据（`app/db.py` 新表 + 索引）。
- 在 `app/main.py` 暴露动作 API：
  - 动作列表/筛选
  - upsert/acknowledge
  - 与源邮件关联
- 强化 AI 工作流中的 prompt 与解析器：
  - 严格 JSON schema 校验 + fallback 错误载荷。

### 验收

- 代表性样本可稳定产出结构化动作。
- 提取结果无需人工清洗即可被机器消费。
- 可确定性校验对不合法输出给出明确拒绝原因。

## Phase 3 — 工作流智能

### 目标

- 从被动摘要升级为有优先级的决策支持。

### 实施计划

- 增加智能服务：
  - 冲突检测（截止时间重叠 / 资源冲突）
  - 逾期检测（时区安全）
  - 优先级排序（规则 + 评分混合）
  - 推荐引擎（next-best actions）
- 增加优先级洞察相关 dashboard / endpoint。
- 在数据变化时引入定时重算或触发式刷新机制。

### 验收

- 关键动作可被自动识别并以可解释因素排序。
- 逾期/冲突推荐在同一数据快照上可复现。

## 跨阶段质量门禁

- 每阶段保持文档同步：`docs/rules.md`、`docs/architecture.md`、`docs/workflows.md`、`docs/api_contracts.md`、`docs/decisions.md`。
- 在 CI 中加入回归检查清单：
  - mutation safety
  - precedence consistency
  - tool validation behavior

```mermaid
flowchart TD
  phase1[Phase1_Stabilization] --> phase2[Phase2_ActionExtraction]
  phase2 --> phase3[Phase3_WorkflowIntelligence]
  phase1 --> qg[QualityGates]
  phase2 --> qg
  phase3 --> qg
  qg --> outcome[Predictable_Auditable_ActionSystem]
```
