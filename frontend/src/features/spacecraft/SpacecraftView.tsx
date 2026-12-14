import { TimeSeriesChart } from "@/components/data/TimeSeriesChart";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import type { TelemetryHistoryPoint } from "@/stores/experimentStore";
import type { SpacecraftStateSnapshot } from "@/types/api";
import { EquipmentNode } from "./EquipmentNode";
import { SpacecraftTopology } from "./SpacecraftTopology";
import { TelemetryDisplay } from "./TelemetryDisplay";

export interface SpacecraftViewProps {
  snapshot: SpacecraftStateSnapshot | null;
  history: readonly TelemetryHistoryPoint[];
  selectedComponentId: string | null;
  onSelectComponent: (id: string) => void;
  interventionTicks?: readonly number[];
}

/** Primary Odyssey engineering telemetry, interactive topology, and historical trend charts. */
export function SpacecraftView({
  snapshot,
  history,
  selectedComponentId,
  onSelectComponent,
  interventionTicks = [],
}: SpacecraftViewProps) {
  if (!snapshot) {
    return (
      <EmptyState
        title="No Active Experiment"
        description="Create or select an experiment run to observe Odyssey spacecraft telemetry and component dependencies."
      />
    );
  }

  const markers = interventionTicks.map((x) => ({ x, label: `Int@${x}` }));
  const components = Object.values(snapshot.components);

  return (
    <Stack gap="3">
      <TelemetryDisplay snapshot={snapshot} />

      <SpacecraftTopology
        snapshot={snapshot}
        selectedId={selectedComponentId}
        onSelectComponent={onSelectComponent}
      />

      <Grid cols={2} gap="2">
        <TimeSeriesChart
          title="Electrical Balance"
          unit="W"
          markers={markers}
          series={[
            {
              id: "solar",
              label: "Solar Output",
              tone: "nominal",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.solar_array?.properties.output_w ?? 0),
              })),
            },
            {
              id: "delivered",
              label: "Delivered",
              tone: "primary",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.power_bus?.properties.delivered_power_w ?? 0),
              })),
            },
            {
              id: "demand",
              label: "Requested",
              tone: "warning",
              dashed: true,
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.power_bus?.properties.total_demand_w ?? 0),
              })),
            },
          ]}
        />

        <TimeSeriesChart
          title="Thermal & Radiator"
          unit="C / kW"
          markers={markers}
          series={[
            {
              id: "temp_c",
              label: "Habitat Temp (C)",
              tone: "fault",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.habitat?.properties.temperature_k ?? 273.15) - 273.15,
              })),
            },
            {
              id: "flow",
              label: "Pump Flow x10",
              tone: "secondary",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.coolant_pump?.properties.flow_rate ?? 0) * 10,
              })),
            },
          ]}
        />

        <TimeSeriesChart
          title="Habitat Pressure & Battery"
          unit="kPa / %"
          markers={markers}
          series={[
            {
              id: "pressure_kpa",
              label: "Pressure (kPa)",
              tone: "primary",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.habitat?.properties.pressure_pa ?? 0) / 1000,
              })),
            },
            {
              id: "soc",
              label: "Battery SOC (%)",
              tone: "nominal",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.components.battery_bank?.properties.soc ?? 0) * 100,
              })),
            },
          ]}
        />

        <TimeSeriesChart
          title="Atmospheric Gas Composition"
          unit="mol"
          markers={markers}
          series={[
            {
              id: "o2",
              label: "O2 (x0.01 mol)",
              tone: "nominal",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.resources.o2_mol ?? 0) / 100,
              })),
            },
            {
              id: "co2",
              label: "CO2 (mol)",
              tone: "warning",
              points: history.map((h) => ({
                x: h.tick,
                y: Number(h.state.resources.co2_mol ?? 0),
              })),
            },
          ]}
        />
      </Grid>

      <Panel title={`Equipment Roster (${components.length})`}>
        <Grid cols={3} gap="2">
          {components.map((comp) => (
            <EquipmentNode
              key={comp.component_id}
              component={comp}
              selected={selectedComponentId === comp.component_id}
              onSelect={onSelectComponent}
            />
          ))}
        </Grid>
      </Panel>
    </Stack>
  );
}
