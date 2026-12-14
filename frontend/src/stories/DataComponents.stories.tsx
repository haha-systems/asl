import type { Meta, StoryObj } from "@storybook/react";
import {
  DataTable,
  JSONViewer,
  KeyValueList,
  Metric,
  ProgressBar,
  StatusIndicator,
  TimeSeriesChart,
  Timeline,
} from "@/components/data";
import { EmptyState, ErrorState, LoadingState } from "@/components/feedback";
import { Grid, Panel, Row, Stack } from "@/components/layout";

const SAMPLE_ROWS = Array.from({ length: 24 }, (_, idx) => ({
  id: `row-${idx}`,
  tick: idx,
  tempC: 21.4 + Math.sin(idx / 3) * 1.8,
  powerW: 540 - idx * 4,
  state: idx === 12 ? "FAULT" : idx > 15 ? "DEGRADED" : "NOMINAL",
}));

function DataCatalogue() {
  return (
    <Stack gap="4">
      <Grid cols={4} gap="2">
        <Metric label="Bus Voltage" value={28.14} unit="V" tone="nominal" size="xl" />
        <Metric label="Battery SOC" value={74.2} unit="%" subtext="Discharge 120 W" />
        <Metric label="Coolant Temp" value={48.9} unit="C" tone="warning" />
        <Metric label="Missing Metric" value={null} unit="kPa" />
      </Grid>

      <Row gap="2" wrap>
        <StatusIndicator tone="nominal" label="NOMINAL" />
        <StatusIndicator tone="warning" label="DEGRADED" />
        <StatusIndicator tone="fault" label="FAULT" />
        <StatusIndicator tone="offline" label="OFFLINE" />
        <StatusIndicator tone="active" label="RUNNING" />
      </Row>

      <Grid cols={2} gap="3">
        <Panel title="Time-Series Chart">
          <TimeSeriesChart
            title="Habitat Temperature & Coolant Loop"
            unit="C"
            markers={[{ x: 10, label: "Fault" }]}
            series={[
              {
                id: "hab",
                label: "Habitat",
                tone: "primary",
                points: SAMPLE_ROWS.map((r) => ({ x: r.tick, y: r.tempC })),
              },
              {
                id: "cool",
                label: "Coolant",
                tone: "fault",
                points: SAMPLE_ROWS.map((r) => ({ x: r.tick, y: r.tempC + 6.5 })),
              },
            ]}
          />
        </Panel>

        <Panel title="Key/Value & Progress">
          <Stack gap="3">
            <ProgressBar label="Tick Budget" value={24} max={40} tone="nominal" />
            <ProgressBar label="Token Budget" value={7800} max={8000} tone="warning" />
            <KeyValueList
              items={[
                { key: "run", label: "Run ID", value: "run-94f2a1", mono: true },
                { key: "seed", label: "Seed", value: 101, mono: true },
                { key: "policy", label: "Context", value: "bounded (8)" },
              ]}
            />
          </Stack>
        </Panel>
      </Grid>

      <Grid cols={2} gap="3">
        <Panel title="Virtualized DataTable" padding="none">
          <DataTable
            rows={SAMPLE_ROWS}
            getRowKey={(r) => r.id}
            maxHeightClass="h-44"
            columns={[
              { key: "tick", header: "Tick", width: "w-14", render: (r) => r.tick },
              {
                key: "temp",
                header: "Temp (C)",
                align: "right",
                render: (r) => r.tempC.toFixed(2),
              },
              { key: "state", header: "State", render: (r) => r.state },
            ]}
          />
        </Panel>

        <Panel title="Virtualized Timeline" padding="none">
          <div className="h-44 flex flex-col">
            <Timeline
              entries={SAMPLE_ROWS.map((r) => ({
                id: r.id,
                meta: <span className="font-mono text-xs text-ink-muted">T{r.tick}</span>,
                primary: `Telemetry snapshot (${r.state})`,
                secondary: `${r.powerW} W`,
              }))}
            />
          </div>
        </Panel>
      </Grid>

      <Grid cols={3} gap="2">
        <EmptyState title="No Predictions" description="Waiting for cycle output." />
        <LoadingState label="Streaming inference chunk..." />
        <ErrorState title="Connection Lost" message="Endpoint returned HTTP 503." />
      </Grid>

      <JSONViewer data={{ tick: 12, target: "coolant_pump", action: "restart" }} />
    </Stack>
  );
}

const meta: Meta<typeof DataCatalogue> = {
  title: "Design System/Data & Feedback",
  component: DataCatalogue,
};

export default meta;
type Story = StoryObj<typeof DataCatalogue>;

export const AllDataComponents: Story = {};
