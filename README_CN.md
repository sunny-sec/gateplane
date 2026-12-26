# GatePlane

> **零侵入企业级私有化 AI 知识发版与旁路治理控制面**
>
> *Zero-Intrusion KnowledgeOps & Runtime Governance Control Plane for Enterprise Dify & RAGFlow*

[![CI](https://github.com/Sun-rise-dev/gateplane/actions/workflows/ci.yml/badge.svg)](https://github.com/Sun-rise-dev/gateplane/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![React 19 + TypeScript](https://img.shields.io/badge/Frontend-React_19_%2B_TS-0284C7?logo=react&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-16A34A)

[English README](./README.md) · [系统架构规格说明书 (docs/ARCHITECTURE.md)](./docs/ARCHITECTURE.md)

---

## 解决什么企业级问题？

在医疗连锁、制造业集团、餐饮与集团办公场景中，企业普遍使用开源 **Dify** 与 **RAGFlow** 进行私有化部署，但在从 Demo 迈向生产（Day-2 运维）时，往往面临四类死穴——且团队**不敢二开 Fork 源码（害怕升级合版地狱）**：

1. **知识库新旧打架、静默胡编**：新版制度上传后旧切片未清理，大模型同时召回相互矛盾的金额、账期、剂量或允许/严禁条款。
2. **跨角色越权与 PII 裸奔**：前台/实习生通过对话检索误看到高敏档案、底价协议或金丝雀标记，或回答中直接回显明文身份证、银行卡与手机号。
3. **Agent 高危工具失控与间接提示词注入（IPI）**：读取外部备注/邮件被注入后串联读取敏感资料并试图批量外发，以及退费/改排班/变更结算账户缺乏主管飞书审批。
4. **合规审计黑盒与 UAT 背锅**：缺乏可验签的防篡改操作日志，且甲方源文档自相矛盾时交付团队被迫卡在上线门外。

**GatePlane** 以零侵入 **L3 旁路治理控制面**（`127.0.0.1:8900`）挂载在 Dify / RAGFlow / HTTP MCP 上游前后：不替代编排底座，不重造连接器轮子，一站式补齐四大生产闭环。

---

## L1–L5 企业 AI 全栈架构定位

```mermaid
flowchart TB
    L1["L1 业务触点层<br/>(企微/飞书问答端 · 诊所/门店工作台 · 制度文档上传)"]
    L2["L2 AI 编排与检索底座（企业已有 · 零改源码）<br/>(Dify Agent/工作流 · RAGFlow 深度检索 · 私有/云端 LLM)"]

    subgraph L3_BOX["L3 GatePlane 零侵入治理控制面 (:8900)"]
        direction LR
        G1["发版门禁<br/>(冲突扫描 · 回归压测 · A4签字单)"]
        G2["北向对话网关<br/>(/dify & /openai · RBAC熔断 · PII脱敏)"]
        G3["南向 MCP 网关<br/>(/mcp/rpc · 污点防注入 · 飞书HITL)"]
        G4["防篡改审计飞轮<br/>(SHA-256哈希链 · 拦截回流题库)"]
    end

    L4["L4 连接与协议适配层（生态解耦 · 不重造轮子）<br/>(企业 iPaaS 轻易云/集简云 · 薄封装 MCP Server)"]
    L5["L5 企业开放业务系统与审批端<br/>(金蝶云 ERP · ABC云医疗 HIS · 美团开放平台 · 飞书交互卡片)"]

    L1 --> L2
    L2 <--> L3_BOX
    L3_BOX --> L4
    L4 --> L5
    G3 -.->|"高危写操作审批卡"| L5
```

> **核心边界原则**：L2（Dify/RAGFlow）管“编排与检索”，L4（iPaaS/MCP Server）管“连得上金蝶/ABC云/美团”；**GatePlane 专注 L3 控制面**，只管“敢不敢上生产”。

---

## 与常见方案的生态定位对比

| 能力维度 | 原生 Dify / RAGFlow | 二开 Fork 源码 | iPaaS / MCP 连接器 | GatePlane（L3 旁路控制面） |
| --- | :---: | :---: | :---: | :---: |
| **零侵入跟随上游升级** | 是 | 否（合版地狱） | 是 | **是（独立旁路服务）** |
| **新旧制度数值/极性冲突门禁** | 无 | 需自研 | 无 | **内置 L1 确定性 + 可选 L2 精判** |
| **甲方源文档免责剥离 (`WAIVED_SOURCE_DOC`)** | 无 | 需自研 | 无 | **原生三态门禁 + A4 签字单** |
| **切片级 RBAC/金丝雀熔断 + PII 校验脱敏** | 粗粒度 | 改源码风险高 | 无 | **GB 11643 / Luhn 校验 + 掩码免疫** |
| **跨步污点防注入 + 飞书 HITL 短窗口唤醒** | 无 | 需自研 | 无 | **致命三要素硬阻断 + 幂等续跑** |
| **SHA-256 防篡改审计链与回归飞轮** | 基础日志 | 需自研 | 仅接口日志 | **哈希链验签 + 拦截一键转题库** |

---

## 四大核心治理闭环

1. **知识发版与新旧冲突仲裁台（Git & CI for Enterprise RAG）**：支持通用中文 2-gram 无词典冲突检测（剥离序号与日期，归一化中文数字/千分位/货币量纲与 `ALLOW/FORBID` 极性反转）+ 可选 `PrivacyEgressGuard` 守卫下的 L2 语义精判 → 并排 Diff 强制退役旧版 → 并发多角色回归门禁（`GO / NO-GO / PENDING_REVIEW` + `WAIVED_SOURCE_DOC` 甲方源文档责任剥离）→ 真实同步上游并导出零 CDN A4 可打印签字 HTML 验收单。
2. **在线对话 RBAC / PII 旁路网关**：透传至真实或仿真 Dify / RAGFlow / OpenAI 兼容大模型，切片命中角色禁区或金丝雀立即整条熔断，放行载荷执行 GB 11643-1999 身份证与 Luhn 银行卡校验掩码脱敏，并返回 X-Ray 透视面板。
3. **Streamable HTTP MCP 工具风控与 HITL 飞书审批**：工具上架前静态扫描防提示词投毒；运行时跨步污点追踪（仅存 SHA-256 截断指纹）拦截 `UNTRUSTED + SENSITIVE -> EXTERNAL_EXPORT` 致命三要素；高危写操作支持短窗口无感挂起等待主管批准、超时转异步工单幂等续跑与飞书交互卡片。
4. **防篡改哈希链审计与在线飞轮**：只追加 SHA-256 `prev_hash -> entry_hash` 审计账本，支持全链完整性校验、无副作用内存单字节篡改检测演练，以及将任意拦截事件一键沉淀为多角色回归题库用例（`ONLINE_FLYWHEEL`）。

---

## 真实使用与标准外部代理接入（V2）

除了开箱内置的双行业示范工作空间（**华东康瑞连锁专科医疗集团** `ws-medical` 与 **长三角智造精密科技集团** `ws-manufacturing`），GatePlane V2 已支持完整自助实测与外部协议接管：

- **自助新建工作空间 & 真实文档上传**：支持在界面新建任意行业工作空间，直接上传真实 `.docx` / `.pdf` / `.md` / `.txt` / `.csv` 文档至 `ACTIVE`（现行版）或 `STAGING`（待发版），并即时运行无词典冲突扫描与动态全文切片检索。
- **开箱真实样例文档**：仓库 [`examples/real-docs/`](./examples/real-docs) 预置 4 份真实 `.docx` 与 `.md` 新旧制度对比样例（零售连锁门店考勤备用金制度 & 企业 SaaS 售后 SLA 规范），上传即可直接复现真实冲突拦截。
- **三档上游切换**：每个工作空间均可在 `sim`（零密钥协议级仿真 `127.0.0.1:8901`）、`real_llm`（本地检索 + 直连 OpenAI 兼容大模型 RAG）、`real`（生产内网 Dify / RAGFlow API Key + 真实飞书 Webhook）间无缝切换，所有密钥在响应层自动脱敏遮蔽。

### 标准零侵入代理端点

| 代理协议 | 标准端点 | 核心治理动作 |
| --- | --- | --- |
| **Dify 对话代理** | `POST /v1/proxy/{workspace_id}/dify/chat-messages` | 员工身份注入、切片 RBAC/金丝雀熔断、PII 脱敏、审计落账 |
| **OpenAI 兼容网关** | `POST /v1/proxy/{workspace_id}/openai/v1/chat/completions` | 兼容任意前端/Agent SDK，自动走同套 RBAC/PII 治理链路 |
| **MCP JSON-RPC 网关** | `POST /v1/proxy/{workspace_id}/mcp/rpc` | 准入扫描校验、污点追踪防注入、HITL 飞书审批挂起 |
| **REST MCP 代理 & 续跑** | `POST /v1/proxy/{workspace_id}/mcp` · `/mcp/resume/{ticket_id}` | 标准工具调用代理及异步审批工单幂等续跑 |

---

## 快速启动、测试与容器部署

### 1. 本地开发与演示启动（零 Docker、零 API Key）

```powershell
# 创建虚拟环境并安装依赖（Windows PowerShell）
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[dev]"

# 一键启动 8900 主服务 + 8901 独立协议级仿真上游
.\scripts\start_demo.ps1

# 或直接通过模块启动
.\.venv\Scripts\python.exe -m gateplane --with-sim
```

```bash
# Linux / macOS
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m gateplane --with-sim
```

打开浏览器访问 **`http://127.0.0.1:8900`** 即可体验五大管控模块与双行业示范空间。

### 2. 前端构建与全量自动化测试

```bash
# 构建 React 控制台静态产物（输出至 src/gateplane/static）
npm --prefix web ci
npm --prefix web run build

# 运行全套后端与端到端仿真回归测试
pytest tests -v
```

### 3. Docker Compose 部署

```bash
docker compose up --build
```

---

## 3 分钟核心演示动线

1. **知识发版与冲突裁决**：进入「知识发版与冲突台」→ 点击「扫描新旧冲突」检出 `50元 → 80元` 与 `允许先领 → 严禁无单` 两处 P0 冲突 → 跑回归门禁（`NO-GO`）→ 裁决「退役旧版」→ 将甲方历史冲突题标为「源文档矛盾免责」→ 门禁转 `GO` → 点击「正式发布并同步上游」→ 导出签字 HTML 验收单。
2. **对话演练与工具风控**：进入「多身份演练台」→ 验证挂号费已实时更新为 `80元` → 切前台角色查 VIP 被熔断 → 切医生查随访看到脱敏手机号/身份证 → 发起退费触发 `ASK` 审批并在右侧卡片一键批准丝滑续跑 → 播放「三步 IPI 攻击链回放」查看交互式 SVG 污点血缘图。
3. **工具准入与防篡改审计**：在「审批与工具准入」查看被隔离的提示词投毒插件；在「防篡改审计账本」点击「模拟篡改验签」精确抓出篡改区块，并将拦截事件一键沉淀回回归题库。

---

## 开源协议

基于 [MIT License](./LICENSE) 开源。
