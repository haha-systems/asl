import { BookmarkPlus, History, Pause, Play, RotateCcw, Square, StepForward, Zap } from "lucide-react";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { Button } from "@/components/inputs/Button";
import { Slider } from "@/components/inputs/Slider";
import { Row } from "@/components/layout/Row";
import type { RecordedPlayback } from "@/types/api";

export interface ExperimentControlsProps {
  runId: string | null;
  status: string | null;
  busyAction: string | null;
  isActiveRunner: boolean;
  playbackMode: boolean;
  playback: RecordedPlayback | null;
  playbackIndex: number;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStep: () => void;
  onStop: () => void;
  onReset: () => void;
  onCheckpoint: () => void;
  onIntervention: () => void;
  onEnterPlayback: () => void;
  onExitPlayback: () => void;
  onPlaybackIndexChange: (index: number) => void;
}

function statusTone(status: string | null) {
  if (!status) return "offline";
  if (status === "running") return "active";
  if (status === "completed") return "nominal";
  if (status === "failed" || status === "budget_exhausted") return "fault";
  if (status === "paused" || status === "stopped") return "warning";
  return "neutral";
}

/** Experiment execution toolbar plus explicit recorded playback scrubber. */
export function ExperimentControls({
  runId,
  status,
  busyAction,
  isActiveRunner,
  playbackMode,
  playback,
  playbackIndex,
  onStart,
  onPause,
  onResume,
  onStep,
  onStop,
  onReset,
  onCheckpoint,
  onIntervention,
  onEnterPlayback,
  onExitPlayback,
  onPlaybackIndexChange,
}: ExperimentControlsProps) {
  if (playbackMode && playback) {
    const maxIdx = Math.max(0, playback.frames.length - 1);
    const frame = playback.frames[playbackIndex];
    return (
      <Row gap="2" wrap>
        <StatusIndicator compact tone="warning" label="RECORDED PLAYBACK (NO INFERENCE)" />
        <div className="w-56">
          <Slider
            label="Frame"
            min={0}
            max={maxIdx}
            step={1}
            value={Math.min(playbackIndex, maxIdx)}
            onChange={onPlaybackIndexChange}
          />
        </div>
        <span className="font-mono text-xs text-ink-secondary">
          #{frame?.sequence_number ?? "—"} · T{frame?.tick ?? "—"} · {frame?.event_type ?? ""}
        </span>
        <Button size="xs" variant="secondary" onClick={onExitPlayback}>
          Exit Playback
        </Button>
      </Row>
    );
  }

  const busy = busyAction !== null;
  const isRunning = status === "running";
  const isPaused = status === "paused";
  const isCreated = status === "created";
  const isTerminal =
    status === "completed" ||
    status === "stopped" ||
    status === "failed" ||
    status === "budget_exhausted";

  return (
    <Row gap="1" wrap>
      <StatusIndicator compact tone={statusTone(status)} label={(status ?? "no run").toUpperCase()} />

      {isCreated && isActiveRunner && (
        <Button size="xs" variant="primary" disabled={busy} onClick={onStart}>
          <Play className="h-3 w-3" />
          Start
        </Button>
      )}
      {isRunning && isActiveRunner && (
        <Button size="xs" variant="secondary" disabled={busy} onClick={onPause}>
          <Pause className="h-3 w-3" />
          Pause
        </Button>
      )}
      {isPaused && isActiveRunner && (
        <Button size="xs" variant="primary" disabled={busy} onClick={onResume}>
          <Play className="h-3 w-3" />
          Resume
        </Button>
      )}
      {runId && isActiveRunner && (
        <>
          <Button
            size="xs"
            variant="secondary"
            disabled={busy || isRunning || isTerminal}
            onClick={onStep}
          >
            <StepForward className="h-3 w-3" />
            Step
          </Button>
          <Button
            size="xs"
            variant="danger"
            disabled={busy || isTerminal}
            onClick={onStop}
          >
            <Square className="h-3 w-3" />
            Stop
          </Button>
          <Button size="xs" variant="ghost" disabled={busy} onClick={onReset}>
            <RotateCcw className="h-3 w-3" />
            Reset
          </Button>
          <Button
            size="xs"
            variant="secondary"
            disabled={busy || isTerminal}
            onClick={onIntervention}
          >
            <Zap className="h-3 w-3" />
            Fault
          </Button>
          <Button size="xs" variant="secondary" disabled={busy} onClick={onCheckpoint}>
            <BookmarkPlus className="h-3 w-3" />
            Checkpoint
          </Button>
        </>
      )}
      {runId && (
        <Button size="xs" variant="ghost" disabled={busy} onClick={onEnterPlayback}>
          <History className="h-3 w-3" />
          Playback
        </Button>
      )}
    </Row>
  );
}
