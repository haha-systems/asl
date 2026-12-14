import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "@/app/App";
import { GraphMemoryView } from "@/features/memory/GraphMemoryView";
import { NeuralComputationView } from "@/features/neural/NeuralComputationView";
import { ModelResponseViewer } from "@/features/cognition/ModelResponseViewer";
import { PredictionsView } from "@/features/predictions/PredictionsView";
import { ExperimentControls } from "@/features/experiments/ExperimentControls";
import { ExperimentsView } from "@/features/experiments/ExperimentsView";
import { NewExperimentDialog } from "@/features/experiments/NewExperimentDialog";
import { InferenceMonitor } from "@/features/inference/InferenceMonitor";
import { SpacecraftView } from "@/features/spacecraft/SpacecraftView";
import type { SpacecraftStateSnapshot } from "@/types/api";

const MOCK_SNAPSHOT: SpacecraftStateSnapshot = {
  tick: 4,
  elapsed_time: 240,
  resources: {
    electrical_energy_j: 17_200_000,
    thermal_energy_j: 60_500_000,
    o2_mol: 1200,
    co2_mol: 24,
    n2_mol: 4400,
    propellant_kg: 120,
  },
  components: {
    solar_array: {
      component_id: "solar_array",
      component_type: "solar_generator",
      operating_state: "online",
      properties: { output_w: 2400 },
      internal_state: { fault_code: "none" },
      supported_actions: ["start", "stop"],
    },
    battery_bank: {
      component_id: "battery_bank",
      component_type: "battery",
      operating_state: "online",
      properties: { soc: 0.85, net_power_w: 120 },
      internal_state: { fault_code: "none" },
      supported_actions: ["reset_fault"],
    },
    power_bus: {
      component_id: "power_bus",
      component_type: "electrical_bus",
      operating_state: "online",
      properties: { total_demand_w: 1786, delivered_power_w: 1786 },
      internal_state: { fault_code: "none" },
      supported_actions: ["reset_fault"],
    },
    coolant_pump: {
      component_id: "coolant_pump",
      component_type: "pump",
      operating_state: "faulted",
      properties: { flow_rate: 0.0, power_w: 0 },
      internal_state: { fault_code: "pump_seizure" },
      supported_actions: ["start", "stop", "reset_fault"],
    },
    radiator: {
      component_id: "radiator",
      component_type: "thermal_radiator",
      operating_state: "online",
      properties: { rejection_w: 410 },
      internal_state: { fault_code: "none" },
      supported_actions: ["start", "stop"],
    },
    o2_generator: {
      component_id: "o2_generator",
      component_type: "oxygen_generator",
      operating_state: "online",
      properties: { power_w: 580 },
      internal_state: { fault_code: "none" },
      supported_actions: ["start", "stop"],
    },
    co2_scrubber: {
      component_id: "co2_scrubber",
      component_type: "carbon_dioxide_scrubber",
      operating_state: "online",
      properties: { power_w: 356 },
      internal_state: { fault_code: "none" },
      supported_actions: ["start", "stop"],
    },
    habitat: {
      component_id: "habitat",
      component_type: "habitat_module",
      operating_state: "nominal",
      properties: { temperature_k: 295.15, pressure_pa: 101325, o2_fraction: 0.21, co2_fraction: 0.004 },
      internal_state: { fault_code: "none" },
      supported_actions: ["seal_hull_leak"],
    },
    thruster: {
      component_id: "thruster",
      component_type: "chemical_thruster",
      operating_state: "standby",
      properties: { thrust_n: 0, power_w: 0 },
      internal_state: { fault_code: "none" },
      supported_actions: ["start", "stop"],
    },
  },
  connections: [
    { source_id: "solar_array", target_id: "power_bus", connection_type: "power" },
    { source_id: "coolant_pump", target_id: "radiator", connection_type: "coolant" },
    { source_id: "o2_generator", target_id: "habitat", connection_type: "atmosphere" },
  ],
};

describe("ASL Research Console", () => {
  it("renders shell navigation and cycles dark/light themes without backend server", () => {
    render(<App autoInitialize={false} />);
    expect(screen.getByText("ASL // ODYSSEY CONSOLE")).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: "Research console sections" });
    expect(within(nav).getByText("Spacecraft")).toBeInTheDocument();
    expect(within(nav).getByText("Graph Memory")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Theme:/i }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
  });

  it("renders Odyssey 9-component topology and fault indicator", () => {
    const onSelect = vi.fn();
    render(
      <SpacecraftView
        snapshot={MOCK_SNAPSHOT}
        history={[{ tick: 4, state: MOCK_SNAPSHOT }]}
        selectedComponentId="coolant_pump"
        onSelectComponent={onSelect}
      />,
    );
    expect(screen.getAllByText("coolant_pump").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("FAULT: pump_seizure")).toBeInTheDocument();
    expect(screen.getByText("Spacecraft Topology & Fault Propagation")).toBeInTheDocument();
  });

  it("clearly distinguishes reported rationale and backend reasoning fields", () => {
    render(
      <ModelResponseViewer
        tick={3}
        observationId="obs-123456"
        completedPayload={{
          raw_text: '{"reported_rationale": "Coolant flow dropped to zero."}',
          reasoning_text: "Checking radiator outlet vs pump load.",
          parsed: {
            reported_rationale: "Coolant flow dropped to zero.",
            uncertainty: 0.15,
          },
        }}
      />,
    );
    expect(screen.getByText("Model-generated explanation (unverified)")).toBeInTheDocument();
    expect(
      screen.getByText("Backend-provided output (incomplete internal trace)"),
    ).toBeInTheDocument();
  });

  it("explicitly marks unavailable calibration data and reserved research views", () => {
    render(
      <div>
        <PredictionsView
          summary={{
            total: 2,
            evaluated: 2,
            pending: 0,
            unresolved: 0,
            invalidated: 0,
            mean_absolute_error: 1.5,
            directional_accuracy: 1.0,
            categorical_accuracy: null,
            before_intervention_accuracy: null,
            after_intervention_accuracy: null,
            calibration_bins: null,
          }}
          predictions={[]}
        />
        <GraphMemoryView />
        <NeuralComputationView />
      </div>,
    );
    expect(screen.getByText("Calibration Not Available")).toBeInTheDocument();
    expect(screen.getByText("Graph Memory Unavailable in Baseline Phase")).toBeInTheDocument();
    expect(screen.getByText("Neural Hooks Unavailable in Baseline Phase")).toBeInTheDocument();
  });

  it("displays explicit recorded playback banner distinct from live controls", () => {
    const onExit = vi.fn();
    render(
      <ExperimentControls
        runId="run-1"
        status="completed"
        busyAction={null}
        isActiveRunner={false}
        playbackMode
        playback={{
          mode: "recorded_playback",
          manifest: {} as never,
          events: [],
          frames: [
            {
              sequence_number: 5,
              tick: 2,
              timestamp_utc: "2026-01-01T00:00:00Z",
              event_type: "simulation_state_updated",
              spacecraft_state: null,
              observation: null,
              model_response: null,
              hypotheses: [],
              predictions: [],
              decision: null,
              action: null,
              intervention: null,
            },
          ],
        }}
        playbackIndex={0}
        onStart={() => {}}
        onPause={() => {}}
        onResume={() => {}}
        onStep={() => {}}
        onStop={() => {}}
        onReset={() => {}}
        onCheckpoint={() => {}}
        onIntervention={() => {}}
        onEnterPlayback={() => {}}
        onExitPlayback={onExit}
        onPlaybackIndexChange={() => {}}
      />,
    );
    expect(screen.getByText("RECORDED PLAYBACK (NO INFERENCE)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Exit Playback" }));
    expect(onExit).toHaveBeenCalled();
  });

  it("renders ExperimentsView manifest context_policy safely", () => {
    const manifestItem = {
      run_id: "run-abc12345",
      branch_id: "main",
      protocol_id: "asl_default",
      protocol_version: "1.0.0",
      scenario_id: "odyssey_human_spacecraft",
      scenario_version: "1.1.0",
      scenario_compatibility_id: "compat-1",
      asl_git_commit: null,
      simulation_seed: 101,
      inference_seed: null,
      model_id: "scripted-exp_c_thermal",
      model_revision: null,
      backend_name: "scripted",
      backend_version: "1.0.0",
      backend_endpoint: "scripted://local",
      model_precision: null,
      model_quantization: null,
      sampling: {},
      output_mode: "native_json_schema",
      response_schema_name: "participant_response",
      response_schema_hash: "sha256:abcdef1234567890",
      context_policy: { policy: "bounded", max_turns: 6 },
      participant_instructions: "Observe",
      operating_manual_version: "1.1.0",
      operating_manual_hash: "sha256:abc",
      scheduled_interventions: [],
      budgets: {},
      evaluation_config: {},
      reference_experiment_id: "exp_c_thermal",
      parent_run_id: null,
      parent_checkpoint_id: null,
      started_at_utc: "2026-12-14T00:00:00Z",
      completed_at_utc: null,
      completion_status: "created",
      is_active: true,
    };
    render(
      <ExperimentsView
        experiments={[manifestItem]}
        activeRunId="run-abc12345"
        activeManifest={manifestItem}
        onSelectRun={() => {}}
        onOpenPlayback={() => {}}
        onExportRun={async () => null}
      />,
    );
    expect(screen.getByText("run-abc1 (main)")).toBeInTheDocument();
    expect(screen.getAllByText(/bounded/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("native_json_schema").length).toBeGreaterThanOrEqual(1);
  });

  it("submits native_structured_output and output_mode from NewExperimentDialog", async () => {
    const onCreate = vi.fn(async () => {});
    render(
      <NewExperimentDialog
        open
        onClose={() => {}}
        scenarios={[]}
        referenceExperiments={[]}
        initialBackend={{
          backend_type: "openai_compatible",
          base_url: "http://127.0.0.1:1234/v1",
          model_id: "gemma-4-e2b",
          timeout_s: 60,
          scripted_experiment_id: "exp_a_nominal",
          scripted_chunk_delay_s: 0,
          native_structured_output: true,
        }}
        backendTestResult={null}
        onTestBackend={async () => ({
          available: true,
          backend_name: "openai_compatible",
          backend_version: "1.0.0",
          endpoint: "http://127.0.0.1:1234/v1",
          error: null,
          capabilities: { native_structured_output: true },
          models: [],
        })}
        onCreate={onCreate}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Create Experiment" }));
    await waitFor(() =>
      expect(onCreate).toHaveBeenCalledWith(
        expect.objectContaining({
          backend: expect.objectContaining({
            backend_type: "openai_compatible",
            native_structured_output: true,
          }),
          protocol: expect.objectContaining({
            output_mode: "auto",
            prediction_feedback: "disabled",
            enable_action: true,
          }),
        }),
      ),
    );
  });

  it("displays per-quantity baseline comparisons, coverage, and context integrity warnings", () => {
    render(
      <div>
        <PredictionsView
          predictionFeedbackPolicy="resolved_outcomes"
          summary={{
            total: 2,
            evaluated: 1,
            pending: 0,
            unresolved: 0,
            invalidated: 0,
            missing: 1,
            abstained: 0,
            invalid: 0,
            duplicate: 0,
            expected_count: 2,
            coverage: 0.5,
            abstention_rate: 0.0,
            mean_absolute_error: null,
            mae_suppressed_mixed_units: true,
            directional_accuracy: 1.0,
            categorical_accuracy: null,
            within_tolerance_rate: 1.0,
            exact_match_rate: 0.0,
            before_intervention_accuracy: null,
            after_intervention_accuracy: null,
            calibration_bins: null,
            by_target: [
              {
                target_id: "t_hab_temp",
                component_id: "habitat",
                property_name: "temperature_k",
                unit: "K",
                kind: "numerical",
                horizon_ticks: 1,
                model: {
                  expected_count: 2,
                  total_records: 2,
                  evaluated_count: 1,
                  pending_count: 0,
                  missing_count: 1,
                  abstained_count: 0,
                  invalid_count: 0,
                  duplicate_count: 0,
                  unresolved_count: 0,
                  invalidated_count: 0,
                  coverage: 0.5,
                  abstention_rate: 0,
                  missing_rate: 0.5,
                  mae: 0.1,
                  rmse: 0.1,
                  mean_signed_error: -0.1,
                  within_tolerance_rate: 1.0,
                  exact_match_rate: 0,
                  directional_accuracy: 1.0,
                  accuracy: 1.0,
                  calibration_bins: null,
                },
                baselines: {
                  persistence: {
                    total_records: 2,
                    available_count: 2,
                    unavailable_count: 0,
                    evaluated_count: 2,
                    mae: 0.4,
                    rmse: 0.4,
                    mean_signed_error: -0.4,
                    within_tolerance_rate: 0,
                    exact_match_rate: 0,
                    directional_accuracy: 0,
                    accuracy: 0,
                    matched_pair_count: 1,
                    relative_mae_improvement: 0.75,
                    accuracy_delta: 1.0,
                  },
                  linear_extrapolation: {
                    total_records: 2,
                    available_count: 0,
                    unavailable_count: 2,
                    evaluated_count: 0,
                    mae: null,
                    rmse: null,
                    mean_signed_error: null,
                    within_tolerance_rate: null,
                    exact_match_rate: null,
                    directional_accuracy: null,
                    accuracy: null,
                    matched_pair_count: 0,
                    relative_mae_improvement: null,
                    accuracy_delta: null,
                  },
                },
              },
            ],
          }}
          predictions={[]}
          baselinePredictions={[]}
        />
        <InferenceMonitor
          manifest={null}
          budgetUsage={null}
          wsStatus="open"
          backendTestResult={null}
          events={[]}
          contextIntegrity={{
            total_checks: 1,
            confirmed_truncation_count: 1,
            suspected_truncation_count: 0,
            status: "confirmed_truncation",
            latest: {
              tick: 3,
              request_id: "inf-3",
              status: "confirmed_truncation",
              submitted_message_count: 6,
              submitted_context_chars: 18000,
              estimated_input_tokens: 4500,
              backend_input_tokens: 2048,
              backend_cached_tokens: null,
              configured_context_capacity_tokens: 2048,
              reserved_output_tokens: 1024,
              transformations: [],
              backend_reported_truncation: true,
              warnings: ["Backend reported explicit prompt truncation or context overflow."],
            },
          }}
        />
      </div>,
    );

    expect(screen.getByText("Suppressed (mixed physical units)")).toBeInTheDocument();
    expect(screen.getByText("feedback: resolved_outcomes")).toBeInTheDocument();
    expect(screen.getByText("Context Integrity Notice")).toBeInTheDocument();
    expect(screen.getByText("confirmed truncation")).toBeInTheDocument();
  });
});
