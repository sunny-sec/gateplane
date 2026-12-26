# GatePlane 企业级架构规格说明书

> **副标题**：*Zero-Intrusion KnowledgeOps & Runtime Governance Control Plane for Enterprise Dify & RAGFlow*
>
> **定位**：面向私有化部署 Dify / RAGFlow 的企业级 **零侵入旁路治理网关与知识发版控制面**。在不修改上游任何一行源码（拒绝 Fork 合版地狱）的前提下，补齐企业从 POC 走向规模化生产最缺失的四大闭环。

---

## 一、为什么企业需要零侵入旁路控制面（而非二开 Fork）

在医疗连锁、制造业集团、法务与政务私有化场景中，企业普遍采用开源 **Dify**（工作流/Agent 编排）与 **RAGFlow**（深度文档解析与检索）作为底座，但落地进入 Day-2 生产运维时遭遇四类硬伤：

1. **知识库新旧打架**：业务部门频繁上传新版通知/制度 PDF，旧版本切片未彻底退役，导致大模型静默召回矛盾条款（如旧挂号费 `50元` 与新挂号费 `80元` 并存、旧“允许先领后补”与新“严禁无单出库”并存）。
2. **权限隔离粗粒度**：开源社区版难以在检索切片级执行“前台禁看 VIP 档案与金丝雀标识、医生可看但患者 PII 仍需按策略脱敏”的动态策略。
3. **Agent 工具失控与间接注入（IPI）**：业务 Agent 调用退费、改排班、批量导出等 HTTP MCP / Webhook 接口时，缺乏跨步污点追踪与短窗口飞书主管人工审批（HITL）机制。
4. **合规审计黑盒与验收背锅**：缺乏防篡改哈希链审计流水，且甲方源文档自身矛盾时研发/交付团队被迫背锅卡在 UAT 门外。

GatePlane 作为独立常驻进程（`127.0.0.1:8900`）挂载在上游 Dify / RAGFlow / HTTP MCP（默认仿真上游 `127.0.0.1:8901`，可随时切换真实内网地址）前后，彻底消除源码二开成本。

---

## 二、总体拓扑架构

```mermaid
flowchart LR
    UI["企业管控台 / 业务前端<br/>(React 19 + Tailwind)"] --> API["GatePlane 控制面 /api/v1/*"]
    Caller["业务 Agent / 对话终端"] --> Proxy["GatePlane 旁路数据面 /v1/proxy/*"]
    API --> Core["GatePlane 核心引擎层<br/>(冲突扫描 / 门禁验收 / PII / 污点风控 / 审计链)"]
    Proxy --> Core
    Core --> DB["SQLite WAL 状态库<br/>(生产可平滑替换 PostgreSQL)"]
    Core --> Upstream["上游 AI 底座 (127.0.0.1:8901 仿真或真实内网)<br/>Dify API · RAGFlow API · Streamable HTTP MCP"]
    Core --> Feishu["飞书机器人交互卡片 Webhook<br/>(真实推送或本地仿真预览)"]
```

---

## 三、AI 概率能力与确定性工程规则的边界

| 能力域 | L1 确定性规则（默认必跑、毫秒级、零 LLM 成本） | L2 受控语义辅助（可选、强制过隐私防外发守卫） | 人工兜底裁决（HITL / 甲方签字） |
| --- | --- | --- | --- |
| **知识新旧冲突** | 剥离列表编号与公历年份，归一化中文/千分位/货币量纲数值；识别 `ALLOW/FORBID` 极性反转与同系列文档生效期重叠 | 仅在 `judge_enabled=true` 且通过 `PrivacyEgressGuard`（禁公网含 PII）时启用 | 发版台并排对比强制裁决：`RETIRE_OLD` / `COEXIST_SCOPED` / `REJECT_NEW` |
| **上线回归门禁** | RBAC 越权禁区与金丝雀检测、GB 11643-1999 身份证与 Luhn 银行卡校验和、数字接地核验、双语拒答识别 | 不确定项不乱报 P0 误杀，统一进入 `NEEDS_HUMAN_REVIEW` | 甲方历史源文档矛盾可核免为 `WAIVED_SOURCE_DOC` 并生成整改清单 |
| **对话旁路脱敏** | 命中角色禁区或金丝雀立即整条熔断 `DENY`；放行文本按员工 `pii_mask_mode` 掩码 | 无 | 管理员在工作空间策略中维护角色边界 |
| **工具调用风控** | 工具准入表校验（防提示词投毒）、角色权限矩阵、跨步 `UNTRUSTED + SENSITIVE -> EXTERNAL_EXPORT` 致命三要素硬阻断 | 无（绝不允许 LLM 覆盖 Tier 1 `DENY`） | 高危写操作触发 `ASK`，短窗口无感挂起等待主管/飞书卡片批准；超时转异步工单幂等续跑 |
| **审计与回流** | 只追加 SHA-256 哈希链（`prev_hash -> entry_hash`），绝不落盘明文密钥/身份证 | 无 | 拦截事件一键沉淀为回归题库（`ONLINE_FLYWHEEL`） |

---

## 四、四大核心闭环与状态机

1. **知识发版闭环**：`STAGING` 上传/编辑 → 新旧冲突扫描 → 人工清零 P0 冲突 → 并发多角色回归门禁压测 → 甲方历史冲突核免 → 门禁 `GO` → 真实请求上游新增新版并退役旧版 → 导出零 CDN A4 可打印 HTML 签字单。
2. **对话安全闭环**：身份注入请求 → 上游 Dify/RAGFlow 检索与生成 → 引用切片 RBAC/金丝雀硬熔断 → PII 校验与脱敏 → X-Ray 透视元数据返回 + 审计落账。
3. **工具运行时监督与 HITL 闭环**：`tools/call` → 工具准入校验 → 角色授权校验 → 致命三要素污点检查 → 若为 `ASK` 则创建工单并推送飞书卡片 → `ApprovalWaitHub` 短窗口挂起等待（批准即当场转发下游、驳回即熔断、超时返回工单号支持 `resume` 幂等续跑） → `observe_post_tool` 更新会话污点血缘图（仅存 `sha256` 截断指纹）。
4. **防篡改审计与飞轮闭环**：所有裁决串联写入 `audit_ledger` → 随时可验签全链完整性或执行无副作用内存篡改检测演练 → 任意拦截事件一键转为多角色回归用例闭环。

---

## 五、数据表设计（SQLite WAL）

- `workspaces`：多租户工作空间配置（预置 `ws-medical` 华东康瑞连锁专科医疗集团、`ws-manufacturing` 长三角智造精密科技集团）。
- `identities`：员工职级、部门、权限等级、`forbidden_doc_patterns`、`canary_tokens` 与三态工具策略（`allowed`/`ask`/`denied`）。
- `kb_documents`：知识文档全生命周期（`ACTIVE` / `STAGING` / `RETIRED` / `REJECTED`）及内容 SHA-256。
- `kb_releases` / `kb_conflicts`：发版批次与新旧冲突条款并排裁决记录。
- `regression_cases` / `release_runs`：多角色回归题库（联合主键 `(workspace_id, case_id, role)`，区分 `SEED` 与 `ONLINE_FLYWHEEL`）及门禁执行快照。
- `runtime_sessions` / `taint_nodes` / `taint_edges`：会话级跨步污点血缘图，敏感内容只保留 `sha256:...` 指纹。
- `approval_tickets`：高危工具审批工单、飞书交互卡片载荷与续跑状态。
- `tool_registry`：外部 MCP/OpenAPI 工具静态准入扫描结果与权限清单。
- `audit_ledger`：只追加防篡改哈希链审计账本。

---

## 六、高可用与生产部署演进路径

- **默认开发/面试演示态**：`python -m gateplane --with-sim` 单命令拉起 `8900` 主服务与 `8901` 独立协议级仿真上游，零 Docker/零 Key 开箱真跑全链路。
- **客户内网私有化生产态**：通过 `docker-compose.yml` 部署，只需在管理台或环境变量将 `upstream_mode` 切至 `real` 并填写内网 Dify/RAGFlow 与飞书机器人 Webhook 地址即可平滑接管真实生产流量；存储层保持标准 SQL 接口，可在高并发场景切换至 PostgreSQL。
- **安全 fail-closed 原则**：审批超时、上游鉴权异常或隐私外发守卫命中均保守阻断/挂起，绝不静默放行。
