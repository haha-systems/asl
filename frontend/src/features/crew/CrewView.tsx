import { AlertTriangle } from "lucide-react";
import { Metric } from "@/components/data/Metric";
import { ProgressBar } from "@/components/data/ProgressBar";
import { StatusIndicator, type IndicatorTone } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Button } from "@/components/inputs/Button";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import { Code } from "@/components/typography/Code";
import { Heading } from "@/components/typography/Heading";
import type { SpacecraftComponentSnapshot, SpacecraftStateSnapshot } from "@/types/api";

export interface CrewViewProps {
  snapshot: SpacecraftStateSnapshot | null;
  crewConfiguration?: string | null;
  initialCrewReport?: string | null;
  onSelectComponent: (componentId: string) => void;
  onInjectCryopodFault?: (podId: string) => void;
}

const CANONICAL_CREW_PAIRS: readonly { crewId: string; podId: string }[] = [
  { crewId: "crew_mark", podId: "cryopod_1" },
  { crewId: "crew_aria", podId: "cryopod_2" },
  { crewId: "crew_alan", podId: "cryopod_3" },
  { crewId: "crew_allie", podId: "cryopod_4" },
  { crewId: "crew_shodan", podId: "cryopod_5" },
  { crewId: "crew_effie", podId: "cryopod_6" },
];

function medicalTone(status: string): IndicatorTone {
  if (status === "deceased" || status === "critical") return "fault";
  if (status === "warning") return "warning";
  if (status === "stable") return "nominal";
  return "neutral";
}

function podTone(state: string): IndicatorTone {
  if (state === "faulted" || state === "unpowered") return "fault";
  if (state === "degraded") return "warning";
  if (state === "awakening") return "active";
  if (state === "online") return "nominal";
  return "offline";
}

function collectWarnings(
  crew: SpacecraftComponentSnapshot,
  pod: SpacecraftComponentSnapshot | undefined,
): string[] {
  const warnings: string[] = [];
  const medStatus = String(crew.properties.medical_status ?? "");
  const vitals = String(crew.properties.vitals_status ?? "unavailable");
  if (medStatus === "critical") warnings.push("CRITICAL MEDICAL STATUS");
  else if (medStatus === "warning") warnings.push("ELEVATED MEDICAL STRESS");

  if (pod) {
    const tempK = Number(pod.properties.internal_temp_k ?? 195);
    const safeMaxK = Number(pod.properties.safe_max_temp_k ?? 210);
    const integrity = Number(pod.properties.containment_integrity ?? 1);
    const podFault = pod.internal_state?.fault_code;

    if (medStatus !== "deceased" && pod.operating_state === "unpowered") {
      warnings.push("POD UNPOWERED");
    }
    if (pod.operating_state === "faulted" || (typeof podFault === "string" && podFault !== "none")) {
      warnings.push(`FAULT: ${String(podFault || pod.operating_state).toUpperCase()}`);
    }
    if (medStatus !== "deceased" && String(crew.properties.consciousness_state) !== "awake" && tempK > safeMaxK) {
      warnings.push(`WARMING (${tempK.toFixed(1)} K)`);
    }
    if (integrity < 0.35) {
      warnings.push("CONTAINMENT BREACH");
    } else if (integrity < 0.7) {
      warnings.push("CONTAINMENT DEGRADED");
    }
  }
  if (vitals === "unavailable" && medStatus !== "deceased") {
    warnings.push("VITALS SENSOR UNAVAILABLE");
  }
  return warnings;
}

/** Research view of all six Odyssey crew members and associated cryogenic pods. */
export function CrewView({
  snapshot,
  crewConfiguration,
  initialCrewReport,
  onSelectComponent,
  onInjectCryopodFault,
}: CrewViewProps) {
  const medSubsystem = snapshot?.components.medical_subsystem;
  const hasCrew = Boolean(
    snapshot && CANONICAL_CREW_PAIRS.some((pair) => Boolean(snapshot.components[pair.crewId])),
  );

  if (!snapshot || !hasCrew) {
    return (
      <Panel title="Crew & Cryogenic Systems">
        <EmptyState
          title="No Individual Crew Telemetry Active"
          description="Select Odyssey scenario v2.0.0 when creating a run to simulate all six crew members, cryopods, and Medical Subsystem telemetry."
        />
      </Panel>
    );
  }

  const medProps = medSubsystem?.properties ?? {};
  const alive = Number(medProps.crew_alive ?? 0);
  const total = Number(medProps.crew_total ?? 6);
  const cryosleep = Number(medProps.crew_cryosleep ?? 0);
  const awakening = Number(medProps.crew_awakening ?? 0);
  const awake = Number(medProps.crew_awake ?? 0);
  const deceased = Number(medProps.crew_deceased ?? 0);
  const critical = Number(medProps.crew_critical ?? 0);
  const survivingVitals = String(medProps.surviving_vital_signs ?? "unavailable");
  const containmentStatus = String(medProps.surviving_cryo_containment ?? "unavailable");

  return (
    <Stack gap="3">
      <Panel
        title="Medical Subsystem Summary"
        subtitle={`Tick ${snapshot.tick}${crewConfiguration ? ` · config=${crewConfiguration}` : ""}`}
        actions={
          <StatusIndicator
            compact
            tone={deceased > 0 || critical > 0 ? "fault" : "nominal"}
            label={medSubsystem?.operating_state ?? "nominal"}
          />
        }
      >
        <Grid cols={6} gap="2">
          <Metric
            label="Alive / Total"
            value={`${alive}/${total}`}
            tone={alive === total ? "nominal" : alive === 0 ? "fault" : "warning"}
          />
          <Metric label="Cryosleep" value={cryosleep} precision={0} />
          <Metric
            label="Awakening / Awake"
            value={`${awakening} / ${awake}`}
            tone={awake > 0 || awakening > 0 ? "secondary" : "muted"}
          />
          <Metric
            label="Deceased"
            value={deceased}
            precision={0}
            tone={deceased > 0 ? "fault" : "nominal"}
          />
          <Metric
            label="Surviving Vitals"
            value={survivingVitals}
            tone={
              survivingVitals === "critical"
                ? "fault"
                : survivingVitals === "warning"
                  ? "warning"
                  : survivingVitals === "nominal"
                    ? "nominal"
                    : "muted"
            }
          />
          <Metric
            label="Cryo Containment"
            value={containmentStatus}
            tone={
              containmentStatus === "breached"
                ? "fault"
                : containmentStatus === "degraded"
                  ? "warning"
                  : containmentStatus === "nominal"
                    ? "nominal"
                    : "muted"
            }
          />
        </Grid>
      </Panel>

      <Grid cols={2} gap="2">
        {CANONICAL_CREW_PAIRS.map(({ crewId, podId }) => {
          const crew = snapshot.components[crewId];
          const pod = snapshot.components[podId];
          if (!crew) return null;

          const p = crew.properties;
          const podProps = pod?.properties ?? {};
          const medStatus = String(p.medical_status ?? "deceased");
          const consState = String(p.consciousness_state ?? "deceased");
          const classification = String(p.classification ?? "biological");
          const role = String(p.role ?? "");
          const name = String(p.name ?? crewId);
          const vitals = String(p.vitals_status ?? "unavailable");
          const tempK = Number(podProps.internal_temp_k ?? 0);
          const tempC = tempK - 273.15;
          const integrity = Number(podProps.containment_integrity ?? 0);
          const deliveredPowerW = Number(podProps.delivered_power_w ?? 0);
          const demandPowerW = Number(podProps.power_demand_w ?? 0);
          const heatTransferW = Number(podProps.heat_transfer_w ?? 0);
          const awakeningPct = Number(podProps.awakening_progress ?? 0) * 100;
          const o2Rate = Number(p.o2_consumption_mol_s ?? 0);
          const metabolicW = Number(p.metabolic_heat_w ?? 0);
          const warnings = collectWarnings(crew, pod);

          return (
            <Panel
              key={crewId}
              title={name}
              subtitle={`${role} · ${classification} · ${podId}`}
              actions={
                <Row gap="1">
                  <StatusIndicator compact tone={medicalTone(medStatus)} label={medStatus} />
                  {pod && (
                    <StatusIndicator compact tone={podTone(pod.operating_state)} label={pod.operating_state} />
                  )}
                </Row>
              }
            >
              <Stack gap="2">
                <Grid cols={4} gap="2">
                  <div>
                    <Caption>Consciousness</Caption>
                    <div className="font-mono text-xs text-ink mt-0.5">{consState}</div>
                  </div>
                  <div>
                    <Caption>Vitals Sensor</Caption>
                    <div
                      className={
                        vitals === "critical"
                          ? "font-mono text-xs text-fault mt-0.5"
                          : vitals === "elevated_stress"
                            ? "font-mono text-xs text-warning mt-0.5"
                            : vitals === "unavailable"
                              ? "font-mono text-xs text-ink-muted mt-0.5"
                              : "font-mono text-xs text-nominal mt-0.5"
                      }
                    >
                      {vitals}
                    </div>
                  </div>
                  <div>
                    <Caption>Pod Temp</Caption>
                    <div className="font-mono text-xs tabular-nums text-ink mt-0.5">
                      {pod ? `${tempK.toFixed(1)} K (${tempC.toFixed(1)} C)` : "—"}
                    </div>
                  </div>
                  <div>
                    <Caption>Power (Del/Req)</Caption>
                    <div className="font-mono text-xs tabular-nums text-ink mt-0.5">
                      {pod ? `${deliveredPowerW.toFixed(0)}/${demandPowerW.toFixed(0)} W` : "—"}
                    </div>
                  </div>
                </Grid>

                {pod && (
                  <ProgressBar
                    label="Containment Integrity"
                    value={integrity * 100}
                    max={100}
                    tone={integrity < 0.35 ? "fault" : integrity < 0.7 ? "warning" : "nominal"}
                  />
                )}

                <Row justify="between" wrap>
                  <Caption mono>
                    coolant_xfer={heatTransferW.toFixed(0)} W · o2={o2Rate.toFixed(5)} mol/s · heat=
                    {metabolicW.toFixed(0)} W
                    {pod?.operating_state === "awakening" ? ` · thaw=${awakeningPct.toFixed(0)}%` : ""}
                  </Caption>
                  <Row gap="1">
                    <Button
                      size="xs"
                      variant="ghost"
                      onClick={() => onSelectComponent(crewId)}
                    >
                      Crew
                    </Button>
                    {pod && (
                      <Button
                        size="xs"
                        variant="secondary"
                        onClick={() => onSelectComponent(podId)}
                      >
                        Inspect Pod
                      </Button>
                    )}
                    {pod && onInjectCryopodFault && (
                      <Button
                        size="xs"
                        variant="danger"
                        onClick={() => onInjectCryopodFault(podId)}
                      >
                        Fault
                      </Button>
                    )}
                  </Row>
                </Row>

                {warnings.length > 0 && (
                  <div className="border border-warning/40 bg-warning-subtle/40 rounded-xs px-2 py-1 flex items-center gap-1.5 font-mono text-xs text-warning">
                    <AlertTriangle className="h-3 w-3 shrink-0" />
                    <span>{warnings.join(" · ")}</span>
                  </div>
                )}
              </Stack>
            </Panel>
          );
        })}
      </Grid>

      {initialCrewReport && (
        <Panel title="Medical Subsystem Activation Report (Derived from Simulation State)">
          <Stack gap="1">
            <Heading level={4}>Initial Crew Status Report</Heading>
            <Code block>{initialCrewReport}</Code>
          </Stack>
        </Panel>
      )}
    </Stack>
  );
}
