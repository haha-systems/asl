import type { Meta, StoryObj } from "@storybook/react";
import { Terminal } from "lucide-react";
import { useState } from "react";
import {
  Button,
  Checkbox,
  IconButton,
  Input,
  RadioGroup,
  Select,
  Slider,
  Textarea,
  Toggle,
} from "@/components/inputs";
import { Dialog, DropdownMenu, Popover, Tabs, Tooltip } from "@/components/primitives";
import { Panel, Row, Stack } from "@/components/layout";
import { Caption, Code, Heading, Label, NumericValue, Text } from "@/components/typography";
import { ThemeProvider } from "@/theme/ThemeProvider";

function PrimitivesCatalogue() {
  const [checked, setChecked] = useState(true);
  const [toggle, setToggle] = useState(false);
  const [radio, setRadio] = useState("bounded");
  const [slider, setSlider] = useState(0.2);
  const [tab, setTab] = useState("controls");
  const [dialogOpen, setDialogOpen] = useState(false);

  return (
    <Stack gap="4">
      <Panel title="Typography Scale & Numeric Formatting">
        <Stack gap="2">
          <Heading level={1}>View Heading (16px)</Heading>
          <Heading level={2}>Section Heading (14px)</Heading>
          <Row gap="4" wrap>
            <Text size="base">Base interface text (12px)</Text>
            <Text size="sm" tone="secondary">Secondary label (11px)</Text>
            <Caption mono>Metadata XS (10px)</Caption>
            <NumericValue value={101325.4} unit="Pa" size="xl" />
            <NumericValue value={null} unit="W" />
            <Code>GET /api/experiments</Code>
          </Row>
        </Stack>
      </Panel>

      <Panel title="Buttons, Inputs & Overlays">
        <Stack gap="3">
          <Row gap="2" wrap>
            <Button variant="primary">Primary Action</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger">Stop Run</Button>
            <Button loading>Running</Button>
            <Button disabled>Disabled</Button>
            <IconButton label="Inspect terminal">
              <Terminal className="h-3.5 w-3.5" />
            </IconButton>
            <Tooltip content="Keyboard shortcut: Space">
              <Button size="xs">Hover Tooltip</Button>
            </Tooltip>
            <Popover trigger={<Button size="xs">Popover</Button>}>
              <Text size="sm">Monochrome overlay container.</Text>
            </Popover>
            <DropdownMenu
              trigger={<Button size="xs">Menu</Button>}
              items={[
                { id: "a", label: "Checkpoint", onSelect: () => {} },
                { id: "b", label: "Branch", onSelect: () => {} },
                { id: "c", label: "Stop", onSelect: () => {}, danger: true },
              ]}
            />
            <Button size="xs" onClick={() => setDialogOpen(true)}>
              Open Dialog
            </Button>
          </Row>

          <Row gap="4" wrap>
            <div className="w-52">
              <Label htmlFor="story-input" required>Endpoint URL</Label>
              <Input id="story-input" mono defaultValue="http://127.0.0.1:11434/v1" />
            </div>
            <div className="w-44">
              <Label htmlFor="story-select">Protocol</Label>
              <Select
                id="story-select"
                options={[
                  { value: "full", label: "Full cycle" },
                  { value: "observe", label: "Observe only" },
                ]}
              />
            </div>
            <div className="w-44">
              <Slider label="Temp" min={0} max={1} step={0.1} value={slider} onChange={setSlider} />
            </div>
          </Row>

          <Textarea mono rows={2} defaultValue='{"observation": "nominal"}' />

          <Row gap="4" wrap>
            <Checkbox checked={checked} onChange={setChecked} label="Evaluate predictions" />
            <Toggle checked={toggle} onChange={setToggle} label="Auto-scroll" />
          </Row>

          <RadioGroup
            name="context-mode"
            value={radio}
            onChange={setRadio}
            orientation="horizontal"
            options={[
              { value: "full", label: "Full history" },
              { value: "bounded", label: "Bounded (8 ticks)" },
              { value: "stateless", label: "Stateless" },
            ]}
          />

          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              { id: "controls", label: "Controls", count: 4 },
              { id: "history", label: "History", count: 128 },
              { id: "disabled", label: "Locked", disabled: true },
            ]}
          />
        </Stack>
      </Panel>

      <Dialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        title="Dialog Primitive"
        description="Flat modal dialog for structured researcher workflows."
        footer={<Button onClick={() => setDialogOpen(false)}>Close</Button>}
      >
        <Text>Dialog body content.</Text>
      </Dialog>
    </Stack>
  );
}

const meta: Meta<typeof PrimitivesCatalogue> = {
  title: "Design System/Primitives",
  component: PrimitivesCatalogue,
};

export default meta;
type Story = StoryObj<typeof PrimitivesCatalogue>;

export const DarkTheme: Story = {};

export const LightTheme: Story = {
  render: () => (
    <ThemeProvider defaultPreference="light">
      <div className="bg-app text-ink p-4">
        <PrimitivesCatalogue />
      </div>
    </ThemeProvider>
  ),
};
