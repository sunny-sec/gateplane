# GatePlane

> **Zero-Intrusion KnowledgeOps & Runtime Governance Control Plane for Enterprise Dify & RAGFlow**

[![CI](https://github.com/Sun-rise-dev/gateplane/actions/workflows/ci.yml/badge.svg)](https://github.com/Sun-rise-dev/gateplane/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![React 19 + TypeScript](https://img.shields.io/badge/Frontend-React_19_%2B_TS-0284C7?logo=react&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-16A34A)

[中文文档 (README_CN.md)](./README_CN.md) · [Architecture Spec (docs/ARCHITECTURE.md)](./docs/ARCHITECTURE.md)

---

## Why GatePlane?

Enterprises running self-hosted **Dify** and **RAGFlow** hesitate to fork upstream source code due to painful upgrade merges, yet face four critical Day-2 production failures:

1. **Conflicting Knowledge Base Versions**: Updated policy PDFs coexist with stale vector chunks, causing silent numeric or policy hallucinations.
2. **Coarse-Grained RBAC & PII Leakage**: Frontline staff retrieve confidential records or canary tokens; answers leak unmasked national IDs, bank cards, or phone numbers.
3. **Unchecked Agent Tool Calls & Indirect Prompt Injection (IPI)**: Agents ingest untrusted external notes/emails, access sensitive records, and attempt data exfiltration—or trigger refunds/account updates without supervisor approval.
4. **Black-Box Auditing & Unclear Acceptance Ownership**: Lack of tamper-evident audit chains and inability to separate client source-document conflicts from engineering defects during UAT.

GatePlane operates strictly at **L3** (`127.0.0.1:8900`) as a zero-intrusion sidecar control plane—without replacing your L2 orchestration stack or reinventing L4 SaaS connector plumbing.

---

## L1–L5 Enterprise AI Stack Positioning

```mermaid
flowchart TB
    L1["L1 Business Entry<br/>(IM Chat with Identity · Clinic/Store Workbench · Policy Upload)"]
    L2["L2 AI Orchestration & RAG Base (Zero Source Edits)<br/>(Dify Agent/Workflow · RAGFlow Retrieval · Private/Cloud LLM)"]

    subgraph L3_BOX["L3 GatePlane Zero-Intrusion Control Plane (:8900)"]
        direction LR
        G1["Release Gate<br/>(Conflict Scan · Regression · HTML Sign-Off)"]
        G2["Northbound Chat Proxy<br/>(/dify & /openai · RBAC · PII Masking)"]
        G3["Southbound MCP Gateway<br/>(/mcp/rpc · Taint Tracking · Feishu HITL)"]
        G4["Audit Chain & Flywheel<br/>(SHA-256 Ledger · Case Promotion)"]
    end

    L4["L4 Connectivity & Protocol Adapters (Decoupled)<br/>(Enterprise iPaaS · Thin MCP Server Wrappers)"]
    L5["L5 Open Enterprise Systems & Approval Endpoints<br/>(ERP · Healthcare HIS · Catering OpenAPI · Feishu Cards)"]

    L1 --> L2
    L2 <--> L3_BOX
    L3_BOX --> L4
    L4 --> L5
    G3 -.->|"High-Risk Approval Card"| L5
```

> **Boundary Principle**: L2 (Dify/RAGFlow) handles orchestration & retrieval; L4 (iPaaS/MCP servers) handles vendor-specific OAuth/signature adapters; **GatePlane owns L3** to govern whether AI is safe to run in production.

---

## Comparison Across Approaches

| Capability | Vanilla Dify / RAGFlow | Upstream Source Fork | iPaaS / MCP Connector | GatePlane (L3 Sidecar) |
| --- | :---: | :---: | :---: | :---: |
| **Zero-intrusion upstream upgrades** | Yes | No (merge debt) | Yes | **Yes (standalone sidecar)** |
| **Old-vs-new numeric & polarity conflict gate** | No | Custom build | No | **L1 deterministic + optional L2 judge** |
| **Client source-doc waiver (`WAIVED_SOURCE_DOC`)** | No | Custom build | No | **Three-state gate + A4 HTML sign-off** |
| **Chunk-level RBAC/canary circuit breaker + PII** | Coarse | Fragile edits | No | **GB 11643 / Luhn checksum + mask immunity** |
| **Cross-step taint tracking + live HITL wake-up** | No | Custom build | No | **Lethal Trifecta block + idempotent resume** |
| **SHA-256 tamper-evident ledger & flywheel** | Basic logs | Custom build | API logs only | **Chain verification + one-click promotion** |

---

## Key Capabilities

- **Neuro-Symbolic Knowledge Conflict Detection & Release Gate**: Dictionary-free CJK 2-gram + unit-normalized numeric drift & allow/forbid polarity reversal detection, parallel side-by-side resolution, multi-role regression gate (`GO / NO-GO / PENDING_REVIEW`), client source-doc waiver (`WAIVED_SOURCE_DOC`), real upstream dataset sync/retirement, and zero-CDN printable HTML sign-off report.
- **Zero-Intrusion Chat Proxy**: Enforces chunk-level RBAC/canary circuit-breaking and deterministic PII redaction (GB 11643-1999 ID checksum, Luhn card checksum, masked-token immunity) with X-Ray telemetry.
- **HTTP MCP Runtime Oversight & Hybrid HITL Approvals**: Pre-onboarding static tool poisoning scan, cross-step taint lineage tracking (`UNTRUSTED + SENSITIVE -> EXTERNAL_EXPORT`), SHA-256 secret hashing, short-window live supervisor approval wake-up + async ticket idempotent resume + Feishu interactive cards.
- **SHA-256 Hash-Chain Audit Ledger & Regression Flywheel**: Append-only tamper-evident ledger with full-chain verification, non-destructive in-memory tamper simulation, and one-click promotion of blocked events into regression test cases (`ONLINE_FLYWHEEL`).

---

## V2 Real Usage & Standard Proxy Endpoints

Beyond the two pre-seeded enterprise workspaces (`ws-medical` Healthcare Chain & `ws-manufacturing` Precision Manufacturing), V2 supports self-service real-world evaluation and external integration:

- **Self-Service Workspaces & Document Upload**: Create custom workspaces and upload real `.docx`, `.pdf`, `.md`, `.txt`, or `.csv` files into `ACTIVE` or `STAGING` with instant generic conflict scanning and dynamic chunk retrieval.
- **Sample Real Docs**: Four sample `.docx` and `.md` policy files live in [`examples/real-docs/`](./examples/real-docs) (retail store attendance/petty cash policies & SaaS after-sales SLA revisions) for immediate conflict-gate testing.
- **Three Upstream Modes**: Switch each workspace seamlessly among `sim` (zero-key protocol simulator on `127.0.0.1:8901`), `real_llm` (local retrieval + direct OpenAI-compatible LLM RAG), and `real` (production Dify / RAGFlow API keys + Feishu webhook).

| Proxy Protocol | Standard Endpoint | Governance Enforced |
| --- | --- | --- |
| **Dify Chat Proxy** | `POST /v1/proxy/{workspace_id}/dify/chat-messages` | Identity injection, chunk RBAC/canary block, PII masking, audit |
| **OpenAI-Compatible Gateway** | `POST /v1/proxy/{workspace_id}/openai/v1/chat/completions` | Drop-in endpoint for SDKs/clients with identical RBAC/PII guard |
| **MCP JSON-RPC Gateway** | `POST /v1/proxy/{workspace_id}/mcp/rpc` | Onboarding scan check, taint blocking, live HITL Feishu approval |
| **REST MCP Proxy & Resume** | `POST /v1/proxy/{workspace_id}/mcp` · `/mcp/resume/{ticket_id}` | Tool call proxy and idempotent async ticket resume |

---

## Quick Start, Tests & Deployment

```powershell
# Windows PowerShell (zero Docker, zero API key)
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[dev]"
.\.venv\Scripts\python.exe -m gateplane --with-sim
```

```bash
# Linux / macOS
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m gateplane --with-sim
```

Visit **`http://127.0.0.1:8900`** to explore the five-module enterprise console.

```bash
# Build frontend static bundle into src/gateplane/static
npm --prefix web ci
npm --prefix web run build

# Run full pytest suite
pytest tests -v

# Deploy with Docker Compose
docker compose up --build
```

---

## License

Released under the [MIT License](./LICENSE).
