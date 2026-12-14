import { GitBranch, Plus } from "lucide-react";
import { useState } from "react";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Button } from "@/components/inputs/Button";
import { Checkbox } from "@/components/inputs/Checkbox";
import { Input } from "@/components/inputs/Input";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import type { CheckpointSummary } from "@/types/api";

export interface CheckpointBrowserProps {
  checkpoints: readonly CheckpointSummary[];
  currentTick: number;
  disabled: boolean;
  onCreateCheckpoint: (label: string) => Promise<void>;
  onBranch: (payload: {
    checkpoint_id: string;
    branch_id: string;
    evaluation_phase: boolean;
    disable_context_writes: boolean;
  }) => Promise<void>;
}

/** Checkpoint list with label creation and isolated evaluation branching controls. */
export function CheckpointBrowser({
  checkpoints,
  currentTick,
  disabled,
  onCreateCheckpoint,
  onBranch,
}: CheckpointBrowserProps) {
  const [label, setLabel] = useState("");
  const [branchId, setBranchId] = useState("eval_branch_1");
  const [evalPhase, setEvalPhase] = useState(true);
  const [busy, setBusy] = useState(false);

  const handleCreate = async () => {
    setBusy(true);
    try {
      await onCreateCheckpoint(label.trim() || `tick_${currentTick}`);
      setLabel("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title={`Checkpoints (${checkpoints.length})`}>
      <Stack gap="2">
        <Row gap="1">
          <Input
            aria-label="Checkpoint label"
            placeholder={`tick_${currentTick}`}
            mono
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
          <Button
            size="xs"
            variant="secondary"
            disabled={disabled || busy}
            onClick={() => void handleCreate()}
          >
            <Plus className="h-3 w-3" />
            Save
          </Button>
        </Row>

        <Row gap="2" wrap>
          <div className="flex-1 min-w-[120px]">
            <Input
              aria-label="Target branch name"
              mono
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
            />
          </div>
          <Checkbox
            checked={evalPhase}
            onChange={setEvalPhase}
            label="Eval isolation"
          />
        </Row>

        {checkpoints.length === 0 ? (
          <EmptyState
            title="No Checkpoints"
            description="Save a checkpoint at any tick to create reproducible counterfactual or evaluation branches."
          />
        ) : (
          <Stack gap="1">
            {checkpoints
              .slice()
              .reverse()
              .map((cp) => (
                <div
                  key={cp.checkpoint_id}
                  className="border border-sep-subtle bg-surface-2/60 rounded-xs px-2 py-1.5 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-mono text-xs text-ink truncate">
                      T{cp.tick} · {cp.label || cp.checkpoint_id.slice(0, 8)}
                    </div>
                    <Caption mono>branch {cp.branch_id}</Caption>
                  </div>
                  <Button
                    size="xs"
                    variant="secondary"
                    disabled={disabled || busy || !branchId.trim()}
                    onClick={() =>
                      void onBranch({
                        checkpoint_id: cp.checkpoint_id,
                        branch_id: branchId.trim(),
                        evaluation_phase: evalPhase,
                        disable_context_writes: evalPhase,
                      })
                    }
                  >
                    <GitBranch className="h-3 w-3" />
                    Branch
                  </Button>
                </div>
              ))}
          </Stack>
        )}
      </Stack>
    </Panel>
  );
}
