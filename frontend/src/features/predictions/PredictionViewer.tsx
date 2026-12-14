import { DataTable } from "@/components/data/DataTable";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { Panel } from "@/components/layout/Panel";
import type { PredictionRecord } from "@/types/api";

export interface PredictionViewerProps {
  predictions: readonly PredictionRecord[];
}

function statusTone(status: PredictionRecord["status"]) {
  if (status === "evaluated") return "nominal";
  if (status === "invalidated") return "fault";
  if (status === "unresolved") return "warning";
  return "active";
}

/** Virtualized prediction outcome table distinguishing evaluated, pending, unresolved, and invalidated items. */
export function PredictionViewer({ predictions }: PredictionViewerProps) {
  return (
    <Panel title={`Recorded Predictions (${predictions.length})`} padding="none">
      <DataTable
        rows={predictions.slice().reverse()}
        getRowKey={(r) => r.prediction_id}
        maxHeightClass="h-72"
        emptyMessage="No participant predictions recorded yet"
        columns={[
          {
            key: "ticks",
            header: "Ticks",
            width: "w-20",
            render: (r) => (
              <span className="font-mono text-ink-secondary">
                {r.created_tick}-&gt;{r.target_tick}
              </span>
            ),
          },
          {
            key: "target",
            header: "Target",
            width: "w-44",
            render: (r) => (
              <span className="font-mono text-ink">
                {r.spec.component_id}.{r.spec.property_name}
              </span>
            ),
          },
          {
            key: "kind",
            header: "Kind",
            width: "w-24",
            render: (r) => <span className="font-mono text-xs">{r.spec.kind}</span>,
          },
          {
            key: "expected",
            header: "Expected",
            align: "right",
            render: (r) => <span className="font-mono">{String(r.spec.expected_value)}</span>,
          },
          {
            key: "actual",
            header: "Actual",
            align: "right",
            render: (r) => (
              <span className="font-mono">
                {r.actual_value !== null ? String(r.actual_value) : "—"}
              </span>
            ),
          },
          {
            key: "outcome",
            header: "Outcome",
            width: "w-28",
            render: (r) => {
              if (r.status === "evaluated") {
                return (
                  <StatusIndicator
                    compact
                    tone={r.correct ? "nominal" : "fault"}
                    label={
                      r.error !== null
                        ? `err ${r.error.toFixed(2)}`
                        : r.correct
                          ? "correct"
                          : "incorrect"
                    }
                  />
                );
              }
              return <StatusIndicator compact tone={statusTone(r.status)} label={r.status} />;
            },
          },
          {
            key: "conf",
            header: "Conf",
            width: "w-14",
            align: "right",
            render: (r) => (
              <span className="font-mono text-ink-muted">
                {r.spec.confidence !== null ? r.spec.confidence.toFixed(2) : "—"}
              </span>
            ),
          },
        ]}
      />
    </Panel>
  );
}
