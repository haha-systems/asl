import { useState } from "react";
import { JSONViewer } from "@/components/data/JSONViewer";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Select } from "@/components/inputs/Select";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import type { ExperimentEvent, ParticipantObservation } from "@/types/api";
import { ActionViewer, type ActionRecordItem } from "./ActionViewer";
import { BeliefRevisionViewer, type BeliefRevisionRecord } from "./BeliefRevisionViewer";
import { HypothesisViewer, type HypothesisRecord } from "./HypothesisViewer";
import { ModelResponseViewer } from "./ModelResponseViewer";
import { ObservationViewer } from "./ObservationViewer";

export interface CognitionViewProps {
  observation: ParticipantObservation | null;
  events: readonly ExperimentEvent[];
}

/** Live and historical participant cognition surface with full inference context inspection. */
export function CognitionView({ observation, events }: CognitionViewProps) {
  const inferenceRequests = events.filter((e) => e.event_type === "inference_requested");
  const completedResponses = events.filter((e) => e.event_type === "inference_completed");

  const [selectedReqId, setSelectedReqId] = useState<string>("");

  const activeCompleted = completedResponses[completedResponses.length - 1] ?? null;

  const hypotheses: HypothesisRecord[] = [];
  const revisions: BeliefRevisionRecord[] = [];
  const actions: ActionRecordItem[] = [];

  for (const ev of events) {
    const p = ev.payload;
    if (ev.event_type === "participant_hypothesis" && Array.isArray(p.hypotheses)) {
      hypotheses.push({
        tick: ev.tick,
        observationId: String(p.observation_id ?? ""),
        hypotheses: p.hypotheses.map((x) => String(x)),
      });
    } else if (ev.event_type === "participant_belief_revision" && Array.isArray(p.revisions)) {
      revisions.push({
        tick: ev.tick,
        observationId: String(p.observation_id ?? ""),
        revisions: p.revisions.map((x) => String(x)),
      });
    } else if (ev.event_type === "action_executed" || ev.event_type === "action_rejected") {
      actions.push({
        id: ev.event_id,
        tick: ev.tick,
        observationId: String(p.observation_id ?? ""),
        componentId: String(ev.component_id ?? p.component_id ?? "—"),
        actionName: String(p.action_name ?? "—"),
        status: ev.event_type === "action_executed" ? "executed" : "rejected",
        detail:
          ev.event_type === "action_rejected"
            ? String(p.reason ?? p.error ?? "rejected")
            : JSON.stringify(p.parameters ?? {}),
      });
    } else if (ev.event_type === "participant_decision" && p.abstain === true) {
      actions.push({
        id: ev.event_id,
        tick: ev.tick,
        observationId: String(p.observation_id ?? ""),
        componentId: "—",
        actionName: "abstain",
        status: "abstained",
        detail: "Participant chose no action",
      });
    }
  }

  const chosenRequest =
    inferenceRequests.find((r) => String(r.payload.request_id) === selectedReqId) ??
    inferenceRequests[inferenceRequests.length - 1] ??
    null;

  return (
    <Stack gap="3">
      <Grid cols={2} gap="3">
        <ModelResponseViewer
          completedPayload={activeCompleted?.payload ?? null}
          tick={activeCompleted?.tick ?? null}
          observationId={
            activeCompleted ? String(activeCompleted.payload.observation_id ?? "") : null
          }
        />
        <ObservationViewer observation={observation} />
      </Grid>

      <Grid cols={2} gap="3">
        <HypothesisViewer records={hypotheses} />
        <BeliefRevisionViewer revisions={revisions} />
      </Grid>

      <ActionViewer actions={actions} />

      <Panel
        title="Inference Context Inspector"
        subtitle={`${inferenceRequests.length} requests`}
        actions={
          inferenceRequests.length > 0 ? (
            <div className="w-60">
              <Select
                aria-label="Select inference request"
                value={selectedReqId || String(chosenRequest?.payload.request_id ?? "")}
                onChange={(e) => setSelectedReqId(e.target.value)}
                options={inferenceRequests.map((req) => ({
                  value: String(req.payload.request_id ?? req.event_id),
                  label: `T${req.tick ?? "—"} · ${String(req.payload.request_id ?? req.event_id).slice(0, 8)} (${String(req.payload.context_chars ?? "?")} chars)`,
                }))}
              />
            </div>
          ) : null
        }
      >
        {!chosenRequest ? (
          <EmptyState
            title="No Inference Requests"
            description="Context supplied to the language model will appear here verbatim for inspection."
          />
        ) : (
          <Stack gap="2">
            <Caption mono>
              request_id: {String(chosenRequest.payload.request_id ?? "—")} · context_policy:{" "}
              {String(chosenRequest.payload.context_policy ?? "—")} · context_chars:{" "}
              {String(chosenRequest.payload.context_chars ?? "—")}
            </Caption>
            <JSONViewer
              data={chosenRequest.payload.messages ?? chosenRequest.payload}
              maxHeightClass="max-h-72"
            />
          </Stack>
        )}
      </Panel>
    </Stack>
  );
}
