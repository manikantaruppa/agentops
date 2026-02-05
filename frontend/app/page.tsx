import DashboardClient from "./components/DashboardClient";

type RunState = {
  run_id: string;
  status: string;
  current_node?: string | null;
  created_at: string;
  updated_at: string;
  data?: Record<string, unknown>;
  tool_calls?: unknown[];
};

type RunListResponse = {
  runs: RunState[];
  total: number;
  limit: number;
  offset: number;
};

type SnapshotsResponse = {
  run_id: string;
  snapshots: { id: number; node: string; created_at: string }[];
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

export default async function HomePage() {
  const runList = await fetchJson<RunListResponse>(
    `${API_BASE_URL}/runs?limit=20&offset=0`,
  );
  const runs = runList?.runs ?? [];
  const latestRun = runs[0];
  const snapshots = latestRun
    ? await fetchJson<SnapshotsResponse>(
        `${API_BASE_URL}/runs/${latestRun.run_id}/snapshots`,
      )
    : null;

  return (
    <main className="app-shell">
      <DashboardClient
        initialRuns={runs}
        initialTotal={runList?.total ?? 0}
        initialSnapshots={snapshots}
      />
    </main>
  );
}
