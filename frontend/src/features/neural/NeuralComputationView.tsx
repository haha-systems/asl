import { KeyValueList } from "@/components/data/KeyValueList";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";

/** Reserved Phase-2+ view for native MLX/PyTorch neural hooks; explicitly unavailable in HTTP OpenAI mode. */
export function NeuralComputationView() {
  return (
    <Stack gap="3">
      <Panel
        title="Neural Computation & Interventions"
        subtitle="Reserved Extension Point"
        actions={<StatusIndicator compact tone="offline" label="UNAVAILABLE" />}
      >
        <Stack gap="3">
          <EmptyState
            title="Neural Hooks Unavailable in Baseline Phase"
            description="Hidden-state measurement, attention inspection, and residual stream interventions require native MLX or PyTorch backends (not implemented in this baseline phase)."
          />
          <KeyValueList
            items={[
              { key: "layers", label: "Intervention Layers", value: "Unavailable (HTTP Backend)", mono: true },
              { key: "activations", label: "Activation Measurements", value: "Unavailable (HTTP Backend)", mono: true },
              { key: "residual", label: "Residual Modifications", value: "Unavailable (HTTP Backend)", mono: true },
              { key: "attention", label: "Attention Measurements", value: "Unavailable (HTTP Backend)", mono: true },
              { key: "kv", label: "Key/Value Cache State", value: "Unavailable (HTTP Backend)", mono: true },
              { key: "transfer", label: "Graph-to-Model Information Transfer", value: "Unavailable (HTTP Backend)", mono: true },
            ]}
          />
        </Stack>
      </Panel>
    </Stack>
  );
}
