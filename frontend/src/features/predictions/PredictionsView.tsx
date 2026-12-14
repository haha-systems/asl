import { useState } from "react";
import { DataTable } from "@/components/data/DataTable";
import { Metric } from "@/components/data/Metric";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { TimeSeriesChart } from "@/components/data/TimeSeriesChart";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Select } from "@/components/inputs/Select";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import type {
  BaselinePredictionRecord,
  PredictionRecord,
  PredictionsSummary,
  TargetMetricGroup,
} from "@/types/api";
import { PredictionViewer } from "./PredictionViewer";

export interface PredictionsViewProps {
  summary: PredictionsSummary | null;
  predictions: readonly PredictionRecord[];
  baselinePredictions?: readonly BaselinePredictionRecord[];
  predictionFeedbackPolicy?: string;
  interventionTicks?: readonly number[];
}

function fmtPct(v: number | null | undefined): string | null {
  return v !== null && v !== undefined && Number.isFinite(v) ? `${(v * 100).toFixed(1)}%` : null;
}

function fmtNum(v: number | null | undefined, digits = 3): string {
  return v !== null && v !== undefined && Number.isFinite(v) ? v.toFixed(digits) : "—";
}

function groupKey(g: TargetMetricGroup): string {
  return `${g.component_id}.${g.property_name}:h${g.horizon_ticks}`;
}

/** Per-quantity prediction accuracy, causal baseline comparison, coverage, and intervention split view. */
export function PredictionsView({
  summary,
  predictions,
  baselinePredictions = [],
  predictionFeedbackPolicy = "disabled",
  interventionTicks = [],
}: PredictionsViewProps) {
  const byTarget = summary?.by_target ?? [];
  const [selectedTargetKey, setSelectedTargetKey] = useState<string>("");

  if (!summary) {
    return (
      <EmptyState
        title="No Prediction Data"
        description="Select or start an experiment to inspect pre-execution predictions, baselines, and outcomes."
      />
    );
  }

  const activeGroup =
    byTarget.find((g) => groupKey(g) === selectedTargetKey) ?? byTarget[0] ?? null;

  const modelErrorPoints = activeGroup
    ? predictions
        .filter(
          (p) =>
            p.status === "evaluated" &&
            p.error !== null &&
            p.evaluated_tick !== null &&
            p.spec.component_id === activeGroup.component_id &&
            p.spec.property_name === activeGroup.property_name &&
            p.spec.horizon_ticks === activeGroup.horizon_ticks,
        )
        .map((p) => ({ x: p.evaluated_tick as number, y: p.error as number }))
    : predictions
        .filter((p) => p.status === "evaluated" && p.error !== null && p.evaluated_tick !== null)
        .map((p) => ({ x: p.evaluated_tick as number, y: p.error as number }));

  const persistenceErrorPoints = activeGroup
    ? baselinePredictions
        .filter(
          (b) =>
            b.baseline_name === "persistence" &&
            b.status === "evaluated" &&
            b.error !== null &&
            b.evaluated_tick !== null &&
            b.component_id === activeGroup.component_id &&
            b.property_name === activeGroup.property_name &&
            b.horizon_ticks === activeGroup.horizon_ticks,
        )
        .map((b) => ({ x: b.evaluated_tick as number, y: b.error as number }))
    : [];

  const linearErrorPoints = activeGroup
    ? baselinePredictions
        .filter(
          (b) =>
            b.baseline_name === "linear_extrapolation" &&
            b.status === "evaluated" &&
            b.error !== null &&
            b.evaluated_tick !== null &&
            b.component_id === activeGroup.component_id &&
            b.property_name === activeGroup.property_name &&
            b.horizon_ticks === activeGroup.horizon_ticks,
        )
        .map((b) => ({ x: b.evaluated_tick as number, y: b.error as number }))
    : [];

  const accuracyPoints = (activeGroup
    ? predictions.filter(
        (p) =>
          p.status === "evaluated" &&
          p.correct !== null &&
          p.evaluated_tick !== null &&
          p.spec.component_id === activeGroup.component_id &&
          p.spec.property_name === activeGroup.property_name &&
          p.spec.horizon_ticks === activeGroup.horizon_ticks,
      )
    : predictions.filter(
        (p) => p.status === "evaluated" && p.correct !== null && p.evaluated_tick !== null,
      )
  ).map((p) => ({
    x: p.evaluated_tick as number,
    y: p.correct ? 1 : 0,
  }));

  const targetRows = byTarget.map((g) => ({
    id: groupKey(g),
    group: g,
  }));

  return (
    <Stack gap="3">
      <Row justify="between" wrap>
        <Caption mono>
          Feedback Policy: {predictionFeedbackPolicy} · Missing/Invalid/Duplicate:{" "}
          {summary.missing ?? 0}/{summary.invalid ?? 0}/{summary.duplicate ?? 0}
        </Caption>
        <StatusIndicator
          compact
          tone={predictionFeedbackPolicy === "resolved_outcomes" ? "active" : "neutral"}
          label={`feedback: ${predictionFeedbackPolicy}`}
        />
      </Row>

      <Grid cols={6} gap="2">
        <Metric
          label="Coverage (Eval / Exp)"
          value={
            summary.coverage !== undefined && summary.coverage !== null
              ? `${(summary.coverage * 100).toFixed(1)}%`
              : `${summary.evaluated}/${summary.total}`
          }
          subtext={`${summary.evaluated}/${summary.expected_count ?? summary.total} slots · ${summary.missing ?? 0} missing`}
        />
        <Metric
          label="Abstention Rate"
          value={fmtPct(summary.abstention_rate) ?? "0.0%"}
          subtext={`${summary.abstained ?? 0} abstained`}
        />
        <Metric
          label="Single-Unit MAE"
          value={summary.mean_absolute_error}
          precision={3}
          subtext={
            summary.mae_suppressed_mixed_units
              ? "Suppressed (mixed physical units)"
              : summary.mean_absolute_error === null
                ? "Insufficient numerical data"
                : undefined
          }
        />
        <Metric
          label="Within Tol / Exact"
          value={
            summary.within_tolerance_rate !== undefined && summary.within_tolerance_rate !== null
              ? `${fmtPct(summary.within_tolerance_rate)} / ${fmtPct(summary.exact_match_rate) ?? "—"}`
              : null
          }
          subtext={`Dir acc: ${fmtPct(summary.directional_accuracy) ?? "—"}`}
        />
        <Metric
          label="Pre / Post Fault Acc"
          value={
            summary.before_intervention_accuracy !== null ||
            summary.after_intervention_accuracy !== null
              ? `${fmtPct(summary.before_intervention_accuracy) ?? "—"} / ${fmtPct(summary.after_intervention_accuracy) ?? "—"}`
              : null
          }
          subtext="Before vs After intervention"
        />
        <Metric
          label="Unresolved / Invalid"
          value={`${summary.unresolved}/${summary.invalidated + (summary.invalid ?? 0)}`}
          tone={
            summary.invalidated > 0 || summary.unresolved > 0 || (summary.missing ?? 0) > 0
              ? "warning"
              : "primary"
          }
        />
      </Grid>

      <Panel
        title={`Metrics by Physical Quantity & Horizon (${byTarget.length})`}
        padding="none"
        actions={
          byTarget.length > 0 ? (
            <div className="w-60">
              <Select
                aria-label="Inspect quantity chart"
                value={activeGroup ? groupKey(activeGroup) : ""}
                onChange={(e) => setSelectedTargetKey(e.target.value)}
                options={byTarget.map((g) => ({
                  value: groupKey(g),
                  label: `${g.component_id}.${g.property_name} (${g.unit || g.kind}, h=${g.horizon_ticks})`,
                }))}
              />
            </div>
          ) : null
        }
      >
        <DataTable
          rows={targetRows}
          getRowKey={(r) => r.id}
          maxHeightClass="h-48"
          emptyMessage="No target groups evaluated yet"
          columns={[
            {
              key: "target",
              header: "Quantity (Unit / Horizon)",
              width: "w-48",
              render: ({ group: g }) => (
                <span className="font-mono text-ink">
                  {g.component_id}.{g.property_name} ({g.unit || g.kind}, h={g.horizon_ticks})
                </span>
              ),
            },
            {
              key: "cov",
              header: "Cov / Abs / Miss",
              width: "w-28",
              render: ({ group: g }) => (
                <span className="font-mono text-xs">
                  {fmtPct(g.model.coverage) ?? "—"} / {fmtPct(g.model.abstention_rate) ?? "0%"} /{" "}
                  {g.model.missing_count}
                </span>
              ),
            },
            {
              key: "model_err",
              header: "Model MAE / RMSE / Bias",
              render: ({ group: g }) => (
                <span className="font-mono text-xs">
                  {fmtNum(g.model.mae)} / {fmtNum(g.model.rmse)} / {fmtNum(g.model.mean_signed_error)}
                </span>
              ),
            },
            {
              key: "pers",
              header: "Persist MAE (Rel Imp)",
              render: ({ group: g }) => (
                <span className="font-mono text-xs text-ink-secondary">
                  {fmtNum(g.baselines.persistence.mae)} (
                  {fmtPct(g.baselines.persistence.relative_mae_improvement) ?? "—"})
                </span>
              ),
            },
            {
              key: "lin",
              header: "Linear MAE (Rel Imp)",
              render: ({ group: g }) => (
                <span className="font-mono text-xs text-ink-secondary">
                  {g.baselines.linear_extrapolation.evaluated_count === 0
                    ? "unavail"
                    : `${fmtNum(g.baselines.linear_extrapolation.mae)} (${fmtPct(g.baselines.linear_extrapolation.relative_mae_improvement) ?? "—"})`}
                </span>
              ),
            },
            {
              key: "split",
              header: "Pre / Post Tol%",
              width: "w-28",
              render: ({ group: g }) => (
                <span className="font-mono text-xs">
                  {fmtPct(g.before_intervention?.model.within_tolerance_rate) ?? "—"} /{" "}
                  {fmtPct(g.after_intervention?.model.within_tolerance_rate) ?? "—"}
                </span>
              ),
            },
          ]}
        />
      </Panel>

      <Grid cols={2} gap="3">
        <TimeSeriesChart
          title={
            activeGroup
              ? `Absolute Error: ${activeGroup.component_id}.${activeGroup.property_name}`
              : "Prediction Error Over Time"
          }
          unit={activeGroup?.unit}
          markers={interventionTicks.map((x) => ({ x, label: `Int@${x}` }))}
          series={[
            {
              id: "model_err",
              label: "Model Error",
              tone: "warning",
              points: modelErrorPoints,
            },
            {
              id: "pers_err",
              label: "Persistence",
              tone: "secondary",
              dashed: true,
              points: persistenceErrorPoints,
            },
            {
              id: "lin_err",
              label: "Linear",
              tone: "nominal",
              dashed: true,
              points: linearErrorPoints,
            },
          ]}
        />
        <TimeSeriesChart
          title={
            activeGroup
              ? `Within Tolerance Hit Rate: ${activeGroup.component_id}.${activeGroup.property_name}`
              : "Evaluated Binary Hit Rate (0/1)"
          }
          markers={interventionTicks.map((x) => ({ x, label: `Int@${x}` }))}
          series={[
            {
              id: "acc",
              label: "Within Tol (1=yes)",
              tone: "nominal",
              points: accuracyPoints,
            },
          ]}
        />
      </Grid>

      <PredictionViewer
        predictions={predictions}
        baselinePredictions={baselinePredictions}
      />

      <Panel title="Confidence Calibration">
        {summary.calibration_bins && summary.calibration_bins.length > 0 ? (
          <DataTable
            rows={summary.calibration_bins}
            getRowKey={(b) => b.bin_label}
            maxHeightClass="h-44"
            columns={[
              { key: "bin", header: "Confidence Bin", render: (b) => <span className="font-mono">{b.bin_label}</span> },
              { key: "count", header: "Samples", align: "right", render: (b) => <span className="font-mono">{b.count}</span> },
              { key: "mean_conf", header: "Mean Confidence", align: "right", render: (b) => <span className="font-mono">{(b.mean_confidence * 100).toFixed(1)}%</span> },
              { key: "acc", header: "Observed Accuracy", align: "right", render: (b) => <span className="font-mono">{(b.accuracy * 100).toFixed(1)}%</span> },
            ]}
          />
        ) : (
          <EmptyState
            title="Calibration Not Available"
            description="Requires at least 5 evaluated predictions with numeric confidence scores. Missing calibration is never fabricated."
          />
        )}
      </Panel>
    </Stack>
  );
}
