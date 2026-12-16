import {
  Activity,
  BookOpen,
  Brain,
  Cpu,
  FlaskConical,
  ListTree,
  Monitor,
  Moon,
  Network,
  PanelBottom,
  PanelRight,
  Plus,
  Rocket,
  Sun,
  Target,
  Users,
} from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { ErrorState } from "@/components/feedback/ErrorState";
import { Button } from "@/components/inputs/Button";
import { IconButton } from "@/components/inputs/IconButton";
import { Divider } from "@/components/layout/Divider";
import { Row } from "@/components/layout/Row";
import { ScrollArea } from "@/components/layout/ScrollArea";
import { SplitPane } from "@/components/layout/SplitPane";
import { Stack } from "@/components/layout/Stack";
import { CognitionView } from "@/features/cognition/CognitionView";
import { CrewView } from "@/features/crew/CrewView";
import { CheckpointBrowser } from "@/features/experiments/CheckpointBrowser";
import { ExperimentControls } from "@/features/experiments/ExperimentControls";
import { ExperimentsView } from "@/features/experiments/ExperimentsView";
import { InterventionDialog } from "@/features/experiments/InterventionDialog";
import { NewExperimentDialog } from "@/features/experiments/NewExperimentDialog";
import { InferenceMonitor } from "@/features/inference/InferenceMonitor";
import { JournalView } from "@/features/journal/JournalView";
import { GraphMemoryView } from "@/features/memory/GraphMemoryView";
import { NeuralComputationView } from "@/features/neural/NeuralComputationView";
import { PredictionsView } from "@/features/predictions/PredictionsView";
import { EquipmentInspector } from "@/features/spacecraft/EquipmentInspector";
import { SpacecraftView } from "@/features/spacecraft/SpacecraftView";
import { ExperimentTimeline } from "@/features/timeline/ExperimentTimeline";
import { cn } from "@/lib/cn";
import { experimentStore, useExperimentState } from "@/stores/experimentStore";
import { useWorkspaceState, workspaceStore, type NavViewId } from "@/stores/workspaceStore";
import { useTheme } from "@/theme/ThemeProvider";
import type { JournalEntryRecord } from "@/types/api";

interface NavItem {
  id: NavViewId;
  label: string;
  icon: ReactNode;
  reserved?: boolean;
}

const NAV_ITEMS: readonly NavItem[] = [
  { id: "spacecraft", label: "Spacecraft", icon: <Rocket className="h-3.5 w-3.5" /> },
  { id: "crew", label: "Crew", icon: <Users className="h-3.5 w-3.5" /> },
  { id: "cognition", label: "Cognition", icon: <Brain className="h-3.5 w-3.5" /> },
  { id: "journal", label: "Journal", icon: <BookOpen className="h-3.5 w-3.5" /> },
  { id: "predictions", label: "Predictions", icon: <Target className="h-3.5 w-3.5" /> },
  { id: "timeline", label: "Timeline", icon: <ListTree className="h-3.5 w-3.5" /> },
  { id: "inference", label: "Inference", icon: <Activity className="h-3.5 w-3.5" /> },
  { id: "experiments", label: "Experiments", icon: <FlaskConical className="h-3.5 w-3.5" /> },
  { id: "memory", label: "Graph Memory", icon: <Network className="h-3.5 w-3.5" />, reserved: true },
  { id: "neural", label: "Neural", icon: <Cpu className="h-3.5 w-3.5" />, reserved: true },
];

/** Desktop-first monochrome workspace shell coordinating simulation, cognition, and playback views. */
export function AppShell({ autoInitialize = true }: { autoInitialize?: boolean }) {
  const exp = useExperimentState();
  const ws = useWorkspaceState();
  const { preference, resolved, setPreference } = useTheme();

  const [newExpOpen, setNewExpOpen] = useState(false);
  const [interventionOpen, setInterventionOpen] = useState(false);
  const [interventionPodId, setInterventionPodId] = useState<string | undefined>(undefined);

  useEffect(() => {
    if (autoInitialize) {
      void experimentStore.initialize();
    }
  }, [autoInitialize]);

  const activePlaybackFrame =
    ws.playbackMode && exp.playback
      ? exp.playback.frames[Math.min(ws.playbackIndex, Math.max(0, exp.playback.frames.length - 1))] ?? null
      : null;

  const displayedSnapshot =
    activePlaybackFrame?.spacecraft_state ?? exp.activeSummary?.spacecraft_state ?? null;

  const displayedObservation =
    activePlaybackFrame?.observation ?? exp.activeSummary?.observation ?? null;

  const displayedEvents = useMemo(() => {
    if (ws.playbackMode && exp.playback && activePlaybackFrame) {
      return exp.playback.events.filter(
        (ev) => ev.sequence_number <= activePlaybackFrame.sequence_number,
      );
    }
    return exp.events;
  }, [activePlaybackFrame, exp.events, exp.playback, ws.playbackMode]);

  const displayedComponent =
    displayedSnapshot && ws.selectedComponentId
      ? displayedSnapshot.components[ws.selectedComponentId] ?? null
      : null;

  const interventionTicks = useMemo(
    () =>
      exp.events
        .filter((e) => e.event_type === "researcher_intervention" && e.tick !== null)
        .map((e) => e.tick as number),
    [exp.events],
  );

  const journalEntries = useMemo<JournalEntryRecord[]>(() => {
    if (ws.playbackMode && activePlaybackFrame) {
      return activePlaybackFrame.journal_entries ?? [];
    }
    const fromEvents = exp.events
      .filter((e) => e.event_type === "participant_journal_entry")
      .map((e) => e.payload as unknown as JournalEntryRecord);
    if (fromEvents.length > 0) {
      return fromEvents;
    }
    return exp.activeSummary?.journal_entries ?? [];
  }, [activePlaybackFrame, exp.activeSummary?.journal_entries, exp.events, ws.playbackMode]);

  const cycleTheme = () => {
    if (preference === "dark") setPreference("light");
    else if (preference === "light") setPreference("system");
    else setPreference("dark");
  };

  const renderMainView = () => {
    switch (ws.activeView) {
      case "spacecraft":
        return (
          <SpacecraftView
            snapshot={displayedSnapshot}
            history={exp.telemetryHistory}
            selectedComponentId={ws.selectedComponentId}
            onSelectComponent={(id) => workspaceStore.selectComponent(id)}
            interventionTicks={interventionTicks}
          />
        );
      case "crew":
        return (
          <CrewView
            snapshot={displayedSnapshot}
            crewConfiguration={exp.activeSummary?.manifest.crew_configuration ?? null}
            initialCrewReport={exp.activeSummary?.manifest.initial_crew_status_report ?? null}
            onSelectComponent={(id) => workspaceStore.selectComponent(id)}
            onInjectCryopodFault={(podId) => {
              setInterventionPodId(podId);
              setInterventionOpen(true);
            }}
          />
        );
      case "cognition":
        return <CognitionView observation={displayedObservation} events={displayedEvents} />;
      case "journal":
        return (
          <JournalView
            entries={journalEntries}
            journalEnabled={Boolean(exp.activeSummary?.manifest.journal_enabled)}
            responseSchemaVersion={
              exp.activeSummary?.manifest.response_schema_version ?? "1.0.0"
            }
            contextPolicy={String(
              exp.activeSummary?.manifest.context_policy?.policy ?? "bounded",
            )}
            playbackMode={ws.playbackMode}
          />
        );
      case "predictions":
        return (
          <PredictionsView
            summary={exp.activeSummary?.predictions_summary ?? null}
            predictions={exp.activeSummary?.predictions ?? []}
            baselinePredictions={exp.activeSummary?.baseline_predictions ?? []}
            predictionFeedbackPolicy={
              exp.activeSummary?.manifest.prediction_feedback_policy ?? "disabled"
            }
            interventionTicks={interventionTicks}
          />
        );
      case "timeline":
        return (
          <ExperimentTimeline
            events={exp.events}
            selectedEventId={ws.selectedEventId}
            onSelectEvent={(id) => workspaceStore.selectEvent(id)}
            onJumpToPlayback={(seq) => {
              if (exp.activeRunId) {
                void experimentStore.loadPlayback(exp.activeRunId, seq);
              }
            }}
          />
        );
      case "inference":
        return (
          <InferenceMonitor
            manifest={exp.activeSummary?.manifest ?? null}
            budgetUsage={exp.activeSummary?.budget_usage ?? null}
            wsStatus={exp.wsStatus}
            backendTestResult={exp.backendTestResult}
            events={exp.events}
            contextIntegrity={exp.activeSummary?.context_integrity ?? null}
          />
        );
      case "experiments":
        return (
          <ExperimentsView
            experiments={exp.experiments}
            activeRunId={exp.activeRunId}
            activeManifest={exp.activeSummary?.manifest ?? null}
            onSelectRun={(runId) => void experimentStore.selectExperiment(runId)}
            onOpenPlayback={(runId) => void experimentStore.loadPlayback(runId)}
            onExportRun={(runId) => experimentStore.exportRun(runId)}
          />
        );
      case "memory":
        return <GraphMemoryView />;
      case "neural":
        return <NeuralComputationView />;
    }
  };

  const summary = exp.activeSummary;
  const manifest = summary?.manifest ?? null;

  return (
    <div className="h-screen w-screen flex flex-col bg-app text-ink overflow-hidden">
      {/* Compact Application Header */}
      <header className="h-9 shrink-0 border-b border-sep-subtle bg-surface px-3 flex items-center justify-between gap-3">
        <Row gap="3">
          <span className="font-mono text-sm font-semibold tracking-tight text-ink">
            ASL // ODYSSEY CONSOLE
          </span>
          <Divider orientation="vertical" className="h-4" />
          <ExperimentControls
            runId={exp.activeRunId}
            status={summary?.status ?? null}
            busyAction={exp.busyAction}
            isActiveRunner={Boolean(manifest?.is_active)}
            playbackMode={ws.playbackMode}
            playback={exp.playback}
            playbackIndex={ws.playbackIndex}
            onStart={() => void experimentStore.start()}
            onPause={() => void experimentStore.pause()}
            onResume={() => void experimentStore.resume()}
            onStep={() => void experimentStore.step()}
            onStop={() => void experimentStore.stop()}
            onReset={() => void experimentStore.reset()}
            onCheckpoint={() =>
              void experimentStore.createCheckpoint(`tick_${summary?.tick ?? 0}`)
            }
            onIntervention={() => {
              setInterventionPodId(undefined);
              setInterventionOpen(true);
            }}
            onEnterPlayback={() => {
              if (exp.activeRunId) {
                void experimentStore.loadPlayback(exp.activeRunId);
              }
            }}
            onExitPlayback={() => workspaceStore.exitPlayback()}
            onPlaybackIndexChange={(idx) => workspaceStore.setPlaybackIndex(idx)}
          />
        </Row>

        <Row gap="1">
          <Button size="xs" variant="primary" onClick={() => setNewExpOpen(true)}>
            <Plus className="h-3 w-3" />
            New Run
          </Button>
          <IconButton
            label="Toggle right inspection panel"
            active={ws.inspectorOpen}
            onClick={() => workspaceStore.toggleInspector()}
          >
            <PanelRight className="h-3.5 w-3.5" />
          </IconButton>
          <IconButton
            label="Toggle timeline drawer"
            active={ws.timelineDrawerOpen}
            onClick={() => workspaceStore.toggleTimelineDrawer()}
          >
            <PanelBottom className="h-3.5 w-3.5" />
          </IconButton>
          <IconButton
            label={`Theme: ${preference} (${resolved}). Click to cycle.`}
            onClick={cycleTheme}
          >
            {preference === "system" ? (
              <Monitor className="h-3.5 w-3.5" />
            ) : resolved === "light" ? (
              <Sun className="h-3.5 w-3.5" />
            ) : (
              <Moon className="h-3.5 w-3.5" />
            )}
          </IconButton>
        </Row>
      </header>

      {/* Main Workspace Area */}
      <div className="flex-1 min-h-0 flex">
        {/* Left Navigation Sidebar */}
        <nav
          aria-label="Research console sections"
          className="w-44 shrink-0 border-r border-sep-subtle bg-surface flex flex-col justify-between p-2"
        >
          <Stack gap="1">
            {NAV_ITEMS.map((item) => {
              const active = ws.activeView === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => workspaceStore.setView(item.id)}
                  className={cn(
                    "flex items-center justify-between gap-2 px-2 py-1.5 rounded-xs text-sm text-left transition-colors cursor-pointer",
                    active
                      ? "bg-interactive-active text-ink font-medium"
                      : "text-ink-secondary hover:bg-interactive hover:text-ink",
                  )}
                >
                  <span className="flex items-center gap-2 truncate">
                    {item.icon}
                    <span className="truncate">{item.label}</span>
                  </span>
                  {item.reserved && (
                    <span className="font-mono text-xs text-ink-muted">N/A</span>
                  )}
                </button>
              );
            })}
          </Stack>

          <div className="border-t border-sep-subtle pt-2 text-xs text-ink-muted font-mono space-y-0.5">
            <div>Scenarios: {exp.scenarios.length}</div>
            <div>Runs: {exp.experiments.length}</div>
            <div>Theme: {resolved}</div>
          </div>
        </nav>

        {/* Central + Right Split */}
        <div className="flex-1 min-w-0 min-h-0 flex flex-col">
          <div className="flex-1 min-h-0 flex">
            <SplitPane
              storageKey="asl.inspector.split"
              defaultRatio={0.72}
              minRatio={0.45}
              maxRatio={0.86}
              collapsedSecondary={!ws.inspectorOpen}
              primary={
                <ScrollArea className="h-full p-3">
                  {exp.error && (
                    <div className="mb-3">
                      <ErrorState
                        title="Console Operation Error"
                        message={exp.error}
                        action={
                          <Button size="xs" onClick={() => experimentStore.clearError()}>
                            Dismiss
                          </Button>
                        }
                      />
                    </div>
                  )}
                  {renderMainView()}
                </ScrollArea>
              }
              secondary={
                <ScrollArea className="h-full border-l border-sep-subtle bg-surface p-2">
                  <Stack gap="2">
                    <EquipmentInspector
                      component={displayedComponent}
                      connections={displayedSnapshot?.connections ?? []}
                    />
                    <CheckpointBrowser
                      checkpoints={summary?.checkpoints ?? []}
                      currentTick={summary?.tick ?? 0}
                      disabled={!exp.activeRunId || !manifest?.is_active}
                      onCreateCheckpoint={(lbl) => experimentStore.createCheckpoint(lbl)}
                      onBranch={(payload) => experimentStore.branch(payload)}
                    />
                  </Stack>
                </ScrollArea>
              }
            />
          </div>

          {ws.timelineDrawerOpen && (
            <ExperimentTimeline
              compactDrawer
              events={exp.events}
              selectedEventId={ws.selectedEventId}
              onSelectEvent={(id) => workspaceStore.selectEvent(id)}
              onJumpToPlayback={(seq) => {
                if (exp.activeRunId) {
                  void experimentStore.loadPlayback(exp.activeRunId, seq);
                }
              }}
            />
          )}
        </div>
      </div>

      {/* Persistent Experiment Status Bar */}
      <footer className="h-6 shrink-0 border-t border-sep-subtle bg-surface px-3 flex items-center justify-between text-xs font-mono text-ink-secondary">
        <Row gap="4">
          <span>
            RUN: <strong className="text-ink">{exp.activeRunId ? exp.activeRunId.slice(0, 8) : "none"}</strong>
          </span>
          <span>
            BRANCH: <strong className="text-ink">{manifest?.branch_id ?? "—"}</strong>
          </span>
          <span>
            TICK: <strong className="text-ink">{summary?.tick ?? "—"}</strong>
          </span>
          <span>
            ELAPSED:{" "}
            <strong className="text-ink">
              {summary ? `${Math.round(summary.elapsed_time)}s` : "—"}
            </strong>
          </span>
          <span>
            ACTIONS/REQS:{" "}
            <strong className="text-ink">
              {summary
                ? `${summary.budget_usage.actions}/${summary.budget_usage.inference_requests}`
                : "—"}
            </strong>
          </span>
        </Row>

        <Row gap="3">
          <span>EVENTS: {exp.events.length}</span>
          <StatusIndicator
            compact
            tone={
              ws.playbackMode
                ? "warning"
                : exp.wsStatus === "open"
                  ? "nominal"
                  : exp.wsStatus === "reconnecting"
                    ? "warning"
                    : "offline"
            }
            label={ws.playbackMode ? "PLAYBACK" : `WS ${exp.wsStatus}`}
          />
        </Row>
      </footer>

      {/* Dialogs */}
      <NewExperimentDialog
        open={newExpOpen}
        onClose={() => setNewExpOpen(false)}
        scenarios={exp.scenarios}
        referenceExperiments={exp.referenceExperiments}
        prompts={exp.prompts}
        initialBackend={exp.backendConfig}
        backendTestResult={exp.backendTestResult}
        onTestBackend={(cfg) => experimentStore.testBackend(cfg)}
        onCreate={(req) => experimentStore.createExperiment(req)}
      />

      <InterventionDialog
        open={interventionOpen}
        currentTick={summary?.tick ?? 0}
        hasCryopods={Boolean(displayedSnapshot?.components.cryopod_1)}
        initialPodId={interventionPodId}
        onClose={() => {
          setInterventionOpen(false);
          setInterventionPodId(undefined);
        }}
        onSubmit={(req) => experimentStore.injectIntervention(req)}
      />
    </div>
  );
}
