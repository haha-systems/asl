import { KeyValueList } from "@/components/data/KeyValueList";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";

/** Reserved Phase-2+ view for Arachne graph memory; explicitly unavailable during baseline phase. */
export function GraphMemoryView() {
  return (
    <Stack gap="3">
      <Panel
        title="External Graph Memory"
        subtitle="Reserved Extension Point"
        actions={<StatusIndicator compact tone="offline" label="UNAVAILABLE" />}
      >
        <Stack gap="3">
          <EmptyState
            title="Graph Memory Unavailable in Baseline Phase"
            description="External graph memory and structural plasticity are reserved for the next Arachne research phase. Baseline experiments generate zero artificial graph or memory events."
          />
          <KeyValueList
            items={[
              { key: "nodes", label: "Graph Nodes & Relationships", value: "Unavailable (Baseline Phase)", mono: true },
              { key: "confidence", label: "Edge Strength & Confidence", value: "Unavailable (Baseline Phase)", mono: true },
              { key: "provenance", label: "Evidence Provenance", value: "Unavailable (Baseline Phase)", mono: true },
              { key: "retrieval", label: "Retrieval Activity", value: "Unavailable (Baseline Phase)", mono: true },
              { key: "contradictions", label: "Contradictions & Revisions", value: "Unavailable (Baseline Phase)", mono: true },
              { key: "plasticity", label: "Structural Plasticity", value: "Unavailable (Baseline Phase)", mono: true },
            ]}
          />
        </Stack>
      </Panel>
    </Stack>
  );
}
