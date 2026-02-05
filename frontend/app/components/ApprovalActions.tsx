"use client";

import { useState } from "react";

type Props = {
  runId: string | null;
  disabled?: boolean;
  onDecision?: () => void;
};

export default function ApprovalActions({ runId, disabled, onDecision }: Props) {
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const apiBase =
    process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

  async function submitDecision(decision: "approve" | "reject") {
    if (!runId) {
      return;
    }
    setIsSubmitting(true);
    setError(null);
    try {
      const response = await fetch(`${apiBase}/runs/${runId}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          actor_id: "web:admin",
          actor_role: "admin",
          reason: "web_ui",
        }),
      });
      if (!response.ok) {
        const detail = await response.text();
        setError(detail ? detail : "Request failed. Check backend logs.");
        return;
      }
      if (onDecision) {
        onDecision();
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  const isDisabled = !runId || disabled || isSubmitting;

  return (
    <div className="action-row">
      <button
        className="btn"
        disabled={isDisabled}
        onClick={() => submitDecision("approve")}
      >
        {isSubmitting ? "Approving..." : "Approve Jira Write"}
      </button>
      <button
        className="btn secondary"
        disabled={isDisabled}
        onClick={() => submitDecision("reject")}
      >
        {isSubmitting ? "Rejecting..." : "Request Changes"}
      </button>
      {error ? <span className="mono">{error}</span> : null}
    </div>
  );
}
