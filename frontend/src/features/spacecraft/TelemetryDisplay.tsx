import { Metric } from "@/components/data/Metric";
import { Grid } from "@/components/layout/Grid";
import type { SpacecraftStateSnapshot } from "@/types/api";

export interface TelemetryDisplayProps {
  snapshot: SpacecraftStateSnapshot;
}

/** Core Odyssey telemetry strip derived strictly from the simulation state snapshot. */
export function TelemetryDisplay({ snapshot }: TelemetryDisplayProps) {
  const c = snapshot.components;
  const r = snapshot.resources;

  const solarOut = Number(c.solar_array?.properties.output_w ?? NaN);
  const demandW = Number(c.power_bus?.properties.total_demand_w ?? NaN);
  const deliveredW = Number(c.power_bus?.properties.delivered_power_w ?? NaN);
  const socPct = Number(c.battery_bank?.properties.soc ?? NaN) * 100;
  const habTempC = Number(c.habitat?.properties.temperature_k ?? NaN) - 273.15;
  const pressureKpa = Number(c.habitat?.properties.pressure_pa ?? NaN) / 1000;
  const o2Pct = Number(c.habitat?.properties.o2_fraction ?? NaN) * 100;
  const co2Pct = Number(c.habitat?.properties.co2_fraction ?? NaN) * 100;
  const flowRate = Number(c.coolant_pump?.properties.flow_rate ?? NaN);
  const radiatorW = Number(c.radiator?.properties.rejection_w ?? NaN);
  const propellantKg = Number(r.propellant_kg ?? NaN);

  return (
    <Grid cols={6} gap="2">
      <Metric
        label="Solar Generation"
        value={solarOut}
        precision={0}
        unit="W"
        tone={solarOut < 1500 ? "warning" : "nominal"}
      />
      <Metric
        label="Bus Delivered / Req"
        value={Number.isFinite(deliveredW) ? `${deliveredW.toFixed(0)}/${demandW.toFixed(0)}` : null}
        unit="W"
        tone={deliveredW < demandW - 1 ? "fault" : "primary"}
      />
      <Metric
        label="Battery SOC"
        value={socPct}
        precision={1}
        unit="%"
        tone={socPct < 20 ? "fault" : socPct < 45 ? "warning" : "nominal"}
      />
      <Metric
        label="Habitat Temp / Press"
        value={Number.isFinite(habTempC) ? `${habTempC.toFixed(1)} C` : null}
        subtext={Number.isFinite(pressureKpa) ? `${pressureKpa.toFixed(2)} kPa` : undefined}
        tone={habTempC > 30 || habTempC < 15 ? "warning" : "primary"}
      />
      <Metric
        label="Atmosphere O2 / CO2"
        value={Number.isFinite(o2Pct) ? `${o2Pct.toFixed(2)}%` : null}
        subtext={Number.isFinite(co2Pct) ? `CO2 ${co2Pct.toFixed(3)}%` : undefined}
        tone={co2Pct > 1.0 || o2Pct < 18.0 ? "fault" : "primary"}
      />
      <Metric
        label="Coolant / Propellant"
        value={flowRate}
        precision={2}
        unit="flow"
        subtext={`Rad ${Number.isFinite(radiatorW) ? radiatorW.toFixed(0) : "—"} W · Fuel ${Number.isFinite(propellantKg) ? propellantKg.toFixed(1) : "—"} kg`}
        tone={flowRate < 0.5 ? "fault" : "primary"}
      />
    </Grid>
  );
}
