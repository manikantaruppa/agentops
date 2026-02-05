# AgentOps — Slack-Native Jira Orchestration with Governance

AgentOps turns Slack threads into actionable Jira tasks with governance, auditability, and human-in-the-loop approvals. It is designed for incident response and operations teams who live in Slack but need Jira accuracy and compliance.

See full flow details: `COMPLETE_FLOW.md`.

---

## Executive Summary

AgentOps is a production-grade GenAI orchestration system that turns Slack threads into governed Jira tasks. It combines LLM summarization with deterministic policy controls, human approvals, and real-time Jira automation to keep incident workflows auditable and compliant.

---

## Problem Statement

In many enterprises, **critical discussions happen in Slack threads** and then **remain there**. Action items are lost, Jira updates are delayed, and managers lack a clear audit trail of who did what and when.

AgentOps fixes that by:

- **Capturing thread context** and turning it into structured task suggestions.
- **Reducing Jira fatigue** so engineers focus on work, not bookkeeping.
- **Giving managers live visibility** with approvals, assignments, and status updates.
- **Preserving the full discussion trail** in an auditable, well‑organized flow.

The outcome is a system where **Slack remains the collaboration surface**, Jira stays accurate, and leadership has a clean record of execution.

---

## Differentiators

- Human-in-the-loop approvals for Jira writes and sensitive actions.
- PII redaction before LLM processing.
- Full audit trail of decisions and tool calls.
- Deterministic fallback logic for tool failures.
- Slack-first UX with Jira accuracy and compliance.

---

## Highlights

- Slack thread -> manager approval -> Jira issue -> assignee DM -> thread updates
- Human-in-the-loop approvals for write actions
- PII detection + redaction before LLM processing
- Auditable tool usage + cost visibility
- MCP primary + local fallback tooling for reliability

---

## Architecture (Overview)

```
Slack Event
   |
   v
Slack Router (FastAPI)
   |
   v
Orchestrator Graph (Planner -> Governance -> Approval -> Execution)
   |
   +--> LLM (Gemini) for summarization / intent
   +--> Policy Engine (approval + risk gating)
   +--> Tooling (Slack/Jira via MCP or local fallback)
   |
   v
Slack + Jira Updates + Audit Logs
```

### Sequence (Thread -> Task)

```
Slack thread reply
  -> summarize thread
  -> manager DM approval
  -> manager assigns
  -> Jira create
  -> assignee DM + thread update
  -> assignee replies (doing/done or free text)
  -> Jira transition or comment
```

---

## Quickstart

### 0) Configure MCP env files

```
cp backend/mcp_servers/slack.env.example backend/mcp_servers/slack.env
cp backend/mcp_servers/atlassian.env.example backend/mcp_servers/atlassian.env
```

### 1) Backend

```
uvicorn backend.app.main:app --reload --port 8000
```

### Public Release Note
This repository is published for **portfolio visibility only**. Commercial use requires explicit permission.
See `PUBLIC_RELEASE.md` and `LICENSE`.

### 2) MCP Servers

```
docker compose -f backend/mcp_servers/docker-compose.yml up -d
```

### 3) Ngrok (optional for Slack events)

```
ngrok http 8000
```

---

## Demo Script

Demo video: `demo/Agentops_demo.webm`

1) In `#your-test-channel` start a thread:
   - `we're seeing payment retries failing for EU users since the last deploy. The error rate doubled in the last 30 minutes.`

2) Reply in thread:
   - `Got it. I can take this. I'll investigate the retry policy and EU routing.`

3) Manager DM receives approval with assign buttons.

4) Manager clicks "Approve + assign <assignee>".

5) Assignee DM receives task and thread is updated with Jira link.

6) Assignee replies in thread:
   - `Working on KAN-XX`
   - `Done with KAN-XX`

Expected thread updates:
```
KAN-XX moved to In Progress
KAN-XX moved to Done
```

---

## Public Demo (Mock Payloads)

Mock payloads in `demo/`:
- `demo/mock_thread.json`
- `demo/mock_approval.json`
- `demo/mock_jira_result.json`

---

## Governance, Audit, PII

### Governance
- All write actions are gated via Policy Engine.
- Approvals required for `jira:write` and `jira:update`.

### Audit
- Every tool call and policy decision is stored in audit logs.
- API endpoints: `/audit` and `/runs/{id}/audit`.

### PII
- PII detected + redacted before LLM use.
- UI shows `pii detected` and `pii types`.

---

## Reliability & Failure Recovery

- MCP primary + local fallback ensures tool availability.
- Slack invalid_blocks -> sanitize -> retry -> text fallback.
- Jira transition fallback treated as success when transition succeeds.
- Thread analysis lock is time-based and allows new replies to re-trigger.

---

## Evaluation (Sample)

| Scenario | Expected Outcome | Status |
|---------|------------------|--------|
| Thread summary -> manager DM | Approval DM with assign buttons | Pass |
| Approve + assign | Jira issue created + thread updated | Pass |
| Assignee doing/done | Jira transitions | Pass |
| Free-text update | Jira comment added | Pass |
| PII in message | Redacted before LLM | Pass |

---

## Metrics (Targets)

- Slack → Jira creation time: time from thread reply to Jira issue created and link posted (median 45–120s; p95 3–5 min).
- Approval latency: time from approval DM to manager click (median 1–3 min).
- Jira update automation: 70–90% of Jira status updates triggered from Slack replies.
- Tool success rate: primary MCP calls succeed >98%; fallback succeeds >90% when primary fails.
- Cost per run (estimate, Gemini 2.5 Flash‑Lite): $0.0009–$0.0036 assuming 5–20k input tokens and 1–4k output tokens across all LLM calls (pricing reference: $0.10/1M input tokens, $0.40/1M output tokens; batch pricing $0.05/$0.20 per 1M).

---

## Resume Bullets

- Built Slack‑native incident orchestration with Jira automation, approvals, and audit trails to reduce manual triage overhead.
- Designed a PII‑safe LLM pipeline with redaction, deterministic governance, and human‑in‑the‑loop approvals for write actions.
- Implemented MCP primary + local fallback tooling for Slack/Jira to improve reliability under tool failures.
- Delivered real‑time status transitions and Jira updates from Slack thread replies (natural language + structured actions).
- Shipped an observability layer with tool costs, audit logs, and governance visibility in a Next.js dashboard.

---

## Project Status (Feb 5, 2026)

- MVP complete; UI polish in progress.
- Ongoing work is tracked in `PROJECT_TRACKER.md`.

---

## Key Files

- Slack router: `backend/app/api/routes/slack.py`
- Orchestration: `backend/app/orchestration/graph.py`
- Policy engine: `backend/app/orchestration/policy.py`
- PII detection: `backend/app/safety/pii.py`
- Tooling: `backend/app/mcp/tools.py`
- UI: `frontend/app/components/DashboardClient.tsx`

---

## Roadmap (Optional)

- SLA timers and escalation
- Auto-labeling from thread metadata
- Rich Slack cards with context timeline
- Per-project Jira routing

---

## Commercial Licensing

This repository is published for portfolio visibility.  
For commercial licensing or enterprise deployment, contact:

**Email:** manikantaruppa1999@gmail.com

---

## Public Release

This repository is published for portfolio visibility only.  
Commercial use requires explicit permission. See `PUBLIC_RELEASE.md`.

---

## What This Demonstrates

This project demonstrates:
- LLM orchestration with guardrails and approvals
- Production-grade Slack + Jira automation
- PII-safe LLM workflows
- Observability, auditability, and cost tracking
- Fail-safe tool execution with MCP fallback
