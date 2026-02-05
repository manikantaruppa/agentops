# Project Tracker

Last updated: 2026-01-31

## Done

- Slack app integration with Events + Interactivity.
- Slack endpoints:
  - `POST /slack/events` for event callbacks.
  - `POST /slack/actions` for interactive approvals.
- Approval UX:
  - Approve/Reject buttons.
  - Confirmation modal.
  - Buttons replaced after action using `response_url`.
- Slack signature verification (HMAC + timestamp).
- Jira integration:
  - Real Jira REST calls for create/read.
  - Priority mapping (P1..P5 -> Highest..Lowest).
  - ADF formatting for description.
- Jira status updates working (In Progress / Done transitions from Slack messages).
- Persistent run state:
  - Postgres-backed run repository (runtime).
  - SQLite repository available.
  - Run snapshots + audit logs + timeline events.
- Governance + safety:
  - PII detection + redaction gate.
  - Risk escalation on PII.
  - RBAC approvals (Admin/Manager/Viewer).
- Policy allow/deny lists + approval threshold.
- Policy editor endpoints + UI (`GET/PUT /policy` + form editor).
- Recovery flow:
  - Retries on tool failure (2 attempts).
  - Failure notifications in Slack.
  - Escalation notification when retries exhausted.
- Health endpoints:
  - `GET /health`
  - `GET /health/slack`
  - `GET /health/jira` (with fallback `serverInfo`).
- Slack integration documentation:
  - `SLACK_INTEGRATION.md`
- MCP-first tool execution with fallback (Slack/Jira).
- SSE live updates with payloads (runs, timeline, audit, policy).
- Cost tracking per run (cost_total + cost_last).
- Acceptance test harness: `backend/scripts/phase1_acceptance.py`.
- Web UI control plane:
  - Approvals inbox with bulk actions and filters.
  - Run Explorer table + Run Details drawer (Slack/Jira status).
  - Audit log filters + policy editor + cost monitor.
- Thread analysis + task suggestion flow:
  - Thread message fetch via Slack API.
  - Gemini-based thread summary + task proposal JSON.
  - Manager DM approvals for thread-suggested tasks.
  - Assignee DM with Doing/Done buttons.
  - Assignee status updates auto-transition Jira (In Progress/Done).
  - Redis mapping for thread→issue and assignee→issue context.
  - Channel monitoring scoped to a configured Slack channel.

## In Progress

- UI polish: Run Explorer density/spacing and visual hierarchy refinements.

## Notes

- Default role for unmapped Slack users is `viewer`.
- High-risk actions (PII) require `admin`.
- Jira create/read/update currently working in local testing.
