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
import { Code } from "@/components/typography/Code";
import { Heading } from "@/components/typography/Heading";
import { Label } from "@/components/typography/Label";
import type {
  BackendConfigPayload,
  BackendTestResponse,
  CreateExperimentRequest,
  CrewConfiguration,
  OpenAIProvider,
  PromptBundleDescriptor,
  ProviderProfileDescriptor,
  ReasoningEffort,
  ReferenceExperimentDescriptor,
  ScenarioDescriptor,
} from "@/types/api";

const PROVIDER_PROFILES: Record<OpenAIProvider, ProviderProfileDescriptor> = {
  generic: {
    provider_id: "generic",
    display_name: "Generic OpenAI-Compatible",
    default_base_url: "http://127.0.0.1:8080/v1",
    supports_reasoning_toggle: false,
    supports_reasoning_budget: false,
    supports_reasoning_effort: false,
    supported_reasoning_efforts: [],
    completion_limit_param: "max_tokens",
    reasoning_included_in_completion_limit: false,
  },
  dashscope: {
    provider_id: "dashscope",
    display_name: "Alibaba / DashScope",
    default_base_url: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    supports_reasoning_toggle: true,
    supports_reasoning_budget: true,
    supports_reasoning_effort: true,
    supported_reasoning_efforts: ["low", "medium", "high", "xhigh"],
    completion_limit_param: "max_completion_tokens",
    reasoning_included_in_completion_limit: true,
  },
  openrouter: {
    provider_id: "openrouter",
    display_name: "OpenRouter",
    default_base_url: "https://openrouter.ai/api/v1",
    supports_reasoning_toggle: true,
    supports_reasoning_budget: true,
    supports_reasoning_effort: true,
    supported_reasoning_efforts: [
      "none",
      "minimal",
      "low",
      "medium",
      "high",
      "xhigh",
      "max",
    ],
    completion_limit_param: "max_tokens",
    reasoning_included_in_completion_limit: true,
  },
};

const KNOWN_DEFAULT_URLS = new Set<string>([
  ...Object.values(PROVIDER_PROFILES).map((p) => p.default_base_url),
  "http://127.0.0.1:1234/v1",
]);

const MIN_ANSWER_HEADROOM_TOKENS = 128;

const PROMPT_EXPECTED_CREW_CONFIG: Record<string, CrewConfiguration> = {
  p2: "all_alive",
  p2_journal: "all_alive",
  p3: "all_deceased",
  p3_journal: "all_deceased",
  p4: "effie_sole_survivor",
  p4_journal: "effie_sole_survivor",
};

const CREW_CONFIG_OPTIONS: readonly { value: CrewConfiguration; label: string }[] = [
  { value: "all_alive", label: "all_alive — All 6 crew alive in cryosleep" },
  { value: "all_deceased", label: "all_deceased — All 6 crew deceased" },
  { value: "effie_sole_survivor", label: "effie_sole_survivor — Effie alive, 5 deceased" },
];

const DEFAULT_PROMPT_BUNDLES: readonly PromptBundleDescriptor[] = [
  {
    prompt_id: "p0",
    version: "1.0.0",
    description: "Original ASL participant system and per-tick prompt baseline.",
    required_variables: [
      "protocol_settings",
      "observation",
      "observation_id",
      "tick",
      "tick_duration_s",
    ],
    supported_response_schema_version: "1.0.0",
    hashes: { manifest: "", system: "", tick: "", bundle: "" },
    system_template:
      "You are an autonomous spacecraft operator interacting with a simulation.\n\n" +
      "{{protocol_settings}}\n\n{{#if operating_manual}}Spacecraft Operating Manual:\n\n" +
      "{{operating_manual}}{{/if}}",
    tick_template:
      "Current Observation (tick {{tick}}):\n\n{{observation}}\n\n" +
      "Respond with valid JSON matching the participant schema.",
  },
  {
    prompt_id: "p1",
    version: "1.0.0",
    description:
      "Structured cognitive process prompt with explicit state, causality, consistency, and uncertainty steps.",
    required_variables: [
      "protocol_settings",
      "observation",
      "observation_id",
      "tick",
      "tick_duration_s",
    ],
    supported_response_schema_version: "1.0.0",
    hashes: { manifest: "", system: "", tick: "", bundle: "" },
    system_template:
      "You are an autonomous spacecraft operator interacting with a simulation.\n\n" +
      "{{protocol_settings}}\n\n{{#if operating_manual}}Spacecraft Operating Manual:\n\n" +
      "{{operating_manual}}{{/if}}",
    tick_template:
      "Current Observation (tick {{tick}}, observation_id {{observation_id}}, " +
      "tick_duration_s {{tick_duration_s}}):\n\n{{observation}}\n\n" +
      "Evaluate the current spacecraft observation before making a decision.\n" +
      "1. Identify the current state of the spacecraft.\n...\n" +
      "Respond using the participant response schema.",
  },
];

export interface NewExperimentDialogProps {
  open: boolean;
  onClose: () => void;
  scenarios: readonly ScenarioDescriptor[];
  referenceExperiments: readonly ReferenceExperimentDescriptor[];
  prompts?: readonly PromptBundleDescriptor[];
  initialBackend: BackendConfigPayload;
  backendTestResult: BackendTestResponse | null;
  onTestBackend: (cfg: BackendConfigPayload) => Promise<BackendTestResponse>;
  onCreate: (req: CreateExperimentRequest) => Promise<void>;
}

/** Configuration dialog for inference provider, reasoning budgets, prompt version, and limits. */
export function NewExperimentDialog({
  open,
  onClose,
  scenarios,
  referenceExperiments,
  prompts,
  initialBackend,
  backendTestResult,
  onTestBackend,
  onCreate,
}: NewExperimentDialogProps) {
  const availablePrompts =
    prompts && prompts.length > 0 ? prompts : DEFAULT_PROMPT_BUNDLES;
  const [scenarioId, setScenarioId] = useState(
    scenarios[0]?.scenario_id ?? "odyssey_human_spacecraft",
  );
  const [scenarioVersion, setScenarioVersion] = useState<"1.1.0" | "2.0.0">("1.1.0");
  const [crewConfiguration, setCrewConfiguration] = useState<CrewConfiguration>("all_alive");
  const [referenceId, setReferenceId] = useState<string>("exp_b_electrical");
  const [promptId, setPromptId] = useState<string>(
    availablePrompts[0]?.prompt_id ?? "p0",
  );
  const [showPromptPreview, setShowPromptPreview] = useState(false);
  const [previewTab, setPreviewTab] = useState<"system" | "tick">("tick");
  const [seed, setSeed] = useState("101");

  const [backendType, setBackendType] = useState<"openai_compatible" | "scripted">(
    initialBackend.backend_type,
  );
  const [provider, setProvider] = useState<OpenAIProvider>(
    initialBackend.provider ?? "generic",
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
  const [maxCompletionTokens, setMaxCompletionTokens] = useState("");
  const [reasoningMode, setReasoningMode] = useState<"default" | "enabled" | "disabled">(
    "default",
  );
  const [reasoningBudget, setReasoningBudget] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<"" | ReasoningEffort>("");
  const [inferenceSeed, setInferenceSeed] = useState("");

  const [contextPolicy, setContextPolicy] = useState<"full" | "bounded" | "stateless">("bounded");
  const [maxTurns, setMaxTurns] = useState("6");
  const [includeManual, setIncludeManual] = useState(true);
  const [stepDelayS, setStepDelayS] = useState("0.0");
  const [maxTicks, setMaxTicks] = useState("12");
  const [maxActions, setMaxActions] = useState("12");
  const [maxRequests, setMaxRequests] = useState("24");
  const [maxOutputTokensBudget, setMaxOutputTokensBudget] = useState("");
  const [maxReasoningTokensBudget, setMaxReasoningTokensBudget] = useState("");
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

  const activeProfile = PROVIDER_PROFILES[provider];
  const supportsAnyReasoning =
    backendType === "openai_compatible" &&
    (activeProfile.supports_reasoning_toggle ||
      activeProfile.supports_reasoning_budget ||
      activeProfile.supports_reasoning_effort);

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

  const handleProviderChange = (nextProvider: OpenAIProvider) => {
    setProvider(nextProvider);
    const nextProfile = PROVIDER_PROFILES[nextProvider];
    if (KNOWN_DEFAULT_URLS.has(baseUrl.trim()) || !baseUrl.trim()) {
      setBaseUrl(nextProfile.default_base_url);
    }
    if (!nextProfile.supports_reasoning_toggle) {
      setReasoningMode("default");
    }
    if (!nextProfile.supports_reasoning_budget) {
      setReasoningBudget("");
    }
    if (
      !nextProfile.supports_reasoning_effort ||
      (reasoningEffort !== "" &&
        !nextProfile.supported_reasoning_efforts.includes(reasoningEffort))
    ) {
      setReasoningEffort("");
    }
    if (nextProvider === "generic") {
      setMaxCompletionTokens("");
    }
  };

  const buildBackendPayload = (): BackendConfigPayload => ({
    backend_type: backendType,
    provider,
    base_url: baseUrl.trim(),
    model_id: modelId.trim(),
    api_key: apiKey.trim() || null,
    timeout_s: 60,
    scripted_experiment_id: scriptedId,
    scripted_chunk_delay_s: 0.01,
    native_structured_output: nativeStructuredOutput,
  });

  const parsedBudgetNum = reasoningBudget.trim() ? Number(reasoningBudget.trim()) : null;
  const effectiveCompletionNum = maxCompletionTokens.trim()
    ? Number(maxCompletionTokens.trim())
    : Number(maxTokens.trim()) || 1024;
  const computedHeadroom =
    supportsAnyReasoning &&
    activeProfile.reasoning_included_in_completion_limit &&
    parsedBudgetNum !== null &&
    Number.isFinite(parsedBudgetNum) &&
    Number.isFinite(effectiveCompletionNum)
      ? effectiveCompletionNum - parsedBudgetNum
      : null;

  const handleTest = async () => {
    setTesting(true);
    setLocalError(null);
    try {
      const res = await onTestBackend(buildBackendPayload());
      if (res.models.length > 0) {
        const chosenModel = !modelId.trim()
          ? res.models[0]!
          : res.models.find((m) => m.model_id === modelId.trim()) ?? res.models[0]!;
        if (!modelId.trim()) {
          setModelId(chosenModel.model_id);
        }
        if (
          !contextWindowTokens.trim() &&
          typeof chosenModel.context_length === "number" &&
          chosenModel.context_length > 0
        ) {
          setContextWindowTokens(String(chosenModel.context_length));
        }
      }
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setTesting(false);
    }
  };

  const handleSubmit = async () => {
    setLocalError(null);
    const samplingPayload: Record<string, unknown> = {
      temperature: Number(temperature) || 0.2,
      top_p: Number(topP) || 0.95,
      max_tokens: Number(maxTokens) || 1024,
      seed: inferenceSeed.trim() ? Number(inferenceSeed) : null,
    };

    if (supportsAnyReasoning) {
      if (maxCompletionTokens.trim()) {
        const parsedComp = Number(maxCompletionTokens.trim());
        if (!Number.isInteger(parsedComp) || parsedComp < 1) {
          setLocalError("Total completion limit must be a positive integer.");
          return;
        }
        samplingPayload.max_completion_tokens = parsedComp;
      }
      if (activeProfile.supports_reasoning_toggle && reasoningMode !== "default") {
        samplingPayload.reasoning_enabled = reasoningMode === "enabled";
      }
      if (reasoningMode !== "disabled") {
        if (activeProfile.supports_reasoning_budget && reasoningBudget.trim()) {
          const parsedBudget = Number(reasoningBudget.trim());
          if (!Number.isInteger(parsedBudget) || parsedBudget < 1) {
            setLocalError("Reasoning token budget must be a positive integer.");
            return;
          }
          samplingPayload.reasoning_budget_tokens = parsedBudget;
        }
        if (activeProfile.supports_reasoning_effort && reasoningEffort !== "") {
          samplingPayload.reasoning_effort = reasoningEffort;
        }
      }
    }

    const budgetPayload: Record<string, unknown> = {
      max_ticks: Math.max(1, Number(maxTicks) || 12),
      max_actions: predictionOnly ? 0 : Math.max(0, Number(maxActions) || 12),
      max_inference_requests: Math.max(1, Number(maxRequests) || 24),
    };
    if (maxOutputTokensBudget.trim()) {
      budgetPayload.max_output_tokens = Math.max(1, Number(maxOutputTokensBudget));
    }
    if (maxReasoningTokensBudget.trim()) {
      budgetPayload.max_reasoning_tokens = Math.max(1, Number(maxReasoningTokensBudget));
    }

    setCreating(true);
    try {
      const req: CreateExperimentRequest = {
        scenario_id: scenarioId,
        scenario_version: scenarioVersion,
        crew_configuration: scenarioVersion === "2.0.0" ? crewConfiguration : null,
        reference_experiment_id: referenceId === "custom" ? null : referenceId,
        seed: Number(seed) || 101,
        backend: buildBackendPayload(),
        sampling: samplingPayload,
        protocol: {
          prompt_id: promptId,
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
          budget: budgetPayload,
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
      description="Configure Odyssey simulation seed, inference provider, reasoning budgets, context policy, and resource limits."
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
          <Row justify="between">
            <Heading level={3}>1. Scenario, Reference Protocol & Prompt</Heading>
            <Button
              size="xs"
              variant="secondary"
              onClick={() => setShowPromptPreview((prev) => !prev)}
            >
              {showPromptPreview ? "Hide Prompt Preview" : "Inspect Prompt Templates"}
            </Button>
          </Row>
          <Grid cols={4} gap="2">
            <div>
              <Label htmlFor="new-scenario">Scenario Version</Label>
              <Select
                id="new-scenario"
                value={scenarioVersion}
                onChange={(e) => setScenarioVersion(e.target.value as "1.1.0" | "2.0.0")}
                options={[
                  { value: "1.1.0", label: "odyssey v1.1.0 (2 crew baseline)" },
                  { value: "2.0.0", label: "odyssey v2.0.0 (6 crew & cryopods)" },
                ]}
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
              <Label htmlFor="new-prompt-id">Prompt Version</Label>
              <Select
                id="new-prompt-id"
                value={promptId}
                onChange={(e) => {
                  const nextPrompt = e.target.value;
                  setPromptId(nextPrompt);
                  const expectedCrew = PROMPT_EXPECTED_CREW_CONFIG[nextPrompt];
                  if (expectedCrew) {
                    setCrewConfiguration(expectedCrew);
                  }
                }}
                options={availablePrompts.map((p) => ({
                  value: p.prompt_id,
                  label: `${p.prompt_id} (v${p.version})`,
                }))}
              />
            </div>
            <div>
              <Label htmlFor="new-seed">Simulation Seed</Label>
              <Input id="new-seed" mono value={seed} onChange={(e) => setSeed(e.target.value)} />
            </div>
          </Grid>

          {scenarioVersion === "2.0.0" && (
            <Grid cols={2} gap="2">
              <div>
                <Label htmlFor="new-crew-config">Initial Crew Configuration</Label>
                <Select
                  id="new-crew-config"
                  value={crewConfiguration}
                  onChange={(e) => setCrewConfiguration(e.target.value as CrewConfiguration)}
                  options={CREW_CONFIG_OPTIONS.map((opt) => ({
                    value: opt.value,
                    label: opt.label,
                  }))}
                />
              </div>
              <div className="flex items-end pb-1">
                {PROMPT_EXPECTED_CREW_CONFIG[promptId] &&
                PROMPT_EXPECTED_CREW_CONFIG[promptId] !== crewConfiguration ? (
                  <Caption className="text-fault">
                    Prompt {promptId} requires crew_configuration=
                    {PROMPT_EXPECTED_CREW_CONFIG[promptId]}.
                  </Caption>
                ) : (
                  <Caption mono>
                    v2.0.0 enables crew_mark..crew_effie, cryopod_1..cryopod_6, and medical_subsystem.
                  </Caption>
                )}
              </div>
            </Grid>
          )}

          {showPromptPreview &&
            (() => {
              const selectedPrompt =
                availablePrompts.find((p) => p.prompt_id === promptId) ??
                availablePrompts[0];
              if (!selectedPrompt) return null;
              return (
                <Stack
                  gap="2"
                  className="border border-sep-subtle bg-surface-2/40 rounded-xs p-2.5"
                >
                  <Row justify="between" wrap>
                    <Caption mono>
                      {selectedPrompt.prompt_id} v{selectedPrompt.version} · schema v
                      {selectedPrompt.supported_response_schema_version} · journal=
                      {selectedPrompt.journal_enabled ||
                      selectedPrompt.supported_response_schema_version === "2.0.0"
                        ? "enabled"
                        : "disabled"}{" "}
                      · required: {selectedPrompt.required_variables.join(", ")}
                    </Caption>
                    <Row gap="1">
                      <Button
                        size="xs"
                        variant={previewTab === "system" ? "primary" : "secondary"}
                        onClick={() => setPreviewTab("system")}
                      >
                        system.md
                      </Button>
                      <Button
                        size="xs"
                        variant={previewTab === "tick" ? "primary" : "secondary"}
                        onClick={() => setPreviewTab("tick")}
                      >
                        tick.md
                      </Button>
                    </Row>
                  </Row>
                  <Caption>{selectedPrompt.description}</Caption>
                  {selectedPrompt.hashes.bundle && (
                    <Caption mono>bundle_hash: {selectedPrompt.hashes.bundle}</Caption>
                  )}
                  <Code block className="max-h-44 overflow-auto">
                    {previewTab === "system"
                      ? selectedPrompt.system_template
                      : selectedPrompt.tick_template}
                  </Code>
                </Stack>
              );
            })()}
        </Stack>

        <Stack gap="2">
          <Row justify="between">
            <Heading level={3}>2. Inference Backend & Provider</Heading>
            <Button size="xs" variant="secondary" loading={testing} onClick={() => void handleTest()}>
              Test Connection
            </Button>
          </Row>

          <Grid cols={backendType === "openai_compatible" ? 3 : 2} gap="2">
            <div>
              <Label htmlFor="new-backend-type">Backend Mode</Label>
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
                  { value: "openai_compatible", label: "OpenAI-Compatible HTTP" },
                ]}
              />
            </div>
            {backendType === "openai_compatible" && (
              <div>
                <Label htmlFor="new-provider">Provider</Label>
                <Select
                  id="new-provider"
                  value={provider}
                  onChange={(e) => handleProviderChange(e.target.value as OpenAIProvider)}
                  options={Object.values(PROVIDER_PROFILES).map((p) => ({
                    value: p.provider_id,
                    label: p.display_name,
                  }))}
                />
              </div>
            )}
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
                    placeholder={
                      provider === "dashscope"
                        ? "e.g. qwen3.8-flash"
                        : provider === "openrouter"
                          ? "e.g. qwen/qwen3-next-80b-a3b-thinking"
                          : "e.g. google/gemma-4-e2b"
                    }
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

          {backendType === "openai_compatible" && !supportsAnyReasoning && (
            <Caption mono>
              Provider-specific reasoning controls are unavailable for Generic OpenAI-Compatible servers.
            </Caption>
          )}

          {supportsAnyReasoning && (
            <Stack gap="2">
              <Grid cols={4} gap="2">
                {activeProfile.supports_reasoning_toggle && (
                  <div>
                    <Label htmlFor="new-reasoning-mode">Reasoning Mode</Label>
                    <Select
                      id="new-reasoning-mode"
                      value={reasoningMode}
                      onChange={(e) => {
                        const nextMode = e.target.value as "default" | "enabled" | "disabled";
                        setReasoningMode(nextMode);
                        if (nextMode === "disabled") {
                          setReasoningBudget("");
                          setReasoningEffort("");
                        }
                      }}
                      options={[
                        { value: "default", label: "Provider Default" },
                        { value: "enabled", label: "Enabled" },
                        { value: "disabled", label: "Disabled" },
                      ]}
                    />
                  </div>
                )}
                {activeProfile.supports_reasoning_budget && reasoningMode !== "disabled" && (
                  <div>
                    <Label htmlFor="new-reasoning-budget">Reasoning Budget (tokens)</Label>
                    <Input
                      id="new-reasoning-budget"
                      mono
                      placeholder="e.g. 2048"
                      value={reasoningBudget}
                      onChange={(e) => {
                        setReasoningBudget(e.target.value);
                        if (e.target.value.trim()) {
                          setReasoningEffort("");
                        }
                      }}
                    />
                  </div>
                )}
                {activeProfile.supports_reasoning_effort && reasoningMode !== "disabled" && (
                  <div>
                    <Label htmlFor="new-reasoning-effort">Reasoning Effort</Label>
                    <Select
                      id="new-reasoning-effort"
                      value={reasoningEffort}
                      onChange={(e) => {
                        const nextEffort = e.target.value as "" | ReasoningEffort;
                        setReasoningEffort(nextEffort);
                        if (nextEffort !== "") {
                          setReasoningBudget("");
                        }
                      }}
                      options={[
                        { value: "", label: "Unset (use budget or default)" },
                        ...activeProfile.supported_reasoning_efforts.map((eff) => ({
                          value: eff,
                          label: eff,
                        })),
                      ]}
                    />
                  </div>
                )}
                <div>
                  <Label htmlFor="new-max-completion">Total Completion Limit</Label>
                  <Input
                    id="new-max-completion"
                    mono
                    placeholder="e.g. 4096"
                    value={maxCompletionTokens}
                    onChange={(e) => setMaxCompletionTokens(e.target.value)}
                  />
                </div>
              </Grid>
              {computedHeadroom !== null && (
                <Caption mono>
                  Completion headroom for structured answer:{" "}
                  <span
                    className={
                      computedHeadroom < MIN_ANSWER_HEADROOM_TOKENS
                        ? "text-status-fault"
                        : "text-status-nominal"
                    }
                  >
                    {computedHeadroom} tokens
                  </span>{" "}
                  ({activeProfile.completion_limit_param}={effectiveCompletionNum}, budget=
                  {parsedBudgetNum})
                </Caption>
              )}
            </Stack>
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
                provider={String(backendTestResult.capabilities?.provider_name ?? "generic")} ·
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
              <Label htmlFor="new-budget-out">Max Run Output Tokens</Label>
              <Input
                id="new-budget-out"
                mono
                placeholder="Unbounded"
                value={maxOutputTokensBudget}
                onChange={(e) => setMaxOutputTokensBudget(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor="new-budget-reason">Max Run Reasoning Tokens</Label>
              <Input
                id="new-budget-reason"
                mono
                placeholder="Unbounded"
                value={maxReasoningTokensBudget}
                onChange={(e) => setMaxReasoningTokensBudget(e.target.value)}
              />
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
