import { DataTable } from "@/components/data/DataTable";
import { Metric } from "@/components/data/Metric";
import { TimeSeriesChart } from "@/components/data/TimeSeriesChart";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import type { PredictionRecord, PredictionsSummary } from "@/types/api";
import { PredictionViewer } from "./PredictionViewer";

export interface PredictionsViewProps {
  summary: PredictionsSummary | null;
  predictions: readonly PredictionRecord[];
  interventionTicks?: readonly number[];
}

function fmtPct(v: number | null): string | null {
  return v !== null && Number.isFinite(v) ? `${(v * 100).toFixed(1)}%` : null;
}

/** Prediction accuracy, numerical error trajectory, pre/post-intervention split, and calibration view. */
export function PredictionsView({
  summary,
  predictions,
  interventionTicks = [],
}: PredictionsViewProps) {
  if (!summary) {
    return (
      <EmptyState
        title="No Prediction Data"
        description="Select or start an experiment to inspect pre-execution predictions and outcomes."
      />
    );
  }

  const numericalErrors = predictions
    .filter((p) => p.status === "evaluated" && p.error !== null && p.evaluated_tick !== null)
    .map((p) => ({
      x: p.evaluated_tick as number,
      y: p.error as number,
    }));

  const accuracyPoints = predictions
    .filter((p) => p.status === "evaluated" && p.correct !== null && p.evaluated_tick !== null)
    .map((p) => ({
      x: p.evaluated_tick as number,
      y: p.correct ? 1 : 0,
    }));

  return (
    <Stack gap="3">
      <Grid cols={6} gap="2">
        <Metric
          label="Evaluated / Total"
          value={`${summary.evaluated}/${summary.total}`}
          subtext={`${summary.pending} pending`}
        />
        <Metric
          label="Mean Abs Error"
          value={summary.mean_absolute_error}
          precision={3}
          subtext={summary.mean_absolute_error === null ? "Insufficient numerical data" : undefined}
        />
        <Metric
          label="Directional Acc"
          value={fmtPct(summary.directional_accuracy)}
          subtext={summary.directional_accuracy === null ? "No evaluated directional" : undefined}
        />
        <Metric
          label="Categorical Acc"
          value={fmtPct(summary.categorical_accuracy)}
          subtext={summary.categorical_accuracy === null ? "No evaluated categorical" : undefined}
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
          value={`${summary.unresolved}/${summary.invalidated}`}
          tone={summary.invalidated > 0 || summary.unresolved > 0 ? "warning" : "primary"}
        />
      </Grid>

      <Grid cols={2} gap="3">
        <TimeSeriesChart
          title="Prediction Error Over Time"
          markers={interventionTicks.map((x) => ({ x, label: `Int@${x}` }))}
          series={[
            {
              id: "mae",
              label: "Absolute Error",
              tone: "warning",
              points: numericalErrors,
            },
          ]}
        />
        <TimeSeriesChart
          title="Evaluated Binary Hit Rate (0/1)"
          markers={interventionTicks.map((x) => ({ x, label: `Int@${x}` }))}
          series={[
            {
              id: "acc",
              label: "Correct (1=hit)",
              tone: "nominal",
              points: accuracyPoints,
            },
          ]}
        />
      </Grid>

      <PredictionViewer predictions={predictions} />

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
