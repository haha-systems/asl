import { DataTable } from "@/components/data/DataTable";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { Panel } from "@/components/layout/Panel";

export interface ActionRecordItem {
  id: string;
  tick: number | null;
  observationId: string;
  componentId: string;
  actionName: string;
  status: "executed" | "rejected" | "abstained";
  detail: string;
}

export interface ActionViewerProps {
  actions: readonly ActionRecordItem[];
}

/** Displays selected, executed, rejected, and abstained participant actions. */
export function ActionViewer({ actions }: ActionViewerProps) {
  return (
    <Panel title={`Actions & Rejections (${actions.length})`} padding="none">
      <DataTable
        rows={actions.slice().reverse()}
        getRowKey={(r) => r.id}
        maxHeightClass="h-52"
        emptyMessage="No participant actions recorded"
        columns={[
          {
            key: "tick",
            header: "Tick",
            width: "w-14",
            render: (r) => <span className="font-mono">{r.tick ?? "—"}</span>,
          },
          {
            key: "status",
            header: "Status",
            width: "w-28",
            render: (r) => (
              <StatusIndicator
                compact
                tone={
                  r.status === "executed"
                    ? "nominal"
                    : r.status === "rejected"
                      ? "fault"
                      : "neutral"
                }
                label={r.status}
              />
            ),
          },
          {
            key: "cmd",
            header: "Command",
            width: "w-44",
            render: (r) => (
              <span className="font-mono text-ink">
                {r.componentId}.{r.actionName}
              </span>
            ),
          },
          {
            key: "detail",
            header: "Parameters / Reason",
            render: (r) => <span className="text-ink-secondary">{r.detail}</span>,
          },
        ]}
      />
    </Panel>
  );
}
