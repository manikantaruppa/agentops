AgentOps MVP Implementation Guide

0) Guiding Principles (Before Coding)
- Slack = action surface, Web UI = control plane.
- Agents never call tools directly; MCP only.
- Every workflow is stateful and auditable.
- Governance happens before execution.
- Human-in-the-loop by default for risky actions.

1) High-Level System Architecture
Slack / Web UI
      |
      v
API Gateway (FastAPI)
      |
      v
Intent Router Agent
      |
      v
LangGraph Orchestrator (State Store)
      |
      v
Planner Agent
      |
      v
Governance Agent
      |
      v
Approval Node (if required)
      |
      v
Execution Agents (Jira, Slack)
      |
      v
Recovery Agent (on failure)
      |
      v
Notifications + Audit Logs
      |
      v
Web UI (Monitoring & Control)

2) Tech Stack (Concrete and Practical)
Backend
- Python
- FastAPI (API gateway)
- LangGraph (orchestration)
- Pydantic (schemas)
- Redis / Postgres (state and logs)

Agent Communication
- Google ADK (message routing and agent registry)

Tool Integration
- MCP wrappers
- Slack API
- Jira REST API

Web UI
- Next.js / React
- WebSockets (live updates)
- RBAC (Admin / Manager / Viewer)

3) Pre-Implementation Checklist (Lock These First)
- MVP workflows and acceptance tests finalized.
- HITL policy matrix finalized for critical actions.
- Policy model defined (action types, risk levels, thresholds).
- Data contracts defined (state, message, audit, cost fields).
- Tool scopes and secrets management plan.
- Safety rules (PII detection, redaction, escalation).
- Web UI scope and wireframes (monitor, approvals, audit, metrics).
- Reliability plan (retries, idempotency, rollback).
- Pilot metrics and baseline captured.
- Security posture (data retention, access control, log immutability).

4) Core Agents (Implementation Details)
Intent Router Agent
- Input: Slack event or Web UI request
- Output: Structured intent
- Responsibilities: intent classification, entity extraction, risk tagging

Planner Agent
- Input: Structured intent
- Output: Task plan
- Responsibilities: decompose tasks, choose execution agents, estimate cost and confidence

Governance Agent
- Input: Task plan
- Output: approve, block, or require approval
- Responsibilities: policy enforcement, permission checks, confidence thresholding

Execution Agents (Jira, Slack)
- Input: Approved task
- Output: Tool result
- Responsibilities: execute via MCP, return structured response, no reasoning

Recovery Agent
- Input: Failure signal
- Output: retry, escalate, or abort
- Responsibilities: retry with backoff, rollback if needed, notify humans

5) LangGraph Orchestration (Critical)
Nodes
- IntentRouterNode
- PlannerNode
- GovernanceNode
- ApprovalNode
- ExecutionNode
- RecoveryNode
- NotificationNode

Patterns Used
- Sequential execution
- Conditional branching
- Pause and resume (approval)
- Retry loops

Each workflow instance
- Has a workflow_id
- Stores state after each node
- Is fully traceable

6) Agent Communication (Google ADK)
Message format
{
  "from": "PlannerAgent",
  "to": "GovernanceAgent",
  "workflow_id": "wf_123",
  "payload": {"intent": "create_ticket"}
}

Why this matters
- Agents are replaceable.
- Communication is auditable.
- System scales beyond 5-10 agents.

7) MCP Tool Execution Layer
MCP responsibilities
- Validate schemas.
- Inject correct context.
- Enforce permissions.
- Execute tool calls.

Example
jira.create_issue(
  project="AUTH",
  summary="Login failure",
  priority="High"
)

Agents never talk to Jira/Slack directly.

8) MVP HITL Policy Matrix (Required)
Always require approval
- Create or update Jira issues.
- Close, resolve, or reopen Jira issues.
- Change priority, severity, or assignee.
- Any action involving detected PII.

Auto-approve allowed (MVP)
- Read-only queries (fetch issue, status, history).
- Drafting content without execution.

9) Success Metrics (Pilot)
- Ticket creation time reduced by 30-50% vs baseline.
- >85% of tickets meet required templates without manual fixes.
- Approval latency <10 minutes median for Jira actions.
- >90% workflow success rate without manual rework.
- 100% of detected sensitive content gated by approval.

10) MCP-First Tooling (Primary + Fallback)
MCP servers are the primary tool providers for Slack and Jira. The orchestration layer always calls MCP first, and only uses fallback local clients when MCP is disabled, misconfigured, or missing a capability.

How it works
- Primary path: MCP servers handle tool calls (`slack:notify`, `jira:write`, `jira:read`).
- Fallback path: local tools are used when MCP is unavailable or does not support required features.
- Strict mode: when `MCP_PRIMARY_STRICT=true`, fallback is blocked except for explicitly allowed cases.

Why this matters for multi-agent orchestration
- Single tool contract: agents never change their tool calls when providers change.
- Central governance: approvals and risk checks apply uniformly before execution.
- Resilience: workflows keep running if MCP is down (unless strict mode blocks).
- Observability: logs show whether MCP or fallback executed each tool call.

Current behavior in this repo
- Slack MCP supports text messages; Block Kit is not supported, so approval dialogs use fallback.
- Jira MCP supports create/read/search with proper issue key extraction for Slack responses.

Relevant code
- MCP client routing: `backend/app/mcp/client.py`
- MCP primary implementations: `backend/app/mcp/primary.py`
- Fallback tools: `backend/app/mcp/tools.py`




### End to End flow and main functionalities with example

We are building a system that makes sure work discussed in Slack is properly executed and tracked in Jira — automatically and safely.

Today’s problem in companies:

Decisions happen in Slack

Execution is supposed to happen in Jira

People forget, delay, or mess up the connection

Our system sits in between and does three simple things:

Listens to Slack conversations

Updates Jira automatically when work actually happens

Keeps everyone informed without forcing them to open Jira

That’s it.

No magic.
No chatbot.
No replacing humans.

2️⃣ What does the system do internally? (Very simple)

Internally, the system has three simple parts:

🔹 Part A: Listener

Reads Slack messages

Reads Jira updates

Just collects information

🔹 Part B: Brain (LLM logic)

Understands what a message means

Example:

“Working on it” → work started

“Fix deployed” → work finished

Decides what action is safe to take

🔹 Part C: Executor

Updates Jira

Sends Slack notifications

Logs everything so we know why it acted

You can think of it like:

Listen → Understand → Do small safe actions

3️⃣ What do we automate (and what we don’t)
✅ We DO automate

Creating Jira tickets only when leads approve

Updating Jira status from Slack messages

Closing Jira tickets when engineers say work is done

Informing engineers that Jira is updated

Showing sprint progress and incident impact

❌ We DO NOT automate

Assigning work randomly

Changing priority without permission

Deciding who should work more

Judging people

This is important for trust.

4️⃣ End-to-end flow (simple steps)

Here is the actual flow, step by step.

🟢 Step 1: Discussion happens in Slack

Example Slack message:

Login retry is failing for EU users


People discuss in the thread.

👉 System just watches. It does nothing yet.

🟡 Step 2: Lead makes a decision in Slack

Lead says:

Backend team take this, P1


Now something important happened:

A decision

Ownership

Priority

The system understands:

“This is real work now.”

🔵 Step 3: System asks the lead (privately)

Lead gets a private Slack message:

I detected a work decision.

Do you want to create a Jira ticket?
[Create Jira]  [Ignore]


👉 Only the lead sees this.
👉 Engineers are not disturbed.

🟣 Step 4: Jira ticket is created

Lead clicks Create Jira.

System:

Creates Jira ticket

Assigns correct engineer

Links Slack conversation

🟢 Step 5: Engineer is informed (no Jira needed)

Engineer gets Slack message:

JIRA-231 assigned to you.
You don’t need to open Jira.
Updates from Slack will sync automatically.


This reduces stress and confusion.

🟡 Step 6: Engineer works normally in Slack

Engineer writes:

Working on it


System updates Jira:

Status → In Progress

Later engineer writes:

Fix deployed


System updates Jira:

Status → Done

Ticket closed

🟢 Step 7: Engineer is acknowledged

Slack message:

✅ JIRA-231 closed successfully.
Thanks!


Engineer never opened Jira.

🔴 Step 8: Sprint insight is updated

System updates sprint view:

This ticket took X time

This was incident-driven work

Sprint capacity changed by Y%

Leads and managers can see:

How sprint is going

If incidents are hurting delivery

5️⃣ Very simple example (full story)
Before (today)

Bug discussed in Slack

Jira ticket created late

Status never updated

Sprint looks wrong

Manager asks questions

Engineer gets blamed

After (with our system)

Bug discussed in Slack

Lead confirms → Jira created

Engineer works in Slack

Jira auto-updates

Sprint reflects reality

Everyone knows what happened

No extra work.
No extra meetings.

6️⃣ What is the final outcome of this project?
For engineers

Less Jira work

Less manual updates

Clear communication

For leads

Decisions don’t get lost

Jira reflects reality

Sprint view makes sense

For the company

Slack decisions → Jira execution

Accurate sprint data

Incident impact is visible

Trust in data improves

7️⃣ One-line explanation (use this anywhere)

We built a system that understands Slack messages, safely updates Jira, and keeps execution, sprints, and incidents in sync without forcing engineers to use Jira.


###  why we need web UI 

1️⃣ Why do we even need a Web UI?

Slack is good for:

chatting

quick updates

daily work

Jira is good for:

tickets

sprints

official tracking

But neither Slack nor Jira is good at answering this question:

“What exactly happened, step by step, and is the system behaving correctly?”

That’s why the Web UI exists.

👉 The Web UI is NOT for daily work
👉 It is for visibility, trust, and explanation

2️⃣ Who actually uses the Web UI?

Very important.

Person	How often	Why
Engineer	Rarely	Just to check history
Team Lead	Sometimes	Sprint & decisions
Manager / Director	Regularly	Progress & risk
Platform / Admin	Daily	Monitoring & control

If engineers must use the Web UI every day → we failed.

3️⃣ What are we building in the Web UI? (Clear sections)

We build only 5 simple pages.

🟢 Page 1: Live Workflow View
(“What is the system doing right now?”)

This page shows:

Current Slack → Jira actions

Which ticket is being updated

What message triggered it

Example:

Slack message detected: "Fix deployed"
→ Jira JIRA-231 moved to DONE
→ Engineer notified


Why this matters:

Leads trust automation

Platform team can debug issues

No “black box” fear

🟡 Page 2: Ticket Timeline View
(“How did this ticket actually progress?”)

Click any Jira ticket → see a timeline.

Example:

10:15 Slack decision by Lead
10:16 Jira ticket created
10:40 Engineer: "Working on it"
10:41 Jira → In Progress
13:20 Engineer: "Fix deployed"
13:21 Jira → Done


Why this matters:

No arguments

No memory guessing

Perfect for reviews & audits

🔵 Page 3: Sprint Health Dashboard
(“Is the sprint actually on track?”)

Shows:

Planned tickets vs added tickets

Incident tickets

Work completed

Risk indicator

Example:

Sprint Status: ⚠️ At Risk

• Planned work: 12 tickets
• Added mid-sprint: 4 tickets
• Incident tickets: 2
• Capacity impact: -22%


Why this matters:

Sprint data finally makes sense

Managers stop guessing

Incidents explain delays clearly

🔴 Page 4: Incident Impact View
(“How much did incidents affect delivery?”)

Shows:

Incident list

When they happened

Which sprint they affected

Which tickets were delayed

Example:

Incident: Auth outage
Duration: 2.5 hours
Sprint impact:
• 3 tickets delayed
• Backend capacity -18%


Why this matters:

Leaders understand tradeoffs

Reliability work gets justified

No blaming teams

⚙️ Page 5: Automation & Audit Log
(“What did the system change, and why?”)

Shows:

Every Jira update done by the system

Why it happened

Who triggered it

If anything was blocked

Example:

Action: Close JIRA-231
Trigger: Slack message "Fix deployed"
Confidence: High
Status: Completed


Why this matters:

Full auditability

Compliance-friendly

Trust in automation

4️⃣ What we deliberately DO NOT add in Web UI

❌ Chat window
❌ Ticket creation buttons
❌ Engineer performance stats
❌ Time tracking
❌ “AI suggestions” popups

Those belong in Slack or not at all.

5️⃣ How Web UI + Slack + Jira work together

Very simple mental model:

Slack  →  Work happens
Jira   →  Work is tracked
Web UI →  Work is explained


Each tool has one job only.

6️⃣ Simple example (Web UI in action)
Situation

A sprint is delayed.

Manager opens Web UI

Goes to Sprint Health

Sees:

3 incident tickets added mid-sprint

25% capacity loss

Clicks an incident

Sees timeline

Sees which tickets were affected

Outcome

Instead of asking:

“Why didn’t you deliver?”

They say:

“This sprint was hit by incidents — let’s adjust next sprint.”

That’s the value.

7️⃣ Final one-line explanation of Web UI

The Web UI shows what the system did, what happened during execution, and why sprint results look the way they do.

Nothing more. Nothing less.





