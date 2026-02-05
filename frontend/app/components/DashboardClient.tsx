"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import ApprovalActions from "./ApprovalActions";

type RunStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "completed"
  | "failed"
  | "rejected";

type RunState = {
  run_id: string;
  status: RunStatus;
  current_node?: string | null;
  created_at: string;
  updated_at: string;
  data?: Record<string, unknown>;
  tool_calls?: unknown[];
  approvals?: unknown[];
};

type RunListResponse = {
  runs: RunState[];
  total: number;
  limit: number;
  offset: number;
};

type Snapshot = {
  id: number;
  node: string;
  created_at: string;
};

type SnapshotsResponse = {
  run_id: string;
  snapshots: Snapshot[];
};

type AuditLog = {
  id: number;
  run_id: string;
  event_type: string;
  actor?: string | null;
  detail: Record<string, unknown>;
  created_at: string;
};

type AuditListResponse = {
  logs: AuditLog[];
  total: number;
  limit: number;
  offset: number;
};

type TimelineEvent = {
  id: number;
  run_id: string;
  event_type: string;
  actor?: string | null;
  payload: Record<string, unknown>;
  created_at: string;
};

type TimelineResponse = {
  run_id: string;
  events: TimelineEvent[];
};

type PolicyConfig = {
  version: string;
  rules: Array<Record<string, unknown>>;
  allow_tool_scopes: string[];
  deny_tool_scopes: string[];
  deny_users: string[];
  min_auto_approve_confidence: number;
};

type EventsPayload = {
  type: string;
  runs?: RunState[];
  total?: number;
  limit?: number;
  offset?: number;
  snapshots?: SnapshotsResponse | null;
  timeline?: TimelineResponse | null;
  audit?: AuditListResponse | null;
  policy?: PolicyConfig | null;
};

type Props = {
  initialRuns: RunState[];
  initialTotal: number;
  initialSnapshots: SnapshotsResponse | null;
};

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

async function fetchJson<T>(url: string): Promise<T | null> {
  try {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) {
      return null;
    }
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

function getOrchestrationState(run?: RunState) {
  if (!run?.data) {
    return null;
  }
  const state = (run.data as Record<string, unknown>)["orchestration_state"];
  return (state ?? null) as Record<string, unknown> | null;
}

function formatActionSummary(state: Record<string, unknown> | null) {
  if (!state) {
    return "No summary available";
  }
  const intent = String(state["intent"] || "");
  const plan = (state["plan"] as Record<string, unknown> | undefined) || {};
  const summary = String(plan["summary"] || "No summary available");
  const issueKey = String(state["issue_key"] || plan["issue_key"] || "");
  const statusUpdate = String(state["status_update"] || plan["status"] || "");
  if (intent === "update_status" && issueKey && statusUpdate) {
    return `Update ${issueKey} to ${statusUpdate}`;
  }
  if (intent === "read_status" && issueKey) {
    return `Read status for ${issueKey}`;
  }
  return summary;
}

function formatRunSummary(run?: RunState) {
  const state = getOrchestrationState(run);
  if (!state) {
    return "No summary available";
  }
  const intent = String(state["intent"] || "unknown");
  const summary = formatActionSummary(state);
  return `${intent} · ${summary}`;
}

function serialize(value: unknown) {
  try {
    return JSON.stringify(value);
  } catch {
    return "";
  }
}

function getSlackStatus(run?: RunState) {
  if (!run) {
    return "unknown";
  }
  const state = getOrchestrationState(run) || {};
  const decision = String(state["decision"] || "");
  const approvalRequired = Boolean(state["approval_required"]);
  const notification = String(state["notification"] || "");
  if (run.status === "awaiting_approval" || (approvalRequired && decision === "pending")) {
    return "awaiting approval";
  }
  if (decision === "approve") {
    return "approved";
  }
  if (decision === "reject") {
    return "rejected";
  }
  if (notification === "completed") {
    return "notified (completed)";
  }
  if (notification === "rejected") {
    return "notified (rejected)";
  }
  if (run.status === "running") {
    return "processing";
  }
  return "idle";
}

function getJiraStatus(run?: RunState) {
  if (!run) {
    return "unknown";
  }
  const state = getOrchestrationState(run) || {};
  const exec = (state["execution_result"] as Record<string, unknown> | undefined) || {};
  const execResult = (exec["result"] as Record<string, unknown> | undefined) || {};
  const statusUpdate =
    String(exec["status_update"] || state["status_update"] || state["plan"]?.["status"] || "");
  const readStatus = String(execResult["status"] || "");
  const issueKey = String(exec["issue_key"] || state["issue_key"] || "");
  const intent = String(state["intent"] || "");
  if (statusUpdate) {
    return statusUpdate;
  }
  if (readStatus) {
    return readStatus;
  }
  if (intent === "create_ticket" && issueKey) {
    return "created";
  }
  return "unknown";
}

function getRunCost(run?: RunState) {
  if (!run?.data) {
    return null;
  }
  const data = run.data as Record<string, unknown>;
  const total = data["cost_total"];
  const last = data["cost_last"];
  return {
    total: typeof total === "number" ? total : null,
    last: typeof last === "number" ? last : null,
  };
}

function formatDate(value?: string) {
  if (!value) {
    return "unknown";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

function statusTone(status?: RunStatus) {
  if (!status) {
    return "status";
  }
  if (status === "awaiting_approval") {
    return "status warning";
  }
  if (status === "failed" || status === "rejected") {
    return "status danger";
  }
  if (status === "completed") {
    return "status success";
  }
  return "status";
}

export default function DashboardClient({
  initialRuns,
  initialTotal,
  initialSnapshots,
}: Props) {
  const [runs, setRuns] = useState<RunState[]>(initialRuns);
  const [total, setTotal] = useState(initialTotal);
  const [snapshots, setSnapshots] = useState<SnapshotsResponse | null>(
    initialSnapshots,
  );
  const [timelineEvents, setTimelineEvents] = useState<TimelineEvent[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLog[]>([]);
  const [auditTotal, setAuditTotal] = useState(0);
  const [policy, setPolicy] = useState<PolicyConfig | null>(null);
  const [auditFilters, setAuditFilters] = useState({
    runId: "",
    eventType: "",
    actor: "",
    tool: "",
    status: "",
  });
  const [policyStatus, setPolicyStatus] = useState<string | null>(null);
  const [policyForm, setPolicyForm] = useState({
    version: "",
    allow: "",
    deny: "",
    denyUsers: "",
    minConf: "0.8",
    rulesJson: "[]",
  });
  const [approvalFilter, setApprovalFilter] = useState("");
  const [runSearch, setRunSearch] = useState("");
  const [approvalSelection, setApprovalSelection] = useState<Record<string, boolean>>(
    {},
  );
  const [bulkStatus, setBulkStatus] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedTimeline, setSelectedTimeline] = useState<TimelineEvent[]>([]);
  const [selectedSnapshots, setSelectedSnapshots] =
    useState<SnapshotsResponse | null>(null);
  const runsRef = useRef("");
  const snapshotsRef = useRef("");
  const timelineRef = useRef("");
  const auditRef = useRef("");
  const policyRef = useRef("");

  const buildAuditQuery = useCallback(() => {
    const params = new URLSearchParams();
    if (auditFilters.runId) params.set("run_id", auditFilters.runId);
    if (auditFilters.eventType) params.set("event_type", auditFilters.eventType);
    if (auditFilters.actor) params.set("actor", auditFilters.actor);
    if (auditFilters.tool) params.set("tool", auditFilters.tool);
    if (auditFilters.status) params.set("status", auditFilters.status);
    params.set("limit", "50");
    params.set("offset", "0");
    return params.toString();
  }, [auditFilters]);

  const buildEventsUrl = useCallback(() => {
    const params = new URLSearchParams();
    params.set("limit", "20");
    params.set("offset", "0");
    params.set("audit_limit", "50");
    params.set("audit_offset", "0");
    if (auditFilters.runId) params.set("audit_run_id", auditFilters.runId);
    if (auditFilters.eventType) params.set("audit_event_type", auditFilters.eventType);
    if (auditFilters.actor) params.set("audit_actor", auditFilters.actor);
    if (auditFilters.tool) params.set("audit_tool", auditFilters.tool);
    if (auditFilters.status) params.set("audit_status", auditFilters.status);
    return `${API_BASE_URL}/events/stream?${params.toString()}`;
  }, [auditFilters]);

  const refresh = useCallback(async () => {
    const runList = await fetchJson<RunListResponse>(
      `${API_BASE_URL}/runs?limit=20&offset=0`,
    );
    if (!runList) {
      return;
    }
    setRuns(runList.runs);
    setTotal(runList.total);
    const latestRun = runList.runs[0];
    if (!latestRun) {
      setSnapshots(null);
      setTimelineEvents([]);
      return;
    }
    const nextSnapshots = await fetchJson<SnapshotsResponse>(
      `${API_BASE_URL}/runs/${latestRun.run_id}/snapshots`,
    );
    if (nextSnapshots) {
      setSnapshots(nextSnapshots);
    }
    const timeline = await fetchJson<TimelineResponse>(
      `${API_BASE_URL}/runs/${latestRun.run_id}/timeline`,
    );
    if (timeline) {
      setTimelineEvents(timeline.events);
    } else {
      setTimelineEvents([]);
    }
    const auditQuery = buildAuditQuery();
    const auditList = await fetchJson<AuditListResponse>(
      `${API_BASE_URL}/audit?${auditQuery}`,
    );
    if (auditList) {
      setAuditLogs(auditList.logs);
      setAuditTotal(auditList.total);
      auditRef.current = serialize(auditList);
    }
    const policyConfig = await fetchJson<PolicyConfig>(`${API_BASE_URL}/policy`);
    if (policyConfig) {
      setPolicy(policyConfig);
      policyRef.current = serialize(policyConfig);
      setPolicyForm({
        version: policyConfig.version,
        allow: policyConfig.allow_tool_scopes.join(", "),
        deny: policyConfig.deny_tool_scopes.join(", "),
        denyUsers: policyConfig.deny_users.join(", "),
        minConf: String(policyConfig.min_auto_approve_confidence ?? 0.8),
        rulesJson: JSON.stringify(policyConfig.rules || [], null, 2),
      });
    }
  }, [buildAuditQuery]);

  useEffect(() => {
    let fallbackInterval: number | null = null;
    let eventSource: EventSource | null = null;

    const startFallback = () => {
      if (fallbackInterval !== null) {
        return;
      }
      fallbackInterval = window.setInterval(() => {
        refresh();
      }, 5000);
    };

    try {
      eventSource = new EventSource(buildEventsUrl());
      eventSource.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data) as EventsPayload;
          if (payload.runs) {
            const nextRuns = serialize(payload.runs);
            if (nextRuns && nextRuns !== runsRef.current) {
              runsRef.current = nextRuns;
              setRuns(payload.runs);
            }
          }
          if (typeof payload.total === "number") {
            setTotal(payload.total);
          }
          if (payload.snapshots !== undefined) {
            const nextSnapshots = serialize(payload.snapshots);
            if (nextSnapshots !== snapshotsRef.current) {
              snapshotsRef.current = nextSnapshots;
              setSnapshots(payload.snapshots ?? null);
            }
          }
          if (payload.timeline?.events) {
            const nextTimeline = serialize(payload.timeline.events);
            if (nextTimeline !== timelineRef.current) {
              timelineRef.current = nextTimeline;
              setTimelineEvents(payload.timeline.events);
            }
          }
          if (payload.audit) {
            const nextAudit = serialize(payload.audit);
            if (nextAudit !== auditRef.current) {
              auditRef.current = nextAudit;
              setAuditLogs(payload.audit.logs ?? []);
              setAuditTotal(payload.audit.total ?? 0);
            }
          }
          if (payload.policy) {
            const nextPolicy = serialize(payload.policy);
            if (nextPolicy !== policyRef.current) {
              policyRef.current = nextPolicy;
              setPolicy(payload.policy);
              setPolicyForm({
                version: payload.policy.version,
                allow: payload.policy.allow_tool_scopes.join(", "),
                deny: payload.policy.deny_tool_scopes.join(", "),
                denyUsers: payload.policy.deny_users.join(", "),
                minConf: String(payload.policy.min_auto_approve_confidence ?? 0.8),
                rulesJson: JSON.stringify(payload.policy.rules || [], null, 2),
              });
            }
          }
        } catch {
          refresh();
        }
      };
      eventSource.onerror = () => {
        if (eventSource) {
          eventSource.close();
          eventSource = null;
        }
        startFallback();
      };
    } catch {
      startFallback();
    }

    return () => {
      if (eventSource) {
        eventSource.close();
      }
      if (fallbackInterval !== null) {
        window.clearInterval(fallbackInterval);
      }
    };
  }, [buildEventsUrl, refresh]);

  const latestRun = runs[0];
  const awaitingApproval = runs.filter(
    (run) => run.status === "awaiting_approval",
  );
  const orchestration = getOrchestrationState(latestRun);
  const costSummary = getRunCost(latestRun);
  const plan = orchestration?.["plan"] as Record<string, unknown> | undefined;
  const intent = (orchestration?.["intent"] as string) || "unknown";
  const risk = (orchestration?.["risk_level"] as string) || "unknown";
  const toolScope = (orchestration?.["tool_scope"] as string) || "unknown";
  const summary = formatActionSummary(orchestration);
  const recentRuns = useMemo(() => runs.slice(0, 5), [runs]);
  const recoveryEvents = useMemo(
    () =>
      auditLogs
        .filter((log) =>
          ["retry_attempt", "recovery_action"].includes(log.event_type),
        )
        .slice(0, 3),
    [auditLogs],
  );
  const latestExplanation = useMemo(() => {
    const match = [...timelineEvents]
      .reverse()
      .find((event) => event.payload?.["explanation"]);
    if (!match) {
      return "No policy explanation available yet.";
    }
    return String(match.payload["explanation"]);
  }, [timelineEvents]);
  const incidentRuns = useMemo(
    () =>
      runs.filter((run) => {
        const summaryText =
          String(
            (getOrchestrationState(run)?.["plan"] as Record<string, unknown>)?.[
              "summary"
            ] ?? "",
          ).toLowerCase() || "";
        return summaryText.includes("incident") || summaryText.includes("outage");
      }),
    [runs],
  );
  const filteredApprovals = useMemo(() => {
    const term = approvalFilter.trim().toLowerCase();
    if (!term) {
      return awaitingApproval;
    }
    return awaitingApproval.filter((run) => {
      const state = getOrchestrationState(run) || {};
      const summaryText = formatRunSummary(run).toLowerCase();
      const runId = run.run_id.toLowerCase();
      const intent = String(state["intent"] || "").toLowerCase();
      return (
        runId.includes(term) ||
        summaryText.includes(term) ||
        intent.includes(term)
      );
    });
  }, [awaitingApproval, approvalFilter]);
  const selectedRun = useMemo(
    () => runs.find((run) => run.run_id === selectedRunId),
    [runs, selectedRunId],
  );
  const completedCount = useMemo(
    () => runs.filter((run) => run.status === "completed").length,
    [runs],
  );
  const failedCount = useMemo(
    () => runs.filter((run) => run.status === "failed").length,
    [runs],
  );
  const runningCount = useMemo(
    () => runs.filter((run) => run.status === "running").length,
    [runs],
  );

  useEffect(() => {
    if (!selectedRunId && runs.length > 0) {
      setSelectedRunId(runs[0].run_id);
    }
  }, [runs, selectedRunId]);

  useEffect(() => {
    if (!selectedRunId) {
      setSelectedTimeline([]);
      setSelectedSnapshots(null);
      return;
    }
    (async () => {
      const timeline = await fetchJson<TimelineResponse>(
        `${API_BASE_URL}/runs/${selectedRunId}/timeline`,
      );
      if (timeline) {
        setSelectedTimeline(timeline.events);
      } else {
        setSelectedTimeline([]);
      }
      const snapshots = await fetchJson<SnapshotsResponse>(
        `${API_BASE_URL}/runs/${selectedRunId}/snapshots`,
      );
      if (snapshots) {
        setSelectedSnapshots(snapshots);
      } else {
        setSelectedSnapshots(null);
      }
    })();
  }, [selectedRunId]);

  const handleFilterChange = (
    key: keyof typeof auditFilters,
    value: string,
  ) => {
    setAuditFilters((prev) => ({ ...prev, [key]: value }));
  };

  const handlePolicySave = async () => {
    setPolicyStatus(null);
    let parsedRules: Array<Record<string, unknown>> = [];
    try {
      parsedRules = JSON.parse(policyForm.rulesJson || "[]") as Array<
        Record<string, unknown>
      >;
    } catch {
      setPolicyStatus("Rules JSON is invalid.");
      return;
    }
    const parsed: PolicyConfig = {
      version: policyForm.version || "v1",
      rules: parsedRules,
      allow_tool_scopes: policyForm.allow
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      deny_tool_scopes: policyForm.deny
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      deny_users: policyForm.denyUsers
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      min_auto_approve_confidence: Number(policyForm.minConf || 0.8),
    };
    try {
      const response = await fetch(`${API_BASE_URL}/policy`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parsed),
      });
      if (!response.ok) {
        const detail = await response.text();
        setPolicyStatus(`Save failed: ${detail}`);
        return;
      }
      const nextPolicy = (await response.json()) as PolicyConfig;
      setPolicy(nextPolicy);
      policyRef.current = serialize(nextPolicy);
      setPolicyStatus("Policy saved.");
    } catch {
      setPolicyStatus("Save failed due to network error.");
    }
  };

  const toggleApprovalSelection = (runId: string) => {
    setApprovalSelection((prev) => ({
      ...prev,
      [runId]: !prev[runId],
    }));
  };

  const submitDecision = async (runId: string, decision: "approve" | "reject") => {
    const response = await fetch(`${API_BASE_URL}/runs/${runId}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        decision,
        actor_id: "web:admin",
        actor_role: "admin",
        reason: "web_ui_bulk",
      }),
    });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(detail || "Request failed.");
    }
  };

  const handleBulkDecision = async (decision: "approve" | "reject") => {
    setBulkStatus(null);
    const selected = Object.entries(approvalSelection)
      .filter(([, value]) => value)
      .map(([runId]) => runId);
    if (selected.length === 0) {
      setBulkStatus("No runs selected.");
      return;
    }
    try {
      await Promise.all(selected.map((runId) => submitDecision(runId, decision)));
      setBulkStatus(`Bulk ${decision} submitted for ${selected.length} runs.`);
      setApprovalSelection({});
      refresh();
    } catch (error) {
      setBulkStatus(
        `Bulk ${decision} failed: ${(error as Error).message || "error"}`,
      );
    }
  };

  return (
    <div className="layout-shell">
      <header className="app-header">
        <div className="brand">
          <div className="brand-mark">AO</div>
          <div>
            <div className="mono">AgentOps</div>
            <div>Admin Control Plane</div>
          </div>
        </div>
        <div className="header-meta">
          <span className="badge">
            <span className="pulse" /> Live
          </span>
          <span className="pill">runs: {total}</span>
          <span className="pill">updated: {formatDate(latestRun?.updated_at)}</span>
          <button className="btn secondary" onClick={refresh}>
            Refresh
          </button>
        </div>
      </header>

      <div className="layout-body">
        <aside className="rail">
          <div className="rail-card">
            <div className="mono">Active run</div>
            <strong>{latestRun?.run_id || "no runs yet"}</strong>
            <div className="mono">{summary}</div>
            <div className="pill-row">
              <span className={statusTone(latestRun?.status)}>
                {latestRun?.status || "idle"}
              </span>
              <span className="pill">approvals: {awaitingApproval.length}</span>
            </div>
          </div>
          <nav className="rail-nav">
            <a href="#approvals">Approvals</a>
            <a href="#runs">Run Explorer</a>
            <a href="#signals">Signals</a>
            <a href="#recovery">Recovery</a>
            <a href="#policy">Policy</a>
            <a href="#audit">Audit</a>
          </nav>
          <div className="rail-card">
            <div className="mono">Intent</div>
            <div className="pill-row">
              <span className="pill">Intent: {intent}</span>
              <span className="pill">Risk: {risk}</span>
              <span className="pill">Scope: {toolScope}</span>
            </div>
          </div>
        </aside>

        <main className="content">
          <section id="approvals" className="card inbox">
            <div className="section-title">
              <h2>Approvals Inbox</h2>
              <span className="status warning">
                {awaitingApproval.length} pending
              </span>
            </div>
            <p className="section-sub">
              Review queued Jira writes, verify intent, and approve in bulk.
            </p>
            <div className="inbox-controls">
              <input
                className="input"
                placeholder="Search approvals by run, intent, or summary"
                value={approvalFilter}
                onChange={(event) => setApprovalFilter(event.target.value)}
              />
              <div className="inbox-actions">
                <button
                  className="btn"
                  onClick={() => handleBulkDecision("approve")}
                >
                  Approve selected
                </button>
                <button
                  className="btn secondary"
                  onClick={() => handleBulkDecision("reject")}
                >
                  Reject selected
                </button>
              </div>
              <div className="mono">
                Selected:{" "}
                {Object.values(approvalSelection).filter(Boolean).length}
              </div>
              {bulkStatus ? <span className="mono">{bulkStatus}</span> : null}
            </div>
            <div className="list">
              {filteredApprovals.length === 0 ? (
                <div className="list-item">
                  <div className="meta">
                    <strong>No approvals found</strong>
                    <div className="mono">Try adjusting the filter.</div>
                  </div>
                </div>
              ) : (
                filteredApprovals.map((run) => {
                  const runState = getOrchestrationState(run);
                  const runRisk =
                    (runState?.["risk_level"] as string) || "unknown";
                  const runScope =
                    (runState?.["tool_scope"] as string) || "unknown";
                  return (
                    <div className="list-item" key={run.run_id}>
                      <label className="checkbox">
                        <input
                          type="checkbox"
                          checked={!!approvalSelection[run.run_id]}
                          onChange={() => toggleApprovalSelection(run.run_id)}
                        />
                        <span />
                      </label>
                      <div className="meta">
                        <strong>{run.run_id}</strong>
                        <div className="mono">{formatRunSummary(run)}</div>
                        <div className="pill-row">
                          <span className="pill">risk: {runRisk}</span>
                          <span className="pill">scope: {runScope}</span>
                        </div>
                      </div>
                      <ApprovalActions runId={run.run_id} onDecision={refresh} />
                    </div>
                  );
                })
              )}
            </div>
          </section>

          <section id="runs" className="explorer-grid">
            <div className="card table-card">
              <div className="section-title">
                <h2>Run Explorer</h2>
                <span className="status">Latest {runs.length}</span>
              </div>
              <p className="section-sub">
                Click a run to inspect Slack intent, Jira status, and timeline.
              </p>
              <div className="table-controls">
                <input
                  className="input"
                  placeholder="Search runs"
                  value={runSearch}
                  onChange={(event) => setRunSearch(event.target.value)}
                />
              </div>
              <div className="table-wrap">
                <table className="run-table">
                  <thead>
                    <tr>
                      <th>Run</th>
                      <th>Intent</th>
                      <th>Status</th>
                      <th>Risk</th>
                      <th>Slack</th>
                      <th>Jira</th>
                      <th>Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs
                      .filter((run) => {
                        const term = runSearch.trim().toLowerCase();
                        if (!term) return true;
                        const state = getOrchestrationState(run) || {};
                        const summaryText = formatRunSummary(run).toLowerCase();
                        const runId = run.run_id.toLowerCase();
                        const intentText = String(state["intent"] || "").toLowerCase();
                        return (
                          runId.includes(term) ||
                          summaryText.includes(term) ||
                          intentText.includes(term)
                        );
                      })
                      .map((run) => {
                      const state = getOrchestrationState(run) || {};
                      const intentText = String(state["intent"] || "unknown");
                      const riskText = String(state["risk_level"] || "unknown");
                      return (
                        <tr
                          key={run.run_id}
                          className={
                            run.run_id === selectedRunId ? "active" : ""
                          }
                          onClick={() => setSelectedRunId(run.run_id)}
                        >
                          <td>{run.run_id}</td>
                          <td>{intentText}</td>
                          <td>
                            <span className={statusTone(run.status)}>
                              {run.status}
                            </span>
                          </td>
                          <td>{riskText}</td>
                          <td>{getSlackStatus(run)}</td>
                          <td>{getJiraStatus(run)}</td>
                          <td>{formatDate(run.updated_at)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="card drawer">
              <div className="section-title">
                <h2>Run Details</h2>
                <span className="status">
                  {selectedRun ? selectedRun.status : "idle"}
                </span>
              </div>
              <p className="section-sub">
                Run context, approval trail, and timeline events.
              </p>
              {selectedRun ? (
                <>
                  <div className="detail-hero">
                    <strong>{selectedRun.run_id}</strong>
                    <div className="mono">{formatRunSummary(selectedRun)}</div>
                    <div className="pill-row">
                      <span className="pill">
                        intent: {String(getOrchestrationState(selectedRun)?.["intent"] || "n/a")}
                      </span>
                      <span className="pill">
                        risk: {String(getOrchestrationState(selectedRun)?.["risk_level"] || "n/a")}
                      </span>
                      <span className="pill">
                        scope: {String(getOrchestrationState(selectedRun)?.["tool_scope"] || "n/a")}
                      </span>
                      <span className="pill">slack: {getSlackStatus(selectedRun)}</span>
                      <span className="pill">jira: {getJiraStatus(selectedRun)}</span>
                    </div>
                  </div>
                  <div className="meta">
                    <div className="mono">
                      Updated {formatDate(selectedRun.updated_at)}
                    </div>
                  </div>
                  <div className="stat-grid">
                    <div className="stat-row">
                      <span className="mono">tool_calls</span>
                      <strong>{selectedRun.tool_calls?.length ?? 0}</strong>
                    </div>
                    <div className="stat-row">
                      <span className="mono">approvals</span>
                      <strong>{selectedRun.approvals?.length ?? 0}</strong>
                    </div>
                    <div className="stat-row">
                      <span className="mono">slack status</span>
                      <strong>{getSlackStatus(selectedRun)}</strong>
                    </div>
                    <div className="stat-row">
                      <span className="mono">jira status</span>
                      <strong>{getJiraStatus(selectedRun)}</strong>
                    </div>
                    <div className="stat-row">
                      <span className="mono">pii detected</span>
                      <strong>
                        {String(
                          getOrchestrationState(selectedRun)?.["pii_detected"] ||
                            false,
                        )}
                      </strong>
                    </div>
                    <div className="stat-row">
                      <span className="mono">pii types</span>
                      <strong>
                        {(() => {
                          const types = getOrchestrationState(selectedRun)?.[
                            "pii_types"
                          ] as string[] | undefined;
                          if (!types || types.length === 0) return "n/a";
                          return types.join(", ");
                        })()}
                      </strong>
                    </div>
                  </div>
                  <div className="meta">
                    <div className="mono">
                      tools used{" "}
                      {(() => {
                        const calls = selectedRun.tool_calls || [];
                        if (!calls.length) return "n/a";
                        const counts = new Map<string, number>();
                        for (const call of calls) {
                          const name = call.tool_name || "unknown";
                          counts.set(name, (counts.get(name) || 0) + 1);
                        }
                        const rendered = Array.from(counts.entries()).map(
                          ([name, count]) => `${name} (${count})`,
                        );
                        const total = calls.length;
                        return `${rendered.join(", ")} · total ${total}`;
                      })()}
                    </div>
                  </div>
                  <div className="timeline">
                    {selectedTimeline.length > 0
                      ? selectedTimeline.map((event) => (
                          <div className="timeline-item" key={event.id}>
                            <span className="timeline-dot" />
                            <div>
                              <strong>{event.event_type.replace(/_/g, " ")}</strong>
                              <div className="mono">
                                {formatDate(event.created_at)}
                              </div>
                              <div className="mono">
                                {event.payload?.["message"]
                                  ? String(event.payload["message"])
                                  : ""}
                              </div>
                            </div>
                          </div>
                        ))
                      : (selectedSnapshots?.snapshots?.length ?? 0) > 0
                        ? selectedSnapshots!.snapshots.map((snapshot) => (
                            <div className="timeline-item" key={snapshot.id}>
                              <span className="timeline-dot" />
                              <div>
                                <strong>{snapshot.node}</strong>
                                <div className="mono">
                                  {formatDate(snapshot.created_at)}
                                </div>
                              </div>
                            </div>
                          ))
                        : (
                            <div className="list-item">
                              <div className="meta">
                                <strong>No timeline data</strong>
                                <div className="mono">Select another run.</div>
                              </div>
                            </div>
                          )}
                  </div>
                </>
              ) : (
                <div className="list-item">
                  <div className="meta">
                    <strong>Select a run</strong>
                    <div className="mono">Click a row to view details.</div>
                  </div>
                </div>
              )}
            </div>
          </section>

          <section id="signals" className="grid grid-3 section">
            <div className="card">
              <div className="section-title">
                <h2>System Signals</h2>
                <span className="status">Healthy</span>
              </div>
              <p className="section-sub">
                At-a-glance health and throughput for today.
              </p>
              <div className="stat-grid">
                <div className="stat-row">
                  <span className="mono">tool_calls</span>
                  <strong>{latestRun?.tool_calls?.length ?? 0}</strong>
                </div>
                <div className="stat-row">
                  <span className="mono">approval_required</span>
                  <strong>
                    {(getOrchestrationState(latestRun)?.["approval_required"] as
                      boolean)
                      ? "yes"
                      : "no"}
                  </strong>
                </div>
                <div className="stat-row">
                  <span className="mono">latest_status</span>
                  <strong>{latestRun?.status || "idle"}</strong>
                </div>
              </div>
            </div>
            <div className="card">
              <div className="section-title">
                <h2>Recent Runs</h2>
                <span className="status">Last 5</span>
              </div>
              <p className="section-sub">
                Quick pulse on completed, running, and failed workflows.
              </p>
              <div className="list">
                {recentRuns.length === 0 ? (
                  <div className="list-item">
                    <div className="meta">
                      <strong>No runs yet</strong>
                      <div className="mono">
                        Start in Slack to populate history.
                      </div>
                    </div>
                  </div>
                ) : (
                  recentRuns.map((run) => (
                    <div className="list-item" key={run.run_id}>
                      <div className="meta">
                        <strong>{run.run_id}</strong>
                        <div className="mono">{formatRunSummary(run)}</div>
                        <div className="mono">
                          Updated {formatDate(run.updated_at)}
                        </div>
                      </div>
                      <span className={statusTone(run.status)}>{run.status}</span>
                    </div>
                  ))
                )}
              </div>
            </div>
            <div className="card">
              <div className="section-title">
                <h2>Audit Snapshot</h2>
                <span className="status">Immutable</span>
              </div>
              <p className="section-sub">
                Aggregates across the last 20 runs.
              </p>
              <div className="stat-grid">
                <div className="stat-row">
                  <span className="mono">total_runs</span>
                  <strong>{total}</strong>
                </div>
                <div className="stat-row">
                  <span className="mono">open_approvals</span>
                  <strong>{awaitingApproval.length}</strong>
                </div>
                <div className="stat-row">
                  <span className="mono">latest_run</span>
                  <strong>{latestRun?.run_id || "none"}</strong>
                </div>
                <div className="stat-row">
                  <span className="mono">running</span>
                  <strong>{runningCount}</strong>
                </div>
                <div className="stat-row">
                  <span className="mono">completed</span>
                  <strong>{completedCount}</strong>
                </div>
                <div className="stat-row">
                  <span className="mono">failed</span>
                  <strong>{failedCount}</strong>
                </div>
              </div>
            </div>
          </section>

          <section id="recovery" className="grid grid-2 section">
            <div className="card">
              <div className="section-title">
                <h2>Recovery Center</h2>
                <span className="status">events: {recoveryEvents.length}</span>
              </div>
              <p className="section-sub">
                Retries, escalations, and error telemetry.
              </p>
              <div className="list">
                {recoveryEvents.length === 0 ? (
                  <div className="list-item">
                    <div className="meta">
                      <strong>No recovery actions</strong>
                      <div className="mono">All workflows are stable.</div>
                    </div>
                  </div>
                ) : (
                  recoveryEvents.map((log) => {
                    const detail = log.detail || {};
                    const attempt = detail["attempt"] as number | undefined;
                    const action = detail["action"] as string | undefined;
                    const error = detail["error"] as string | undefined;
                    return (
                      <div className="list-item" key={log.id}>
                        <div className="meta">
                          <strong>{log.event_type}</strong>
                          <div className="mono">run: {log.run_id}</div>
                          <div className="mono">
                            {attempt !== undefined
                              ? `attempt: ${attempt}`
                              : `action: ${action || "n/a"}`}{" "}
                            · {error ? `error: ${error}` : "error: n/a"}
                          </div>
                        </div>
                        <span className="mono">{formatDate(log.created_at)}</span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
            <div className="card">
              <div className="section-title">
                <h2>Cost Monitor</h2>
                <span className="status">tool calls</span>
              </div>
              <p className="section-sub">
                Cost and provider breakdown for latest run.
              </p>
              <div className="stat-grid">
                <div className="stat-row">
                  <span className="mono">latest_tool</span>
                  <strong>
                    {auditLogs.find((log) => log.event_type === "tool_call")?.detail?.[
                      "tool"
                    ] || "n/a"}
                  </strong>
                </div>
                <div className="stat-row">
                  <span className="mono">latest_cost</span>
                  <strong>
                    {(() => {
                      const cost = auditLogs.find(
                        (log) => log.event_type === "tool_call",
                      )?.detail?.["cost_actual"] as number | undefined;
                      return cost !== undefined ? cost.toFixed(4) : "n/a";
                    })()}
                  </strong>
                </div>
                <div className="stat-row">
                  <span className="mono">total_cost</span>
                  <strong>
                    {costSummary?.total !== null
                      ? costSummary!.total!.toFixed(4)
                      : "n/a"}
                  </strong>
                </div>
                <div className="stat-row">
                  <span className="mono">provider</span>
                  <strong>
                    {auditLogs.find((log) => log.event_type === "tool_call")?.detail?.[
                      "provider"
                    ] || "n/a"}
                  </strong>
                </div>
              </div>
            </div>
          </section>

          <section id="policy" className="grid grid-2 section">
            <div className="card">
              <div className="section-title">
                <h2>Policy Editor</h2>
                <span className="status">active</span>
              </div>
              <p className="section-sub">
                Configure approvals, risk thresholds, and deny/allow lists.
              </p>
              <div className="form-grid">
                <label className="field">
                  <span className="mono">Version</span>
                  <input
                    className="input"
                    value={policyForm.version}
                    onChange={(event) =>
                      setPolicyForm((prev) => ({
                        ...prev,
                        version: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="field">
                  <span className="mono">Min auto approve confidence</span>
                  <input
                    className="input"
                    type="number"
                    step="0.01"
                    value={policyForm.minConf}
                    onChange={(event) =>
                      setPolicyForm((prev) => ({
                        ...prev,
                        minConf: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="field">
                  <span className="mono">Allow tool scopes</span>
                  <input
                    className="input"
                    value={policyForm.allow}
                    onChange={(event) =>
                      setPolicyForm((prev) => ({
                        ...prev,
                        allow: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="field">
                  <span className="mono">Deny tool scopes</span>
                  <input
                    className="input"
                    value={policyForm.deny}
                    onChange={(event) =>
                      setPolicyForm((prev) => ({
                        ...prev,
                        deny: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="field">
                  <span className="mono">Deny users</span>
                  <input
                    className="input"
                    value={policyForm.denyUsers}
                    onChange={(event) =>
                      setPolicyForm((prev) => ({
                        ...prev,
                        denyUsers: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="field full">
                  <span className="mono">Rules JSON</span>
                  <textarea
                    className="input"
                    value={policyForm.rulesJson}
                    onChange={(event) =>
                      setPolicyForm((prev) => ({
                        ...prev,
                        rulesJson: event.target.value,
                      }))
                    }
                  />
                </label>
                <div className="field full">
                  <button className="btn" onClick={handlePolicySave}>
                    Save policy
                  </button>
                  {policyStatus ? <span className="mono">{policyStatus}</span> : null}
                </div>
              </div>
            </div>
            <div className="card">
              <div className="section-title">
                <h2>Policy Snapshot</h2>
                <span className="status">live</span>
              </div>
              <p className="section-sub">
                Current active policy deployed across agents.
              </p>
              <div className="list">
                <div className="list-item">
                  <div className="meta">
                    <strong>Version</strong>
                    <div className="mono">{policy?.version || "unknown"}</div>
                  </div>
                  <span className="mono">
                    min_conf: {policy?.min_auto_approve_confidence ?? "n/a"}
                  </span>
                </div>
                <div className="list-item">
                  <div className="meta">
                    <strong>Allow tool scopes</strong>
                    <div className="mono">
                      {(policy?.allow_tool_scopes || []).join(", ") || "none"}
                    </div>
                  </div>
                </div>
                <div className="list-item">
                  <div className="meta">
                    <strong>Deny tool scopes</strong>
                    <div className="mono">
                      {(policy?.deny_tool_scopes || []).join(", ") || "none"}
                    </div>
                  </div>
                </div>
                <div className="list-item">
                  <div className="meta">
                    <strong>Deny users</strong>
                    <div className="mono">
                      {(policy?.deny_users || []).join(", ") || "none"}
                    </div>
                  </div>
                </div>
                <div className="list-item">
                  <div className="meta">
                    <strong>Rules</strong>
                    <div className="mono">
                      {policy?.rules?.length ? policy.rules.length : "none"}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section id="audit" className="card section">
            <div className="section-title">
              <h2>Audit Log</h2>
              <span className="status">entries: {auditTotal}</span>
            </div>
            <p className="section-sub">
              Filter by actor, tool, status, or run_id.
            </p>
            <div className="list">
              <div className="list-item">
                <div className="meta" style={{ width: "100%" }}>
                  <div className="mono">Filters</div>
                  <div className="hero-actions">
                    <input
                      className="input"
                      placeholder="run_id"
                      value={auditFilters.runId}
                      onChange={(event) =>
                        handleFilterChange("runId", event.target.value)
                      }
                    />
                    <input
                      className="input"
                      placeholder="event_type"
                      value={auditFilters.eventType}
                      onChange={(event) =>
                        handleFilterChange("eventType", event.target.value)
                      }
                    />
                    <input
                      className="input"
                      placeholder="actor"
                      value={auditFilters.actor}
                      onChange={(event) =>
                        handleFilterChange("actor", event.target.value)
                      }
                    />
                    <input
                      className="input"
                      placeholder="tool"
                      value={auditFilters.tool}
                      onChange={(event) =>
                        handleFilterChange("tool", event.target.value)
                      }
                    />
                    <input
                      className="input"
                      placeholder="status"
                      value={auditFilters.status}
                      onChange={(event) =>
                        handleFilterChange("status", event.target.value)
                      }
                    />
                    <button className="btn secondary" onClick={refresh}>
                      Apply
                    </button>
                  </div>
                </div>
              </div>
              {auditLogs.length === 0 ? (
                <div className="list-item">
                  <div className="meta">
                    <strong>No audit entries found</strong>
                    <div className="mono">Adjust filters or trigger a workflow.</div>
                  </div>
                </div>
              ) : (
                auditLogs.map((log) => {
                  const detail = log.detail || {};
                  const tool = detail["tool"] as string | undefined;
                  const status = detail["status"] as string | undefined;
                  const cost = detail["cost_actual"] as number | undefined;
                  const provider = detail["provider"] as string | undefined;
                  return (
                    <div className="list-item" key={log.id}>
                      <div className="meta">
                        <strong>{log.event_type}</strong>
                        <div className="mono">
                          run: {log.run_id} · actor: {log.actor || "system"}
                        </div>
                        <div className="mono">
                          {tool ? `tool: ${tool}` : "tool: n/a"} ·{" "}
                          {status ? `status: ${status}` : "status: n/a"} ·{" "}
                          {provider ? `provider: ${provider}` : "provider: n/a"} ·{" "}
                          {cost !== undefined
                            ? `cost: ${cost.toFixed(4)}`
                            : "cost: n/a"}
                        </div>
                      </div>
                      <span className="mono">{formatDate(log.created_at)}</span>
                    </div>
                  );
                })
              )}
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
