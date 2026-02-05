# COMPLETE FLOW — AgentOps Slack ↔ Jira Orchestration

This document describes the **end‑to‑end product flow**, **architecture**, **governance/PII controls**, **tooling**, and **real failures + fixes** implemented in this project. It’s written for portfolio‑grade clarity and for anyone evaluating a senior‑level AI systems build.

---

## 1) Product Vision (What this system does)

We built a **Slack‑native incident/task workflow** that:
- Converts **channel threads** into **structured task suggestions**.
- Sends those suggestions to a **manager’s DM** for approval.
- Allows the manager to **approve + assign** a specific teammate.
- Automatically **creates a Jira issue**, **notifies the assignee in DM**, and **updates the original thread**.
- Lets the assignee **update status** (Doing/Done or natural language) **inside Slack**, and the Jira status moves accordingly.
- Supports **free‑text progress updates** in threads, which become **Jira comments**.
- Enforces **governance**, **audit logging**, and **PII redaction**.

The whole flow is **Slack‑first** and **Jira‑integrated**, with automated approvals for non‑sensitive tasks and manual approval for sensitive ones.

---

## 2) High‑Level Architecture

**Frontend**
- Next.js dashboard showing runs, approvals, tool calls, timeline, audit logs, and PII detection status.
- Key component: `frontend/app/components/DashboardClient.tsx`.

**Backend (FastAPI + LangGraph + MCP)**
- Orchestrator graph that routes Slack input through planner → governance → approval → execution.
- Tooling via MCP primary server or local fallback tools (Slack/Jira).

**Integrations**
- Slack Events API + Slack Actions API.
- Jira Cloud REST + MCP (primary) with fallback.
- Gemini (LLM summarization and intent analysis).

**Persistence**
- Run state + tool calls + audit logs stored in DB (SQLite/Postgres/memory).

---

## 3) End‑to‑End User Flow

### A) Thread → Manager Approval
1. A thread starts in `#all-agenticopstest`.
2. When a meaningful reply appears, the system **summarizes thread** and forms a **task suggestion**.
3. A **manager DM** receives the suggestion with **Approve + Assign** buttons.

**Manager DM (example)**
```
Task suggestion from thread
Summary: … 
Proposed task: …
Assignee options: Mani or Rishi
Scope: jira:write · Risk: medium
```

Buttons:
- ✅ Approve + assign Mani (green)
- ✅ Approve + assign Rishi (green)
- ❌ Reject (red)

### B) Approval → Jira Issue + Notifications
1. Manager approves and selects assignee.
2. System creates a **Jira issue**.
3. **Assignee DM** receives task with buttons.
4. **Thread update** posts assignment and Jira link.

### C) Assignee Status Updates
Assignee can update status via:
- **Buttons** (“Doing”, “Done”)
- **Natural language** in thread/DM:
  - “I’m working on KAN‑52”
  - “Done with KAN‑52”

Result:
✅ Jira issue transitions to **In Progress** or **Done** and thread updates accordingly:
```
🔄 KAN‑52 moved to In Progress
✅ KAN‑52 moved to Done
```

### D) Free‑Text Progress Notes
If assignee replies with descriptive updates (not just Doing/Done), the system:
✅ Adds that reply as a **Jira comment**.

---

## 4) Governance, Audit, PII

### Governance
- Implemented in `backend/app/orchestration/graph.py` (`governance_agent`).
- Policy engine: `backend/app/orchestration/policy.py`.
- Approvals required for:
  - `jira:write`, `jira:update`
  - medium/high risk actions
  - low confidence LLM outputs

### Audit
- Every tool call and decision is logged via `_append_audit(...)`.
- Stored in DB (SQLite/Postgres/memory).
- Accessible via `/audit` and `/runs/{id}/audit`.

### PII Detection
- `backend/app/safety/pii.py` detects + redacts PII before LLM use.
- Example: SSN/email/phone are redacted.
- UI now shows:
  - `pii detected` (true/false)
  - `pii types`

---

## 5) Tooling (LLM + Slack + Jira)

### LLM (Gemini)
- Summarizes threads + extracts task suggestions.
- Model: `gemini-2.5-flash`.
- Error logging added in `backend/app/llm/gemini.py`.

### Slack Tools
- `slack:notify` (DM + channel + thread updates)
- `slack:thread` (fetch thread replies)
- Interactive actions for approval + status buttons.

### Jira Tools
- `jira:write` → create issue
- `jira:update` → transition status
- `jira:comment` → add progress notes
- `jira:read` → fetch issue details

---

## 6) Exact Code Paths (Key Files)

**Slack event handling**
- `backend/app/api/routes/slack.py`
  - thread detection
  - status keyword detection
  - free‑text comment forwarding

**Orchestration graph**
- `backend/app/orchestration/graph.py`
  - intent routing
  - governance/approval logic
  - tool execution + result messages

**Tool execution**
- `backend/app/mcp/client.py`
  - MCP primary with fallback
- `backend/app/mcp/tools.py`
  - Slack + Jira local implementations

**Frontend**
- `frontend/app/components/DashboardClient.tsx`
  - run detail panel
  - tools used
  - PII visibility

---

## 7) Real Failures We Hit (and Fixes)

### 1) Slack approval going to bot DM instead of manager DM
**Cause:** DM resolution was using bot user ID or missing manager mapping.  
**Fix:** Added manager ID in config and used it as approval channel.  
Log confirms: `Approval target resolved: ... approval_channel=<manager_id>`.

### 2) `invalid_blocks` on Slack buttons
**Cause:** duplicate `action_id` and block sanitization dropping style fields.  
**Fix:** unique action_ids, preserve `style` in sanitizer.

### 3) Manager DM commands ignored
**Cause:** `channel_type == "im"` branch only handled assignee status updates.  
**Fix:** allow manager DM to trigger orchestrator for create/update/read.

### 4) Jira “no permission” errors
**Cause:** wrong token or Jira project scope mismatch.  
**Fix:** refreshed API token + correct project key.

### 5) `unknown_error` on Jira update
**Cause:** fallback result status != “ok”, but transition succeeded.  
**Fix:** treat `transition_issue` fallback result as success in graph.

### 6) Thread analysis lock blocking re‑analysis
**Cause:** Redis lock prevented new thread replies from re‑triggering.  
**Fix:** lock now uses message ts; new replies re‑analyze.

### 7) Gemini model 404
**Cause:** deprecated model `gemini-1.5-flash`.  
**Fix:** updated to `gemini-2.5-flash`.

### 8) Status updates in DM not recognized
**Cause:** assignee DM required thread mapping only.  
**Fix:** if DM includes issue key, transition is allowed directly.

### 9) Thread “doing/done” output said “updated to ok”
**Cause:** result status overwrote desired status.  
**Fix:** normalize status from intent/request, not result status.

---

## 8) UX Improvements Implemented

- Manager approval DM includes **clear summary** + **assign buttons**.
- Thread updates tag assignee and show Jira link.
- Assignee DM includes action buttons and status keywords.
- Free‑text replies become Jira comments automatically.
- Frontend now shows:
  - tools used list + counts
  - PII detection status

---

## 9) Example Execution Trace

**Slack thread**
```
mani: we’re seeing payment retries failing in EU…
rishi: I’ll investigate the retry policy and routing.
```

**Manager DM**
```
Task suggestion from thread
Summary: payment retries failing…
Proposed task: investigate retry policy and EU routing
Assignee options: Mani or Rishi
Scope: jira:write · Risk: medium
```

**Manager clicks “Approve + assign Rishi”**

**Thread update**
```
Assigned: KAN-52 → @rishi
https://.../KAN-52
```

**Assignee reply**
```
I’m working on KAN-52
```

**System**
```
🔄 KAN-52 moved to In Progress
```

**Assignee reply**
```
Done with KAN-52
```

**System**
```
✅ KAN-52 moved to Done
```

---

## 10) Why This Is Top‑Tier Engineering

- **Production‑grade orchestration** (governance, approvals, audit).
- **Human‑in‑the‑loop** controls without sacrificing speed.
- **Slack‑first UX** that doesn’t require Jira UI.
- **PII‑aware flows** with redaction.
- **Resilient tool execution** (MCP primary + fallback).
- **Actionable observability** in UI (tool calls, costs, audit).

---

## 11) Next Enhancements (optional)

- Per‑assignee SLA timers + escalation.
- Auto‑labeling Jira issues from thread metadata.
- Summary + assignment confidence indicator.
- Rich Slack cards with context timeline.

---

**This flow is fully implemented and battle‑tested with real failures resolved.**
