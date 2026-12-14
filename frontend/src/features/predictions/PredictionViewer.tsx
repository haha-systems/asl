import { useMemo } from "react";
import { DataTable } from "@/components/data/DataTable";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { Panel } from "@/components/layout/Panel";
import type { BaselinePredictionRecord, PredictionRecord, PropertyValue } from "@/types/api";

export interface PredictionViewerProps {
  predictions: readonly PredictionRecord[];
  baselinePredictions?: readonly BaselinePredictionRecord[];
}

function statusTone(status: PredictionRecord["status"]) {
  if (status === "evaluated") return "nominal";
  if (status === "missing" || status === "invalid" || status === "duplicate" || status === "invalidated") {
    return "fault";
  }
  if (status === "abstained" || status === "unresolved") return "warning";
  return "active";
}

function fmtVal(val: PropertyValue | null | undefined): string {
  if (val === null || val === undefined) return "—";
  if (typeof val === "number") {
    return Number.isInteger(val) ? String(val) : val.toFixed(4).replace(/\.?0+$/, "");
  }
  return String(val);
}

/** Virtualized prediction outcome table comparing model predictions with causal baselines. */
export function PredictionViewer({
  predictions,
  baselinePredictions = [],
}: PredictionViewerProps) {
  const baselineIndex = useMemo(() => {
    const map = new Map<string, { persistence?: BaselinePredictionRecord; linear?: BaselinePredictionRecord }>();
    for (const b of baselinePredictions) {
      const key = `${b.created_tick}:${b.target_tick}:${b.component_id}:${b.property_name}:${b.horizon_ticks}`;
      const existing = map.get(key) ?? {};
      if (b.baseline_name === "persistence") existing.persistence = b;
      else if (b.baseline_name === "linear_extrapolation") existing.linear = b;
      map.set(key, existing);
    }
    return map;
  }, [baselinePredictions]);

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
            width: "w-18",
            render: (r) => (
              <span className="font-mono text-ink-secondary">
                {r.created_tick}-&gt;{r.target_tick}
              </span>
            ),
          },
          {
            key: "target",
            header: "Target / Unit",
            width: "w-44",
            render: (r) => (
              <span className="font-mono text-ink">
                {r.spec.component_id}.{r.spec.property_name}
                {r.unit ? ` (${r.unit})` : ""}
              </span>
            ),
          },
          {
            key: "expected",
            header: "Model",
            align: "right",
            render: (r) => (
              <span className="font-mono">
                {r.status === "abstained" ? "abstain" : fmtVal(r.spec.expected_value)}
              </span>
            ),
          },
          {
            key: "persistence",
            header: "Persist",
            align: "right",
            render: (r) => {
              const key = `${r.created_tick}:${r.target_tick}:${r.spec.component_id}:${r.spec.property_name}:${r.spec.horizon_ticks}`;
              const pers = baselineIndex.get(key)?.persistence;
              return (
                <span className="font-mono text-ink-secondary">
                  {pers ? (pers.status === "unavailable" ? "N/A" : fmtVal(pers.expected_value)) : "—"}
                </span>
              );
            },
          },
          {
            key: "linear",
            header: "Linear",
            align: "right",
            render: (r) => {
              const key = `${r.created_tick}:${r.target_tick}:${r.spec.component_id}:${r.spec.property_name}:${r.spec.horizon_ticks}`;
              const lin = baselineIndex.get(key)?.linear;
              return (
                <span className="font-mono text-ink-secondary">
                  {lin ? (lin.status === "unavailable" ? "unavail" : fmtVal(lin.expected_value)) : "—"}
                </span>
              );
            },
          },
          {
            key: "actual",
            header: "Actual",
            align: "right",
            render: (r) => <span className="font-mono">{fmtVal(r.actual_value)}</span>,
          },
          {
            key: "outcome",
            header: "Outcome",
            width: "w-32",
            render: (r) => {
              if (r.status === "evaluated") {
                const tag = r.exact_match
                  ? "exact"
                  : r.error !== null
                    ? `err ${r.error.toFixed(3)}`
                    : r.correct
                      ? "tol ok"
                      : "miss";
                return (
                  <StatusIndicator
                    compact
                    tone={r.correct ? "nominal" : "fault"}
                    label={tag}
                  />
                );
              }
              return <StatusIndicator compact tone={statusTone(r.status)} label={r.status} />;
            },
          },
        ]}
      />
    </Panel>
  );
}
