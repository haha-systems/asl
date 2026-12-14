import { useState } from "react";
import { ErrorState } from "@/components/feedback/ErrorState";
import { Button } from "@/components/inputs/Button";
import { Input } from "@/components/inputs/Input";
import { RadioGroup } from "@/components/inputs/RadioGroup";
import { Select } from "@/components/inputs/Select";
import { Grid } from "@/components/layout/Grid";
import { Stack } from "@/components/layout/Stack";
import { Dialog } from "@/components/primitives/Dialog";
import { Label } from "@/components/typography/Label";
import type { InterventionRequest } from "@/types/api";

export interface InterventionDialogProps {
  open: boolean;
  currentTick: number;
  onClose: () => void;
  onSubmit: (req: InterventionRequest) => Promise<void>;
}

const PRESET_OPTIONS = [
  { value: "reduced_solar_generation", label: "Reduced Solar Generation" },
  { value: "battery_failure", label: "Battery Bank Failure" },
  { value: "coolant_pump_failure", label: "Coolant Pump Failure" },
  { value: "oxygen_generator_failure", label: "Oxygen Generator Failure" },
  { value: "atmospheric_leakage", label: "Atmospheric Leakage" },
  { value: "increased_electrical_demand", label: "Increased Electrical Demand" },
  { value: "equipment_replacement", label: "Equipment Replacement (Solar Efficiency)" },
];

/** Dialog to inject an immediate researcher fault or schedule one at a future tick. */
export function InterventionDialog({
  open,
  currentTick,
  onClose,
  onSubmit,
}: InterventionDialogProps) {
  const [mode, setMode] = useState<"manual" | "scheduled">("manual");
  const [preset, setPreset] = useState("coolant_pump_failure");
  const [tick, setTick] = useState(String(currentTick + 2));
  const [label, setLabel] = useState("researcher_fault");
  const [paramValue, setParamValue] = useState("0.25");
  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleSubmit = async () => {
    setSubmitting(true);
    setErr(null);
    const numVal = Number(paramValue);
    const params: Record<string, unknown> = {};
    if (preset === "reduced_solar_generation" && Number.isFinite(numVal)) {
      params.illumination = numVal;
    } else if (preset === "atmospheric_leakage" && Number.isFinite(numVal)) {
      params.leak_rate_mol_s = numVal;
    } else if (preset === "increased_electrical_demand" && Number.isFinite(numVal)) {
      params.base_load_w = numVal;
    } else if (preset === "equipment_replacement" && Number.isFinite(numVal)) {
      params.efficiency = numVal;
    }

    try {
      await onSubmit({
        mode,
        preset,
        tick: mode === "scheduled" ? Math.max(1, Number(tick) || currentTick + 1) : undefined,
        label: label.trim() || preset,
        params,
      });
      onClose();
    } catch (error) {
      setErr(error instanceof Error ? error.message : String(error));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Inject Researcher Intervention"
      description="Interventions modify authoritative simulation state without exposing hidden definitions to the participant."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" loading={submitting} onClick={() => void handleSubmit()}>
            Apply Intervention
          </Button>
        </>
      }
    >
      <Stack gap="3">
        {err && <ErrorState message={err} />}
        <RadioGroup
          name="int-mode"
          value={mode}
          onChange={setMode}
          orientation="horizontal"
          options={[
            {
              value: "manual",
              label: "Immediate (Manual)",
              description: `Executes now at tick ${currentTick + 1}`,
            },
            {
              value: "scheduled",
              label: "Scheduled Tick",
              description: "Queued for target simulation tick",
            },
          ]}
        />

        <Grid cols={2} gap="2">
          <div>
            <Label htmlFor="int-preset">Fault / Condition Preset</Label>
            <Select
              id="int-preset"
              value={preset}
              onChange={(e) => {
                const next = e.target.value;
                setPreset(next);
                if (next === "reduced_solar_generation") setParamValue("0.25");
                else if (next === "atmospheric_leakage") setParamValue("0.02");
                else if (next === "increased_electrical_demand") setParamValue("2600");
                else if (next === "equipment_replacement") setParamValue("0.85");
              }}
              options={PRESET_OPTIONS}
            />
          </div>
          <div>
            <Label htmlFor="int-label">Researcher Label</Label>
            <Input id="int-label" mono value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
        </Grid>

        {(preset === "reduced_solar_generation" ||
          preset === "atmospheric_leakage" ||
          preset === "increased_electrical_demand" ||
          preset === "equipment_replacement") && (
          <div>
            <Label htmlFor="int-param">
              {preset === "reduced_solar_generation"
                ? "Illumination Factor (0..1)"
                : preset === "atmospheric_leakage"
                  ? "Leak Rate (mol/s)"
                  : preset === "increased_electrical_demand"
                    ? "Bus Base Load (W)"
                    : "Solar Array Efficiency (0..1)"}
            </Label>
            <Input
              id="int-param"
              mono
              value={paramValue}
              onChange={(e) => setParamValue(e.target.value)}
            />
          </div>
        )}

        {mode === "scheduled" && (
          <div>
            <Label htmlFor="int-tick">Target Simulation Tick</Label>
            <Input id="int-tick" mono value={tick} onChange={(e) => setTick(e.target.value)} />
          </div>
        )}
      </Stack>
    </Dialog>
  );
}
