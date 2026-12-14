import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  DataTable,
  Metric,
  StatusIndicator,
  TimeSeriesChart,
  Timeline,
} from "@/components/data";
import { Button, Input, Select, Toggle } from "@/components/inputs";
import { Panel, SplitPane } from "@/components/layout";
import { NumericValue } from "@/components/typography";
import { ThemeProvider, useTheme } from "@/theme/ThemeProvider";

function ThemeHarness() {
  const { resolved, setPreference } = useTheme();
  return (
    <div>
      <span data-testid="theme-value">{resolved}</span>
      <Button onClick={() => setPreference(resolved === "dark" ? "light" : "dark")}>
        Switch theme
      </Button>
    </div>
  );
}

describe("ASL Design System", () => {
  it("switches dark and light theme on document root", () => {
    render(
      <ThemeProvider defaultPreference="dark">
        <ThemeHarness />
      </ThemeProvider>,
    );
    expect(screen.getByTestId("theme-value")).toHaveTextContent("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");

    fireEvent.click(screen.getByRole("button", { name: "Switch theme" }));
    expect(screen.getByTestId("theme-value")).toHaveTextContent("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
  });

  it("renders typography, status indicators, and missing numeric placeholders", () => {
    render(
      <div>
        <NumericValue value={42.125} precision={1} unit="kPa" />
        <Metric label="Missing Power" value={null} unit="W" />
        <StatusIndicator tone="fault" label="FAULT" />
      </div>,
    );
    expect(screen.getByText("42.1")).toBeInTheDocument();
    expect(screen.getByText("kPa")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("FAULT")).toBeInTheDocument();
  });

  it("handles interactive input primitives", () => {
    const onToggle = vi.fn();
    const onSelect = vi.fn();
    render(
      <div>
        <Toggle checked={false} onChange={onToggle} label="Auto step" />
        <Input aria-label="Seed" defaultValue="101" />
        <Select
          aria-label="Context Policy"
          onChange={(e) => onSelect(e.target.value)}
          options={[
            { value: "full", label: "Full" },
            { value: "stateless", label: "Stateless" },
          ]}
        />
      </div>,
    );
    fireEvent.click(screen.getByRole("switch"));
    expect(onToggle).toHaveBeenCalledWith(true);
    fireEvent.change(screen.getByLabelText("Context Policy"), {
      target: { value: "stateless" },
    });
    expect(onSelect).toHaveBeenCalledWith("stateless");
  });

  it("renders DataTable, Timeline, SplitPane, and TimeSeriesChart", () => {
    const onSelect = vi.fn();
    render(
      <SplitPane
        primary={
          <Panel title="Data">
            <DataTable
              rows={[{ id: "r1", tick: 3, value: "nominal" }]}
              getRowKey={(r) => r.id}
              columns={[
                { key: "tick", header: "Tick", render: (r) => r.tick },
                { key: "value", header: "State", render: (r) => r.value },
              ]}
            />
          </Panel>
        }
        secondary={
          <Panel title="Log">
            <Timeline
              entries={[{ id: "e1", primary: "Step completed", secondary: "T3" }]}
              onSelect={onSelect}
            />
            <TimeSeriesChart
              title="Pressure"
              series={[
                {
                  id: "p",
                  label: "Habitat",
                  points: [
                    { x: 0, y: 101.3 },
                    { x: 1, y: 101.2 },
                  ],
                },
              ]}
            />
          </Panel>
        }
      />,
    );
    expect(screen.getByText("nominal")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Step completed"));
    expect(onSelect).toHaveBeenCalledWith("e1");
    expect(screen.getByRole("img", { name: "Pressure" })).toBeInTheDocument();
  });
});
