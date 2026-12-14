import { useState } from "react";
import { Toggle } from "@/components/inputs/Toggle";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import type { SpacecraftComponentSnapshot, SpacecraftStateSnapshot } from "@/types/api";

interface NodeLayout {
  id: string;
  x: number;
  y: number;
  label: string;
  system: string;
}

const NODE_LAYOUT: readonly NodeLayout[] = [
  { id: "solar_array", x: 90, y: 55, label: "solar_array", system: "ELEC" },
  { id: "battery_bank", x: 90, y: 155, label: "battery_bank", system: "ELEC" },
  { id: "power_bus", x: 255, y: 105, label: "power_bus", system: "ELEC" },
  { id: "coolant_pump", x: 430, y: 175, label: "coolant_pump", system: "THERM" },
  { id: "radiator", x: 615, y: 175, label: "radiator", system: "THERM" },
  { id: "o2_generator", x: 430, y: 55, label: "o2_generator", system: "ECLSS" },
  { id: "co2_scrubber", x: 430, y: 115, label: "co2_scrubber", system: "ECLSS" },
  { id: "habitat", x: 615, y: 85, label: "habitat", system: "HAB" },
  { id: "thruster", x: 430, y: 245, label: "thruster", system: "PROP" },
];

const NODE_BY_ID = new Map(NODE_LAYOUT.map((n) => [n.id, n]));

function statusStroke(operatingState: string | undefined): string {
  const s = (operatingState ?? "").toLowerCase();
  if (s === "faulted" || s === "depleted" || s === "unpowered") return "var(--asl-status-fault)";
  if (s === "degraded") return "var(--asl-status-warning)";
  if (s === "online" || s === "nominal" || s === "firing") return "var(--asl-status-nominal)";
  return "var(--asl-border-strong)";
}

function edgeStyle(connectionType: string): { stroke: string; dash?: string } {
  if (connectionType === "power") {
    return { stroke: "var(--asl-text-secondary)" };
  }
  if (connectionType === "thermal" || connectionType === "coolant") {
    return { stroke: "var(--asl-status-warning)", dash: "4 2" };
  }
  if (connectionType === "atmosphere") {
    return { stroke: "var(--asl-status-active)", dash: "2 2" };
  }
  return { stroke: "var(--asl-border-strong)" };
}

function componentHeadline(comp: SpacecraftComponentSnapshot | undefined): string {
  if (!comp) return "—";
  const p = comp.properties;
  switch (comp.component_id) {
    case "solar_array":
      return `${Number(p.output_w ?? 0).toFixed(0)} W`;
    case "battery_bank":
      return `${(Number(p.soc ?? 0) * 100).toFixed(1)}%`;
    case "power_bus":
      return `${Number(p.delivered_power_w ?? 0).toFixed(0)}/${Number(p.total_demand_w ?? 0).toFixed(0)} W`;
    case "coolant_pump":
      return `flow ${Number(p.flow_rate ?? 0).toFixed(2)}`;
    case "radiator":
      return `rej ${Number(p.rejection_w ?? 0).toFixed(0)} W`;
    case "o2_generator":
      return `${Number(p.power_w ?? 0).toFixed(0)} W`;
    case "co2_scrubber":
      return `${Number(p.power_w ?? 0).toFixed(0)} W`;
    case "habitat":
      return `${(Number(p.temperature_k ?? 0) - 273.15).toFixed(1)} C`;
    case "thruster":
      return `thr ${Number(p.thrust_n ?? 0).toFixed(0)} N`;
    default:
      return comp.operating_state;
  }
}

export interface SpacecraftTopologyProps {
  snapshot: SpacecraftStateSnapshot;
  selectedId: string | null;
  onSelectComponent: (id: string) => void;
}

/** Interactive 9-component Odyssey dependency topology showing power, thermal/coolant, and atmosphere edges. */
export function SpacecraftTopology({
  snapshot,
  selectedId,
  onSelectComponent,
}: SpacecraftTopologyProps) {
  const [showPower, setShowPower] = useState(true);
  const [showThermal, setShowThermal] = useState(true);
  const [showAtmosphere, setShowAtmosphere] = useState(true);

  const visibleConnections = snapshot.connections.filter((conn) => {
    if (conn.connection_type === "power") return showPower;
    if (conn.connection_type === "thermal" || conn.connection_type === "coolant") return showThermal;
    if (conn.connection_type === "atmosphere") return showAtmosphere;
    return true;
  });

  return (
    <Panel
      title="Spacecraft Topology & Fault Propagation"
      subtitle={`Tick ${snapshot.tick}`}
      actions={
        <Row gap="3">
          <Toggle checked={showPower} onChange={setShowPower} label="Power" />
          <Toggle checked={showThermal} onChange={setShowThermal} label="Thermal" />
          <Toggle checked={showAtmosphere} onChange={setShowAtmosphere} label="Atmos" />
        </Row>
      }
    >
      <div className="w-full overflow-x-auto">
        <svg viewBox="0 0 720 290" className="w-full min-w-[540px] h-auto select-none">
          <defs>
            <marker
              id="asl-arrow"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="5"
              markerHeight="5"
              orient="auto-start-reverse"
            >
              <path d="M 0 2 L 8 5 L 0 8 z" fill="var(--asl-text-muted)" />
            </marker>
          </defs>

          {visibleConnections.map((conn, idx) => {
            const src = NODE_BY_ID.get(conn.source_id);
            const dst = NODE_BY_ID.get(conn.target_id);
            if (!src || !dst) return null;
            const style = edgeStyle(conn.connection_type);
            const highlighted =
              selectedId === conn.source_id || selectedId === conn.target_id;
            const x1 = src.x + (dst.x >= src.x ? 54 : -54);
            const y1 = src.y;
            const x2 = dst.x + (dst.x >= src.x ? -58 : 58);
            const y2 = dst.y;
            return (
              <line
                key={`${conn.source_id}-${conn.target_id}-${conn.connection_type}-${idx}`}
                x1={x1}
                y1={y1}
                x2={x2}
                y2={y2}
                stroke={style.stroke}
                strokeWidth={highlighted ? 1.8 : 1}
                strokeOpacity={highlighted ? 0.95 : 0.45}
                strokeDasharray={style.dash}
                markerEnd="url(#asl-arrow)"
              />
            );
          })}

          {NODE_LAYOUT.map((node) => {
            const comp = snapshot.components[node.id];
            const isSelected = selectedId === node.id;
            const borderStroke = statusStroke(comp?.operating_state);
            const faultCode = comp?.internal_state?.fault_code;
            const hasFault = typeof faultCode === "string" && faultCode !== "none";
            return (
              <g
                key={node.id}
                transform={`translate(${node.x - 56}, ${node.y - 22})`}
                onClick={() => onSelectComponent(node.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelectComponent(node.id);
                  }
                }}
                style={{ cursor: "pointer" }}
              >
                <rect
                  width={112}
                  height={44}
                  rx={2}
                  fill={isSelected ? "var(--asl-bg-interactive-active)" : "var(--asl-bg-surface-secondary)"}
                  stroke={isSelected ? "var(--asl-focus-ring)" : borderStroke}
                  strokeWidth={isSelected ? 1.8 : 1.2}
                />
                <text
                  x={6}
                  y={13}
                  fill="var(--asl-text-primary)"
                  fontSize="10"
                  fontWeight="600"
                  fontFamily="var(--asl-font-mono)"
                >
                  {node.label}
                </text>
                <text
                  x={106}
                  y={13}
                  textAnchor="end"
                  fill="var(--asl-text-muted)"
                  fontSize="8.5"
                  fontFamily="var(--asl-font-mono)"
                >
                  {node.system}
                </text>
                <text
                  x={6}
                  y={27}
                  fill={borderStroke}
                  fontSize="9.5"
                  fontFamily="var(--asl-font-mono)"
                >
                  {(comp?.operating_state ?? "unknown").toUpperCase()}
                </text>
                <text
                  x={106}
                  y={27}
                  textAnchor="end"
                  fill="var(--asl-text-secondary)"
                  fontSize="9.5"
                  fontFamily="var(--asl-font-mono)"
                >
                  {componentHeadline(comp)}
                </text>
                {hasFault && (
                  <text
                    x={6}
                    y={39}
                    fill="var(--asl-status-fault)"
                    fontSize="8.5"
                    fontFamily="var(--asl-font-mono)"
                  >
                    FAULT: {String(faultCode)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
    </Panel>
  );
}
