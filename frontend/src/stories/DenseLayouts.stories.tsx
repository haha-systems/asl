import type { Meta, StoryObj } from "@storybook/react";
import { KeyValueList, Metric, StatusIndicator } from "@/components/data";
import { Button } from "@/components/inputs";
import { Panel, Row, SplitPane, Stack } from "@/components/layout";
import { Text } from "@/components/typography";

function DenseConsoleMock() {
  return (
    <div className="h-[460px] border border-sep-subtle flex flex-col bg-app">
      <div className="h-9 px-3 border-b border-sep-subtle bg-surface flex items-center justify-between">
        <Row gap="2">
          <Text weight="medium">ASL Research Console</Text>
          <StatusIndicator tone="active" label="RUNNING" compact />
        </Row>
        <Row gap="2">
          <Button size="xs">Pause</Button>
          <Button size="xs" variant="primary">Step</Button>
        </Row>
      </div>
      <SplitPane
        defaultRatio={0.62}
        primary={
          <Panel title="Primary Telemetry Surface" className="h-full border-0">
            <Stack gap="2">
              <Row gap="2">
                <Metric label="Solar Output" value={1420} unit="W" />
                <Metric label="Load" value={880} unit="W" />
                <Metric label="Pressure" value={101.2} unit="kPa" />
              </Row>
              <Text size="sm" tone="secondary">
                Dense split layout verifying compact spacing and low visual noise.
              </Text>
            </Stack>
          </Panel>
        }
        secondary={
          <Panel title="Inspector" className="h-full border-0">
            <KeyValueList
              items={[
                { key: "comp", label: "Component", value: "coolant_pump", mono: true },
                { key: "flow", label: "Flow Rate", value: "0.00 kg/s", mono: true },
                { key: "health", label: "Health", value: "FAULT", mono: true },
              ]}
            />
          </Panel>
        }
      />
    </div>
  );
}

const meta: Meta<typeof DenseConsoleMock> = {
  title: "Design System/Dense Layouts",
  component: DenseConsoleMock,
};

export default meta;
type Story = StoryObj<typeof DenseConsoleMock>;

export const SplitWorkspace: Story = {};
