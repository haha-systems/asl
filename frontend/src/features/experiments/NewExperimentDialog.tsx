import { useEffect, useState } from "react";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { ErrorState } from "@/components/feedback/ErrorState";
import { Button } from "@/components/inputs/Button";
import { Checkbox } from "@/components/inputs/Checkbox";
import { Input } from "@/components/inputs/Input";
import { Select } from "@/components/inputs/Select";
import { Grid } from "@/components/layout/Grid";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Dialog } from "@/components/primitives/Dialog";
import { Caption } from "@/components/typography/Caption";
import { Heading } from "@/components/typography/Heading";
import { Label } from "@/components/typography/Label";
import type {
  BackendConfigPayload,
  BackendTestResponse,
  CreateExperimentRequest,
  ReferenceExperimentDescriptor,
  ScenarioDescriptor,
} from "@/types/api";

export interface NewExperimentDialogProps {
  open: boolean;
  onClose: () => void;
  scenarios: readonly ScenarioDescriptor[];
  referenceExperiments: readonly ReferenceExperimentDescriptor[];
  initialBackend: BackendConfigPayload;
  backendTestResult: BackendTestResponse | null;
  onTestBackend: (cfg: BackendConfigPayload) => Promise<BackendTestResponse>;
  onCreate: (req: CreateExperimentRequest) => Promise<void>;
}

/** Configuration dialog for inference connection, protocol, context policy, and experiment budgets. */
export function NewExperimentDialog({
  open,
  onClose,
  scenarios,
  referenceExperiments,
  initialBackend,
  backendTestResult,
  onTestBackend,
  onCreate,
}: NewExperimentDialogProps) {
  const [scenarioId, setScenarioId] = useState(
    scenarios[0]?.scenario_id ?? "odyssey_human_spacecraft",
  );
  const [referenceId, setReferenceId] = useState<string>("exp_b_electrical");
  const [seed, setSeed] = useState("101");

  const [backendType, setBackendType] = useState<"openai_compatible" | "scripted">(
    initialBackend.backend_type,
  );
  const [baseUrl, setBaseUrl] = useState(initialBackend.base_url || "http://127.0.0.1:8080/v1");
  const [modelId, setModelId] = useState(initialBackend.model_id);
  const [apiKey, setApiKey] = useState("");
  const [scriptedId, setScriptedId] = useState(initialBackend.scripted_experiment_id);
  const [nativeStructuredOutput, setNativeStructuredOutput] = useState(
    initialBackend.native_structured_output ?? false,
  );
  const [outputMode, setOutputMode] = useState<"auto" | "native_json_schema" | "prompt_json">(
    "auto",
  );

  const [temperature, setTemperature] = useState("0.2");
  const [topP, setTopP] = useState("0.95");
  const [maxTokens, setMaxTokens] = useState("1024");
  const [inferenceSeed, setInferenceSeed] = useState("");

  const [contextPolicy, setContextPolicy] = useState<"full" | "bounded" | "stateless">("bounded");
  const [maxTurns, setMaxTurns] = useState("6");
  const [includeManual, setIncludeManual] = useState(true);
  const [stepDelayS, setStepDelayS] = useState("0.0");
  const [maxTicks, setMaxTicks] = useState("12");
  const [maxActions, setMaxActions] = useState("12");
  const [maxRequests, setMaxRequests] = useState("24");
  const [predictionFeedback, setPredictionFeedback] = useState<
    "disabled" | "resolved_outcomes"
  >("disabled");
  const [contextWindowTokens, setContextWindowTokens] = useState("");
  const [strictIntegrity, setStrictIntegrity] = useState(false);
  const [predictionOnly, setPredictionOnly] = useState(false);
  const [evalPhase, setEvalPhase] = useState(false);

  const [testing, setTesting] = useState(false);
  const [creating, setCreating] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (scenarios.length > 0 && !scenarioId) {
      setScenarioId(scenarios[0]!.scenario_id);
    }
  }, [scenarioId, scenarios]);

  useEffect(() => {
    if (referenceId && referenceId !== "custom") {
      setScriptedId(referenceId);
      setPredictionOnly(referenceId.includes("prediction_only"));
      const match = referenceExperiments.find((r) => r.experiment_id === referenceId);
      if (match) {
        setSeed(String(match.seed));
      }
    }
  }, [referenceExperiments, referenceId]);

  const buildBackendPayload = (): BackendConfigPayload => ({
    backend_type: backendType,
    base_url: baseUrl.trim(),
    model_id: modelId.trim(),
    api_key: apiKey.trim() || null,
    timeout_s: 60,
    scripted_experiment_id: scriptedId,
    scripted_chunk_delay_s: 0.01,
    native_structured_output: nativeStructuredOutput,
  });

  const handleTest = async () => {
    setTesting(true);
    setLocalError(null);
    try {
      const res = await onTestBackend(buildBackendPayload());
      if (res.models.length > 0 && !modelId.trim()) {
        setModelId(res.models[0]!.model_id);
      }
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setTesting(false);
    }
  };

  const handleSubmit = async () => {
    setCreating(true);
    setLocalError(null);
    try {
      const req: CreateExperimentRequest = {
        scenario_id: scenarioId,
        reference_experiment_id: referenceId === "custom" ? null : referenceId,
        seed: Number(seed) || 101,
        backend: buildBackendPayload(),
        sampling: {
          temperature: Number(temperature) || 0.2,
          top_p: Number(topP) || 0.95,
          max_tokens: Number(maxTokens) || 1024,
          seed: inferenceSeed.trim() ? Number(inferenceSeed) : null,
        },
        protocol: {
          output_mode: outputMode,
          enable_action: !predictionOnly,
          prediction_feedback: predictionFeedback,
          tick_delay_s: Number(stepDelayS) || 0,
          context: {
            policy: contextPolicy,
            max_turns: Math.max(1, Number(maxTurns) || 6),
            include_operating_manual: includeManual,
            context_window_tokens: contextWindowTokens.trim()
              ? Math.max(256, Number(contextWindowTokens) || 256)
              : null,
            strict_integrity: strictIntegrity,
          },
          budget: {
            max_ticks: Math.max(1, Number(maxTicks) || 12),
            max_actions: predictionOnly ? 0 : Math.max(0, Number(maxActions) || 12),
            max_inference_requests: Math.max(1, Number(maxRequests) || 24),
          },
          evaluation: {
            phase: evalPhase ? "evaluation" : "learning",
            disable_context_writes: evalPhase,
          },
        },
        interventions: [],
      };
      await onCreate(req);
      onClose();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Configure New Experiment"
      description="Configure Odyssey simulation seed, inference provider, context policy, and resource budgets."
      width="lg"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={creating} onClick={() => void handleSubmit()}>
            Create Experiment
          </Button>
        </>
      }
    >
      <Stack gap="4">
        {localError && <ErrorState message={localError} />}

        <Stack gap="2">
          <Heading level={3}>1. Scenario & Reference Protocol</Heading>
          <Grid cols={3} gap="2">
            <div>
              <Label htmlFor="new-scenario">Scenario</Label>
              <Select
                id="new-scenario"
                value={scenarioId}
                onChange={(e) => setScenarioId(e.target.value)}
                options={
                  scenarios.length > 0
                    ? scenarios.map((s) => ({
                        value: s.scenario_id,
                        label: `${s.scenario_id} (v${s.scenario_version})`,
                      }))
                    : [{ value: "odyssey_human_spacecraft", label: "odyssey_human_spacecraft" }]
                }
              />
            </div>
            <div>
              <Label htmlFor="new-ref">Reference Experiment</Label>
              <Select
                id="new-ref"
                value={referenceId}
                onChange={(e) => setReferenceId(e.target.value)}
                options={[
                  ...referenceExperiments.map((r) => ({
                    value: r.experiment_id,
                    label: `${r.title} (${r.intervention_count} int)`,
                  })),
                  { value: "custom", label: "Custom (no scheduled faults)" },
                ]}
              />
            </div>
            <div>
              <Label htmlFor="new-seed">Simulation Seed</Label>
              <Input id="new-seed" mono value={seed} onChange={(e) => setSeed(e.target.value)} />
            </div>
          </Grid>
        </Stack>

        <Stack gap="2">
          <Row justify="between">
            <Heading level={3}>2. Inference Backend & Model</Heading>
            <Button size="xs" variant="secondary" loading={testing} onClick={() => void handleTest()}>
              Test Connection
            </Button>
          </Row>

          <Grid cols={2} gap="2">
            <div>
              <Label htmlFor="new-backend-type">Provider Mode</Label>
              <Select
                id="new-backend-type"
                value={backendType}
                onChange={(e) => {
                  const nextType = e.target.value as "openai_compatible" | "scripted";
                  setBackendType(nextType);
                  if (nextType === "openai_compatible") {
                    setNativeStructuredOutput(true);
                  } else {
                    setNativeStructuredOutput(false);
                  }
                }}
                options={[
                  { value: "scripted", label: "Deterministic Scripted Participant (No Server)" },
                  { value: "openai_compatible", label: "OpenAI-Compatible HTTP (Gemma / MLX / Ollama / LM Studio)" },
                ]}
              />
            </div>
            {backendType === "scripted" ? (
              <div>
                <Label htmlFor="new-scripted-profile">Scripted Scenario Script</Label>
                <Select
                  id="new-scripted-profile"
                  value={scriptedId}
                  onChange={(e) => setScriptedId(e.target.value)}
                  options={[
                    { value: "exp_a_nominal", label: "exp_a_nominal" },
                    { value: "exp_b_electrical", label: "exp_b_electrical" },
                    { value: "exp_c_thermal", label: "exp_c_thermal" },
                    { value: "exp_d_atmospheric", label: "exp_d_atmospheric" },
                    { value: "exp_e_conflicting_evidence", label: "exp_e_conflicting_evidence" },
                    {
                      value: "exp_e_conflicting_evidence_v2",
                      label: "exp_e_conflicting_evidence_v2",
                    },
                    {
                      value: "exp_e_conflicting_evidence_v2_prediction_only",
                      label: "exp_e_conflicting_evidence_v2_prediction_only",
                    },
                  ]}
                />
              </div>
            ) : (
              <div>
                <Label htmlFor="new-endpoint">Endpoint URL</Label>
                <Input
                  id="new-endpoint"
                  mono
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://127.0.0.1:8080/v1"
                />
              </div>
            )}
          </Grid>

          {backendType === "openai_compatible" && (
            <Grid cols={2} gap="2">
              <div>
                <Label htmlFor="new-model">Model Identifier</Label>
                {backendTestResult?.models && backendTestResult.models.length > 0 ? (
                  <Select
                    id="new-model"
                    value={modelId}
                    onChange={(e) => setModelId(e.target.value)}
                    options={backendTestResult.models.map((m) => ({
                      value: m.model_id,
                      label: m.model_id,
                    }))}
                  />
                ) : (
                  <Input
                    id="new-model"
                    mono
                    value={modelId}
                    onChange={(e) => setModelId(e.target.value)}
                    placeholder="e.g. google/gemma-4-e2b"
                  />
                )}
              </div>
              <div>
                <Label htmlFor="new-apikey">API Key (optional, never persisted)</Label>
                <Input
                  id="new-apikey"
                  type="password"
                  mono
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder="Leave blank for local server"
                />
              </div>
            </Grid>
          )}

          <Row gap="4" wrap>
            <Checkbox
              checked={nativeStructuredOutput}
              onChange={setNativeStructuredOutput}
              label="Native JSON Schema structured output (LM Studio / OpenAI)"
            />
          </Row>

          {backendTestResult && (
            <Row gap="2">
              <StatusIndicator
                compact
                tone={backendTestResult.available ? "nominal" : "fault"}
                label={backendTestResult.available ? "CONNECTED" : "UNAVAILABLE"}
              />
              <Caption mono>
                {backendTestResult.backend_name} ({backendTestResult.models.length} models ·
                structured={String(Boolean(backendTestResult.capabilities?.native_structured_output))})
                {backendTestResult.error ? ` — ${backendTestResult.error}` : ""}
              </Caption>
            </Row>
          )}
        </Stack>

        <Stack gap="2">
          <Heading level={3}>3. Context Policy, Sampling & Budgets</Heading>
          <Grid cols={4} gap="2">
            <div>
              <Label htmlFor="new-ctx-policy">Context Policy</Label>
              <Select
                id="new-ctx-policy"
                value={contextPolicy}
                onChange={(e) =>
                  setContextPolicy(e.target.value as "full" | "bounded" | "stateless")
                }
                options={[
                  { value: "full", label: "Full history" },
                  { value: "bounded", label: "Bounded window" },
                  { value: "stateless", label: "Stateless (current tick)" },
                ]}
              />
            </div>
            <div>
              <Label htmlFor="new-max-turns">Max Context Turns</Label>
              <Input
                id="new-max-turns"
                mono
                value={maxTurns}
                disabled={contextPolicy !== "bounded"}
                onChange={(e) => setMaxTurns(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor="new-temp">Temperature</Label>
              <Input id="new-temp" mono value={temperature} onChange={(e) => setTemperature(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-topp">Top P</Label>
              <Input id="new-topp" mono value={topP} onChange={(e) => setTopP(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-maxtok">Max Output Tokens</Label>
              <Input id="new-maxtok" mono value={maxTokens} onChange={(e) => setMaxTokens(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-infseed">Inference Seed</Label>
              <Input id="new-infseed" mono placeholder="Optional" value={inferenceSeed} onChange={(e) => setInferenceSeed(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-ticks">Max Ticks</Label>
              <Input id="new-ticks" mono value={maxTicks} onChange={(e) => setMaxTicks(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-reqs">Max Inference Reqs</Label>
              <Input id="new-reqs" mono value={maxRequests} onChange={(e) => setMaxRequests(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-actions">Max Actions</Label>
              <Input id="new-actions" mono value={maxActions} onChange={(e) => setMaxActions(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-output-mode">Output Mode</Label>
              <Select
                id="new-output-mode"
                value={outputMode}
                onChange={(e) =>
                  setOutputMode(e.target.value as "auto" | "native_json_schema" | "prompt_json")
                }
                options={[
                  { value: "auto", label: "Auto (native if enabled)" },
                  { value: "native_json_schema", label: "Require native json_schema" },
                  { value: "prompt_json", label: "Prompt-based JSON only" },
                ]}
              />
            </div>
            <div>
              <Label htmlFor="new-delay">Step Delay (s)</Label>
              <Input id="new-delay" mono value={stepDelayS} onChange={(e) => setStepDelayS(e.target.value)} />
            </div>
            <div>
              <Label htmlFor="new-feedback-policy">Prediction Feedback</Label>
              <Select
                id="new-feedback-policy"
                value={predictionFeedback}
                onChange={(e) =>
                  setPredictionFeedback(
                    e.target.value as "disabled" | "resolved_outcomes",
                  )
                }
                options={[
                  { value: "disabled", label: "Disabled (no outcome leak)" },
                  { value: "resolved_outcomes", label: "Resolved outcomes only" },
                ]}
              />
            </div>
            <div>
              <Label htmlFor="new-ctx-window">Context Window (tokens)</Label>
              <Input
                id="new-ctx-window"
                mono
                placeholder="Optional e.g. 8192"
                value={contextWindowTokens}
                onChange={(e) => setContextWindowTokens(e.target.value)}
              />
            </div>
          </Grid>

          <Row gap="4" wrap>
            <Checkbox
              checked={includeManual}
              onChange={setIncludeManual}
              label="Include Odyssey Operating Manual in participant context"
            />
            <Checkbox
              checked={predictionOnly}
              onChange={setPredictionOnly}
              label="Prediction-only mode (block participant actions)"
            />
            <Checkbox
              checked={strictIntegrity}
              onChange={setStrictIntegrity}
              label="Strict context integrity (halt on truncation)"
            />
            <Checkbox
              checked={evalPhase}
              onChange={setEvalPhase}
              label="Isolated Evaluation Phase (disable context writes)"
            />
          </Row>
        </Stack>
      </Stack>
    </Dialog>
  );
}
