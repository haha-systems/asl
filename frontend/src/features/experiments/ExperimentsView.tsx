import { Download, History } from "lucide-react";
import { useState } from "react";
import { DataTable } from "@/components/data/DataTable";
import { JSONViewer } from "@/components/data/JSONViewer";
import { KeyValueList } from "@/components/data/KeyValueList";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Button } from "@/components/inputs/Button";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import type { ExperimentManifest } from "@/types/api";

export interface ExperimentsViewProps {
  experiments: readonly ExperimentManifest[];
  activeRunId: string | null;
  activeManifest: ExperimentManifest | null;
  onSelectRun: (runId: string) => void;
  onOpenPlayback: (runId: string) => void;
  onExportRun: (runId: string) => Promise<{ manifestPath: string; eventsJsonl: string } | null>;
}

function downloadTextFile(filename: string, content: string): void {
  const blob = new Blob([content], { type: "application/x-ndjson;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

/** Historical runs table, verbatim ExperimentManifest provenance inspector, and JSONL exporter. */
export function ExperimentsView({
  experiments,
  activeRunId,
  activeManifest,
  onSelectRun,
  onOpenPlayback,
  onExportRun,
}: ExperimentsViewProps) {
  const [exportNote, setExportNote] = useState<string | null>(null);

  const handleExport = async (runId: string) => {
    const res = await onExportRun(runId);
    if (res) {
      downloadTextFile(`${runId}.events.jsonl`, res.eventsJsonl);
      setExportNote(`Exported JSONL & manifest to ${res.manifestPath}`);
    }
  };

  return (
    <Stack gap="3">
      <Panel title={`Recorded Experiment Runs (${experiments.length})`} padding="none">
        <DataTable
          rows={experiments}
          getRowKey={(r) => r.run_id}
          selectedKey={activeRunId}
          onRowClick={(r) => onSelectRun(r.run_id)}
          maxHeightClass="h-60"
          emptyMessage="No persisted experiments yet"
          columns={[
            {
              key: "run",
              header: "Run ID / Branch",
              width: "w-44",
              render: (r) => (
                <span className="font-mono text-ink">
                  {r.run_id.slice(0, 8)} ({r.branch_id})
                </span>
              ),
            },
            {
              key: "ref",
              header: "Reference",
              width: "w-36",
              render: (r) => (
                <span className="font-mono text-ink-secondary">
                  {r.reference_experiment_id ?? "custom"}
                </span>
              ),
            },
            {
              key: "model",
              header: "Model / Context",
              render: (r) => (
                <span className="font-mono text-xs text-ink-secondary">
                  {r.model_id || r.backend_name} ·{" "}
                  {String(r.context_policy?.policy ?? "—")}
                </span>
              ),
            },
            {
              key: "status",
              header: "Status",
              width: "w-32",
              render: (r) => (
                <StatusIndicator
                  compact
                  tone={
                    r.completion_status === "completed"
                      ? "nominal"
                      : r.completion_status === "failed"
                        ? "fault"
                        : r.is_active
                          ? "active"
                          : "neutral"
                  }
                  label={r.completion_status}
                />
              ),
            },
            {
              key: "actions",
              header: "Actions",
              width: "w-44",
              render: (r) => (
                <Row gap="1">
                  <Button
                    size="xs"
                    variant="secondary"
                    onClick={(e) => {
                      e.stopPropagation();
                      onOpenPlayback(r.run_id);
                    }}
                  >
                    <History className="h-3 w-3" />
                    Replay
                  </Button>
                  <Button
                    size="xs"
                    variant="ghost"
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleExport(r.run_id);
                    }}
                  >
                    <Download className="h-3 w-3" />
                    JSONL
                  </Button>
                </Row>
              ),
            },
          ]}
        />
      </Panel>

      {exportNote && <Caption mono>{exportNote}</Caption>}

      <Panel title="Experiment Manifest & Provenance">
        {!activeManifest ? (
          <EmptyState
            title="No Run Selected"
            description="Select any historical or active experiment to view its provenance manifest."
          />
        ) : (
          <Grid cols={2} gap="3">
            <KeyValueList
              items={[
                { key: "run", label: "Run ID", value: activeManifest.run_id, mono: true },
                { key: "branch", label: "Branch ID", value: activeManifest.branch_id, mono: true },
                {
                  key: "scenario",
                  label: "Scenario",
                  value: `${activeManifest.scenario_id} v${activeManifest.scenario_version}`,
                  mono: true,
                },
                {
                  key: "git",
                  label: "ASL Git Commit",
                  value: activeManifest.asl_git_commit ?? "— (unavailable)",
                  mono: true,
                },
                {
                  key: "seed",
                  label: "Sim / Inf Seed",
                  value: `${activeManifest.simulation_seed} / ${activeManifest.inference_seed ?? "—"}`,
                  mono: true,
                },
                {
                  key: "backend",
                  label: "Backend / Model",
                  value: `${activeManifest.backend_name} (${activeManifest.backend_version}) · ${activeManifest.model_id ?? "—"}`,
                  mono: true,
                },
                {
                  key: "prec",
                  label: "Precision / Quantization",
                  value: `${activeManifest.model_precision ?? "—"} / ${activeManifest.model_quantization ?? "—"}`,
                  mono: true,
                },
                {
                  key: "output_mode",
                  label: "Output Mode",
                  value: activeManifest.output_mode ?? "prompt_json",
                  mono: true,
                },
                {
                  key: "protocol_ver",
                  label: "Protocol / Ref Version",
                  value: `${activeManifest.protocol_version} / ${activeManifest.reference_experiment_version ?? "custom"}`,
                  mono: true,
                },
                {
                  key: "feedback_policy",
                  label: "Feedback / Actions",
                  value: `${activeManifest.prediction_feedback_policy ?? "disabled"} / ${activeManifest.enable_action === false ? "prediction-only" : "actions enabled"}`,
                  mono: true,
                },
                {
                  key: "schema_hash",
                  label: "Response Schema",
                  value: activeManifest.response_schema_hash
                    ? `${activeManifest.response_schema_name ?? "schema"} (${activeManifest.response_schema_hash.slice(0, 18)}...)`
                    : "none (prompt-based)",
                  mono: true,
                },
                {
                  key: "manual",
                  label: "Manual Hash",
                  value: activeManifest.operating_manual_hash
                    ? `${activeManifest.operating_manual_hash.slice(0, 22)}...`
                    : "—",
                  mono: true,
                },
              ]}
            />
            <JSONViewer data={activeManifest} maxHeightClass="max-h-72" />
          </Grid>
        )}
      </Panel>
    </Stack>
  );
}
