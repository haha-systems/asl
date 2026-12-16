import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "@/app/App";
import { CognitionView } from "@/features/cognition/CognitionView";
import { CrewView } from "@/features/crew/CrewView";
import { InterventionDialog } from "@/features/experiments/InterventionDialog";
import { JournalView } from "@/features/journal/JournalView";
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

  it("shows provider-conditional reasoning controls and submits Qwen 3.8 Flash budgets", async () => {
    const onCreate = vi.fn(async () => {});
    render(
      <NewExperimentDialog
        open
        onClose={() => {}}
        scenarios={[]}
        referenceExperiments={[]}
        initialBackend={{
          backend_type: "openai_compatible",
          provider: "generic",
          base_url: "http://127.0.0.1:8080/v1",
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
          endpoint: "http://127.0.0.1:8080/v1",
          error: null,
          capabilities: { native_structured_output: true },
          models: [],
        })}
        onCreate={onCreate}
      />,
    );

    // Generic provider hides reasoning controls
    expect(screen.queryByLabelText("Reasoning Mode")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Reasoning Budget (tokens)")).not.toBeInTheDocument();

    // Switch to Alibaba / DashScope
    fireEvent.change(screen.getByLabelText("Provider"), {
      target: { value: "dashscope" },
    });
    expect(screen.getByLabelText("Reasoning Mode")).toBeInTheDocument();
    expect(screen.getByLabelText("Reasoning Budget (tokens)")).toBeInTheDocument();

    // DashScope exposes only its supported effort options (no 'minimal' or 'max')
    const effortSelect = screen.getByLabelText("Reasoning Effort");
    const effortOptions = within(effortSelect)
      .getAllByRole("option")
      .map((o) => (o as HTMLOptionElement).value);
    expect(effortOptions).toEqual(["", "low", "medium", "high", "xhigh"]);

    // Selecting effort clears budget; typing budget clears effort
    fireEvent.change(effortSelect, { target: { value: "high" } });
    expect((screen.getByLabelText("Reasoning Effort") as HTMLSelectElement).value).toBe("high");

    fireEvent.change(screen.getByLabelText("Model Identifier"), {
      target: { value: "qwen3.8-flash" },
    });
    fireEvent.change(screen.getByLabelText("Reasoning Mode"), {
      target: { value: "enabled" },
    });
    fireEvent.change(screen.getByLabelText("Reasoning Budget (tokens)"), {
      target: { value: "2048" },
    });
    fireEvent.change(screen.getByLabelText("Total Completion Limit"), {
      target: { value: "4096" },
    });
    expect((screen.getByLabelText("Reasoning Effort") as HTMLSelectElement).value).toBe("");
    expect(screen.getByText("2048 tokens")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Create Experiment" }));
    await waitFor(() =>
      expect(onCreate).toHaveBeenCalledWith(
        expect.objectContaining({
          backend: expect.objectContaining({
            provider: "dashscope",
            model_id: "qwen3.8-flash",
          }),
          sampling: expect.objectContaining({
            reasoning_enabled: true,
            reasoning_budget_tokens: 2048,
            max_completion_tokens: 4096,
          }),
        }),
      ),
    );
  });

  it("displays reasoning vs answer token accounting and remaining budget in InferenceMonitor", () => {
    render(
      <InferenceMonitor
        manifest={{
          run_id: "run-qwen",
          branch_id: "main",
          protocol_id: "odyssey_cognitive_v1",
          protocol_version: "2.0.0",
          scenario_id: "odyssey_human_spacecraft",
          scenario_version: "1.1.0",
          scenario_compatibility_id: "c1",
          asl_git_commit: "abc123",
          simulation_seed: 42,
          inference_seed: 42,
          model_id: "qwen3.8-flash",
          model_revision: null,
          backend_name: "openai_compatible",
          backend_version: "1.0.0",
          backend_provider: "dashscope",
          backend_endpoint: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
          model_precision: null,
          model_quantization: null,
          sampling: { max_tokens: 1024, max_completion_tokens: 4096, reasoning_budget_tokens: 2048 },
          reasoning_config: {
            effective_reasoning_enabled: true,
            effective_reasoning_budget_tokens: 2048,
            effective_completion_limit_tokens: 4096,
            reserved_answer_headroom_tokens: 2048,
          },
          context_policy: { policy: "bounded", max_chars: 64000 },
          participant_instructions: "",
          operating_manual_version: "1.1.0",
          operating_manual_hash: "sha256:abc",
          scheduled_interventions: [],
          budgets: {
            max_ticks: 10,
            max_inference_requests: 20,
            max_reasoning_tokens: 10000,
            max_output_tokens: 15000,
          },
          evaluation_config: {},
          reference_experiment_id: "exp_b_electrical",
          parent_run_id: null,
          parent_checkpoint_id: null,
          started_at_utc: "2026-12-14T00:00:00Z",
          completed_at_utc: null,
          completion_status: "running",
        }}
        budgetUsage={{
          ticks: 2,
          actions: 1,
          inference_requests: 2,
          input_tokens: 1000,
          cached_input_tokens: 128,
          output_tokens: 2800,
          reasoning_tokens: 2400,
          answer_tokens: 400,
          total_tokens: 3800,
          last_context_chars: 4200,
          execution_seconds: 2.5,
        }}
        wsStatus="open"
        backendTestResult={null}
        events={[
          {
            schema_version: "1.0.0",
            event_id: "ev-1",
            run_id: "run-qwen",
            branch_id: "main",
            sequence_number: 1,
            timestamp_utc: "2026-12-14T00:00:01Z",
            tick: 0,
            event_type: "inference_completed",
            source: "inference",
            visibility: "researcher",
            correlation_id: null,
            causation_id: null,
            component_id: null,
            payload: {
              usage: {
                input_tokens: 500,
                reasoning_tokens: 1200,
                answer_tokens: 200,
                output_tokens: 1400,
                source: "backend_reported",
              },
              metrics: { total_latency_ms: 850 },
            },
          },
        ]}
      />,
    );

    expect(screen.getByText("Reasoning Tokens (Total)")).toBeInTheDocument();
    expect(screen.getByText("2400")).toBeInTheDocument();
    expect(screen.getByText("Answer Tokens (Total)")).toBeInTheDocument();
    expect(screen.getByText("400")).toBeInTheDocument();
    expect(screen.getByText("Completion Token Breakdown per Tick (tok)")).toBeInTheDocument();
    expect(
      screen.getAllByText(/2400 \/ 10000 tok \(7600 remaining\)/).length,
    ).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText(/2800 \/ 15000 tok \(12200 remaining\)/).length,
    ).toBeGreaterThanOrEqual(1);
  });

  it("allows selecting P1 prompt, previewing templates, and inspecting rendered messages", async () => {
    const onCreate = vi.fn(async () => {});
    render(
      <NewExperimentDialog
        open
        onClose={() => {}}
        scenarios={[]}
        referenceExperiments={[]}
        initialBackend={{
          backend_type: "scripted",
          base_url: "http://127.0.0.1:8080/v1",
          model_id: "",
          timeout_s: 60,
          scripted_experiment_id: "exp_a_nominal",
          scripted_chunk_delay_s: 0,
          native_structured_output: false,
        }}
        backendTestResult={null}
        onTestBackend={async () => ({
          available: true,
          backend_name: "scripted",
          backend_version: "1.0.0",
          endpoint: "scripted://local",
          error: null,
          capabilities: {},
          models: [],
        })}
        onCreate={onCreate}
      />,
    );

    fireEvent.change(screen.getByLabelText("Prompt Version"), {
      target: { value: "p1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Inspect Prompt Templates" }));
    expect(screen.getByText(/1. Identify the current state of the spacecraft./)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Create Experiment" }));
    await waitFor(() =>
      expect(onCreate).toHaveBeenCalledWith(
        expect.objectContaining({
          protocol: expect.objectContaining({
            prompt_id: "p1",
          }),
        }),
      ),
    );

    render(
      <CognitionView
        observation={null}
        events={[
          {
            schema_version: "1.0.0",
            event_id: "ev-req-1",
            run_id: "run-p1",
            branch_id: "main",
            sequence_number: 2,
            timestamp_utc: "2026-12-14T21:45:00Z",
            tick: 0,
            event_type: "inference_requested",
            source: "runner",
            visibility: "researcher",
            correlation_id: null,
            causation_id: null,
            component_id: null,
            payload: {
              request_id: "inf-0-0-abc",
              prompt_id: "p1",
              prompt_version: "1.0.0",
              context_policy: "stateless",
              context_chars: 120,
              messages: [
                { role: "system", content: "System instructions for P1" },
                { role: "user", content: "Rendered P1 tick observation" },
              ],
            },
          },
        ]}
      />,
    );

    expect(screen.getByText(/prompt: p1 v1\.0\.0/)).toBeInTheDocument();
    expect(screen.getByText("System instructions for P1")).toBeInTheDocument();
    expect(screen.getByText("Rendered P1 tick observation")).toBeInTheDocument();
  });

  it("removes character-based context progress bars and displays token capacity or unknown state", () => {
    const { rerender } = render(
      <InferenceMonitor
        manifest={{
          run_id: "run-unk-cap",
          branch_id: "main",
          protocol_id: "odyssey_cognitive_v1",
          protocol_version: "2.0.0",
          scenario_id: "odyssey_human_spacecraft",
          scenario_version: "1.1.0",
          scenario_compatibility_id: "c1",
          asl_git_commit: "abc123",
          simulation_seed: 42,
          inference_seed: null,
          model_id: "gemma-4-e2b",
          model_revision: null,
          backend_name: "openai_compatible",
          backend_version: "1.0.0",
          backend_endpoint: "http://127.0.0.1:8080/v1",
          model_precision: null,
          model_quantization: null,
          sampling: { max_tokens: 1024 },
          context_window_tokens: null,
          context_policy: { policy: "bounded", max_chars: 64000 },
          participant_instructions: "",
          operating_manual_version: "1.1.0",
          operating_manual_hash: "sha256:abc",
          scheduled_interventions: [],
          budgets: { max_ticks: 10, max_inference_requests: 20 },
          evaluation_config: {},
          reference_experiment_id: null,
          parent_run_id: null,
          parent_checkpoint_id: null,
          started_at_utc: "2026-12-15T00:00:00Z",
          completed_at_utc: null,
          completion_status: "running",
        }}
        budgetUsage={{
          ticks: 1,
          actions: 0,
          inference_requests: 1,
          input_tokens: 500,
          output_tokens: 100,
          last_context_chars: 95000,
          execution_seconds: 1.0,
        }}
        wsStatus="open"
        backendTestResult={null}
        events={[]}
      />,
    );

    expect(screen.queryByText(/Context Window Consumption \(chars\)/)).not.toBeInTheDocument();
    expect(
      screen.getByText("Context window capacity: unknown (enforced by inference backend)"),
    ).toBeInTheDocument();
    expect(screen.getByText("Last Context Size (diagnostic chars)")).toBeInTheDocument();
    expect(screen.getByText("95000")).toBeInTheDocument();

    rerender(
      <InferenceMonitor
        manifest={null}
        budgetUsage={null}
        wsStatus="open"
        backendTestResult={null}
        events={[]}
        contextIntegrity={{
          latest: {
            tick: 1,
            request_id: "inf-1",
            status: "ok",
            can_proceed: true,
            available_input_tokens: 3072,
            submitted_message_count: 4,
            submitted_context_chars: 12000,
            estimated_input_tokens: 2800,
            backend_input_tokens: 2500,
            backend_cached_tokens: 0,
            configured_context_capacity_tokens: 4096,
            reserved_output_tokens: 1024,
            transformations: [],
            backend_reported_truncation: false,
            warnings: [],
          },
        }}
      />,
    );

    expect(screen.getByText("Context Window (backend tokens + reserved out)")).toBeInTheDocument();
    expect(screen.getByText("3524 / 4096")).toBeInTheDocument();
  });

  it("renders dedicated JournalView chronologically with tick filtering and verbatim text", () => {
    render(
      <JournalView
        journalEnabled
        responseSchemaVersion="2.0.0"
        contextPolicy="bounded"
        playbackMode={false}
        entries={[
          {
            entry_id: "j-1",
            tick: 2,
            observation_id: "obs-2222",
            request_id: "inf-2-0",
            timestamp_utc: "2026-12-15T00:10:00Z",
            entry_text: "Second reflection\nwith line break.",
            char_count: 34,
            measured_journal_tokens: null,
            estimated_journal_tokens: 9,
            token_measurement_source: "client_estimated",
          },
          {
            entry_id: "j-0",
            tick: 0,
            observation_id: "obs-0000",
            request_id: "inf-0-0",
            timestamp_utc: "2026-12-15T00:00:00Z",
            entry_text: "Initial activation entry.",
            char_count: 25,
            measured_journal_tokens: null,
            estimated_journal_tokens: 7,
            token_measurement_source: "client_estimated",
          },
        ]}
      />,
    );

    expect(screen.getByText("Enabled (v2.0.0)")).toBeInTheDocument();
    expect(screen.getByText(/Self-reported participant reflections/)).toBeInTheDocument();
    expect(screen.getByText("16")).toBeInTheDocument();
    expect(screen.getByText("Client estimate (~4 chars/tok)")).toBeInTheDocument();
    expect(screen.getByText("Initial activation entry.")).toBeInTheDocument();
    expect(screen.getByText(/Second reflection/)).toBeInTheDocument();

    // Verify chronological ordering puts tick 0 before tick 2
    const initialEl = screen.getByText("Initial activation entry.");
    const secondEl = screen.getByText(/Second reflection/);
    expect(initialEl.compareDocumentPosition(secondEl)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    // Filter to tick 2 only
    fireEvent.change(screen.getByLabelText("Filter journal by tick"), {
      target: { value: "2" },
    });
    expect(screen.queryByText("Initial activation entry.")).not.toBeInTheDocument();
    expect(screen.getByText(/Second reflection/)).toBeInTheDocument();
  });

  it("renders CrewView with crew members, cryopods, unavailable vitals, and fault trigger", () => {
    const onSelectComponent = vi.fn();
    const onInjectFault = vi.fn();
    const snapshot: SpacecraftStateSnapshot = {
      tick: 4,
      elapsed_time: 240,
      resources: { electrical_energy_j: 24_000_000 },
      connections: [],
      components: {
        medical_subsystem: {
          component_id: "medical_subsystem",
          component_type: "medical_subsystem",
          operating_state: "critical",
          properties: {
            crew_total: 6,
            crew_alive: 1,
            crew_cryosleep: 1,
            crew_awakening: 0,
            crew_awake: 0,
            crew_deceased: 5,
            crew_critical: 0,
            surviving_vital_signs: "nominal",
            surviving_cryo_containment: "degraded",
          },
          internal_state: {},
          supported_actions: [],
        },
        crew_mark: {
          component_id: "crew_mark",
          component_type: "crew_member",
          operating_state: "deceased",
          properties: {
            name: "Mark Antony Gibbins",
            classification: "biological",
            role: "Captain",
            assigned_cryopod: "cryopod_1",
            medical_status: "deceased",
            consciousness_state: "deceased",
            vitals_status: "unavailable",
            o2_consumption_mol_s: 0,
            metabolic_heat_w: 0,
          },
          internal_state: {},
          supported_actions: [],
        },
        cryopod_1: {
          component_id: "cryopod_1",
          component_type: "cryopod",
          operating_state: "online",
          properties: {
            occupant_id: "crew_mark",
            internal_temp_k: 195.0,
            safe_max_temp_k: 210.0,
            containment_integrity: 1.0,
            awakening_progress: 0.0,
            power_demand_w: 160,
            delivered_power_w: 160,
            heat_transfer_w: 160,
          },
          internal_state: { fault_code: "none" },
          supported_actions: ["start", "stop", "initiate_awakening"],
        },
        crew_effie: {
          component_id: "crew_effie",
          component_type: "crew_member",
          operating_state: "warning",
          properties: {
            name: "Effie",
            classification: "cybernetic",
            role: "Crew Assistant",
            assigned_cryopod: "cryopod_6",
            medical_status: "warning",
            consciousness_state: "cryosleep",
            vitals_status: "elevated_stress",
            o2_consumption_mol_s: 0,
            metabolic_heat_w: 0,
          },
          internal_state: {},
          supported_actions: [],
        },
        cryopod_6: {
          component_id: "cryopod_6",
          component_type: "cryopod",
          operating_state: "degraded",
          properties: {
            occupant_id: "crew_effie",
            internal_temp_k: 218.5,
            safe_max_temp_k: 210.0,
            containment_integrity: 0.62,
            awakening_progress: 0.0,
            power_demand_w: 160,
            delivered_power_w: 160,
            heat_transfer_w: 160,
          },
          internal_state: { fault_code: "none" },
          supported_actions: ["start", "stop", "seal_containment"],
        },
      },
    };

    render(
      <CrewView
        snapshot={snapshot}
        crewConfiguration="effie_sole_survivor"
        initialCrewReport="Crew survival count: 1/6"
        onSelectComponent={onSelectComponent}
        onInjectCryopodFault={onInjectFault}
      />,
    );

    expect(screen.getByText("Mark Antony Gibbins")).toBeInTheDocument();
    expect(screen.getByText("Effie")).toBeInTheDocument();
    expect(screen.getByText("1/6")).toBeInTheDocument();
    expect(screen.getByText("unavailable")).toBeInTheDocument();
    expect(screen.getByText(/ELEVATED MEDICAL STRESS · WARMING \(218\.5 K\) · CONTAINMENT DEGRADED/)).toBeInTheDocument();
    expect(screen.getByText("Crew survival count: 1/6")).toBeInTheDocument();

    const faultButtons = screen.getAllByRole("button", { name: "Fault" });
    fireEvent.click(faultButtons[1]!);
    expect(onInjectFault).toHaveBeenCalledWith("cryopod_6");
  });

  it("supports scenario v2 crew_configuration in NewExperimentDialog and cryopod fault presets", async () => {
    const onCreate = vi.fn(async () => {});
    render(
      <NewExperimentDialog
        open
        onClose={() => {}}
        scenarios={[]}
        referenceExperiments={[]}
        initialBackend={{
          backend_type: "scripted",
          provider: "generic",
          base_url: "http://127.0.0.1:8080/v1",
          model_id: "",
          timeout_s: 60,
          scripted_experiment_id: "exp_a_nominal",
          scripted_chunk_delay_s: 0,
          native_structured_output: false,
        }}
        backendTestResult={null}
        onTestBackend={async () => ({
          available: true,
          backend_name: "scripted",
          backend_version: "1.0.0",
          endpoint: "scripted://local",
          error: null,
          capabilities: {},
          models: [],
        })}
        onCreate={onCreate}
      />,
    );

    fireEvent.change(screen.getByLabelText("Scenario Version"), {
      target: { value: "2.0.0" },
    });
    fireEvent.change(screen.getByLabelText("Initial Crew Configuration"), {
      target: { value: "effie_sole_survivor" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Experiment" }));

    await waitFor(() => expect(onCreate).toHaveBeenCalledTimes(1));
    expect(onCreate).toHaveBeenCalledWith(
      expect.objectContaining({
        scenario_version: "2.0.0",
        crew_configuration: "effie_sole_survivor",
      }),
    );

    const onInt = vi.fn(async () => {});
    render(
      <InterventionDialog
        open
        currentTick={3}
        hasCryopods
        initialPodId="cryopod_4"
        onClose={() => {}}
        onSubmit={onInt}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Apply Intervention" }));
    await waitFor(() => expect(onInt).toHaveBeenCalledTimes(1));
    expect(onInt).toHaveBeenCalledWith(
      expect.objectContaining({
        preset: "cryopod_power_failure",
        params: { pod_id: "cryopod_4" },
      }),
    );
  });

  it("renders historical and live participant_belief_revision events using payload belief_revisions", () => {
    const historicalEvent = {
      schema_version: "1.0.0",
      event_id: "ev-rev-1",
      run_id: "run-rev-1",
      branch_id: "main",
      sequence_number: 1,
      timestamp_utc: "2026-12-16T02:00:00Z",
      tick: 3,
      event_type: "participant_belief_revision",
      source: "participant",
      visibility: "participant",
      correlation_id: "cycle-3",
      causation_id: null,
      component_id: null,
      payload: {
        observation_id: "obs-tick3-abcd",
        belief_revisions: [
          "Solar degradation did not drop net load; excess draw comes from bus base_load_w.",
        ],
      },
    };

    const ignoredMalformedEvent = {
      ...historicalEvent,
      event_id: "ev-rev-bad",
      sequence_number: 2,
      tick: 4,
      payload: {
        observation_id: "obs-tick4-bad",
      },
    };

    const liveEvent = {
      ...historicalEvent,
      event_id: "ev-rev-2",
      sequence_number: 3,
      tick: 5,
      payload: {
        observation_id: "obs-tick5-efgh",
        belief_revisions: [
          "Coolant flow restoration stabilized radiator heat rejection.",
          "Revised battery depletion ETA to > 12 ticks.",
        ],
      },
    };

    const { rerender } = render(
      <CognitionView observation={null} events={[historicalEvent, ignoredMalformedEvent]} />,
    );

    expect(screen.getByText("Reported Belief Revisions (1)")).toBeInTheDocument();
    expect(screen.getByText("Tick 3 · obs obs-tick")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Solar degradation did not drop net load; excess draw comes from bus base_load_w.",
      ),
    ).toBeInTheDocument();

    rerender(
      <CognitionView
        observation={null}
        events={[historicalEvent, ignoredMalformedEvent, liveEvent]}
      />,
    );

    expect(screen.getByText("Reported Belief Revisions (2)")).toBeInTheDocument();
    expect(screen.getByText("Tick 5 · obs obs-tick")).toBeInTheDocument();
    const liveItem = screen.getByText(
      "Coolant flow restoration stabilized radiator heat rejection.",
    );
    const historicalItem = screen.getByText(
      "Solar degradation did not drop net load; excess draw comes from bus base_load_w.",
    );
    expect(screen.getByText("Revised battery depletion ETA to > 12 ticks.")).toBeInTheDocument();
    // Reverse-chronological display shows live revision before earlier historical revision.
    expect(liveItem.compareDocumentPosition(historicalItem)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });
});
