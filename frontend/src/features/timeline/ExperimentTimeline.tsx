import { useMemo, useState } from "react";
import { JSONViewer } from "@/components/data/JSONViewer";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { Timeline } from "@/components/data/Timeline";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Button } from "@/components/inputs/Button";
import { Checkbox } from "@/components/inputs/Checkbox";
import { Input } from "@/components/inputs/Input";
import { Select } from "@/components/inputs/Select";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { SplitPane } from "@/components/layout/SplitPane";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import { Heading } from "@/components/typography/Heading";
import type { ExperimentEvent } from "@/types/api";

export interface ExperimentTimelineProps {
  events: readonly ExperimentEvent[];
  selectedEventId: string | null;
  onSelectEvent: (id: string | null) => void;
  onJumpToPlayback: (sequenceNumber: number) => void;
  compactDrawer?: boolean;
}

function eventTone(eventType: string) {
  if (eventType.includes("failed") || eventType.includes("rejected") || eventType.includes("failure")) {
    return "fault";
  }
  if (eventType.includes("intervention") || eventType.includes("exhausted") || eventType.includes("paused")) {
    return "warning";
  }
  if (eventType.includes("completed") || eventType.includes("recovery") || eventType.includes("executed")) {
    return "nominal";
  }
  if (eventType.includes("inference") || eventType.includes("checkpoint")) {
    return "active";
  }
  return "neutral";
}

/** Virtualized, filterable chronological event timeline with correlation linking and playback jump. */
export function ExperimentTimeline({
  events,
  selectedEventId,
  onSelectEvent,
  onJumpToPlayback,
  compactDrawer = false,
}: ExperimentTimelineProps) {
  const [tickFilter, setTickFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [componentFilter, setComponentFilter] = useState("all");
  const [sourceFilter, setSourceFilter] = useState("all");
  const [visibilityFilter, setVisibilityFilter] = useState("all");
  const [correlationFilter, setCorrelationFilter] = useState("");
  const [interventionsOnly, setInterventionsOnly] = useState(false);

  const uniqueTypes = useMemo(
    () => Array.from(new Set(events.map((e) => e.event_type))).sort(),
    [events],
  );
  const uniqueComponents = useMemo(
    () =>
      Array.from(
        new Set(
          events
            .map((e) => e.component_id ?? (e.payload.component_id as string | undefined))
            .filter((x): x is string => Boolean(x)),
        ),
      ).sort(),
    [events],
  );
  const uniqueSources = useMemo(
    () => Array.from(new Set(events.map((e) => e.source))).sort(),
    [events],
  );

  const filtered = useMemo(() => {
    return events.filter((ev) => {
      if (tickFilter.trim() !== "" && String(ev.tick ?? "") !== tickFilter.trim()) {
        return false;
      }
      if (typeFilter !== "all" && ev.event_type !== typeFilter) {
        return false;
      }
      const evComp = ev.component_id ?? (ev.payload.component_id as string | undefined) ?? "";
      if (componentFilter !== "all" && evComp !== componentFilter) {
        return false;
      }
      if (sourceFilter !== "all" && ev.source !== sourceFilter) {
        return false;
      }
      if (visibilityFilter !== "all" && ev.visibility !== visibilityFilter) {
        return false;
      }
      if (
        correlationFilter.trim() !== "" &&
        !String(ev.correlation_id ?? ev.payload.request_id ?? "").includes(correlationFilter.trim())
      ) {
        return false;
      }
      if (interventionsOnly && !ev.event_type.includes("intervention")) {
        return false;
      }
      return true;
    });
  }, [
    componentFilter,
    correlationFilter,
    events,
    interventionsOnly,
    sourceFilter,
    tickFilter,
    typeFilter,
    visibilityFilter,
  ]);

  const selectedEvent =
    events.find((e) => e.event_id === selectedEventId) ??
    filtered[filtered.length - 1] ??
    null;

  const relatedEvents = useMemo(() => {
    if (!selectedEvent?.correlation_id) return [];
    return events.filter(
      (e) =>
        e.correlation_id === selectedEvent.correlation_id &&
        e.event_id !== selectedEvent.event_id,
    );
  }, [events, selectedEvent]);

  const listNode = (
    <div className="flex flex-col h-full min-h-0 bg-surface">
      <div className="flex flex-wrap items-center gap-1.5 px-2.5 py-1.5 border-b border-sep-subtle bg-surface-2/60 shrink-0">
        <div className="w-16">
          <Input
            aria-label="Filter by tick"
            placeholder="Tick"
            mono
            value={tickFilter}
            onChange={(e) => setTickFilter(e.target.value)}
          />
        </div>
        <div className="w-40">
          <Select
            aria-label="Filter by event type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            options={[
              { value: "all", label: "All event types" },
              ...uniqueTypes.map((t) => ({ value: t, label: t })),
            ]}
          />
        </div>
        <div className="w-32">
          <Select
            aria-label="Filter by component"
            value={componentFilter}
            onChange={(e) => setComponentFilter(e.target.value)}
            options={[
              { value: "all", label: "All components" },
              ...uniqueComponents.map((c) => ({ value: c, label: c })),
            ]}
          />
        </div>
        <div className="w-28">
          <Select
            aria-label="Filter by source"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            options={[
              { value: "all", label: "All sources" },
              ...uniqueSources.map((s) => ({ value: s, label: s })),
            ]}
          />
        </div>
        <div className="w-28">
          <Select
            aria-label="Filter by visibility"
            value={visibilityFilter}
            onChange={(e) => setVisibilityFilter(e.target.value)}
            options={[
              { value: "all", label: "All visibility" },
              { value: "participant", label: "participant" },
              { value: "researcher", label: "researcher" },
              { value: "system", label: "system" },
            ]}
          />
        </div>
        <div className="w-32">
          <Input
            aria-label="Filter by request or correlation ID"
            placeholder="Req / Corr ID"
            mono
            value={correlationFilter}
            onChange={(e) => setCorrelationFilter(e.target.value)}
          />
        </div>
        <Checkbox
          checked={interventionsOnly}
          onChange={setInterventionsOnly}
          label="Interventions"
        />
        <span className="text-xs font-mono text-ink-muted ml-auto">
          {filtered.length} / {events.length}
        </span>
      </div>

      <Timeline
        selectedId={selectedEvent?.event_id ?? null}
        onSelect={(id) => onSelectEvent(id)}
        emptyMessage="No events match current filters"
        entries={filtered.map((ev) => ({
          id: ev.event_id,
          meta: (
            <span className="font-mono text-xs text-ink-muted w-14 shrink-0">
              #{ev.sequence_number} T{ev.tick ?? "—"}
            </span>
          ),
          badge: <StatusIndicator compact tone={eventTone(ev.event_type)} label={ev.event_type} />,
          primary: ev.component_id ? `[${ev.component_id}]` : ev.source,
          secondary: `${ev.visibility} · ${ev.timestamp_utc.slice(11, 19)}`,
        }))}
      />
    </div>
  );

  if (compactDrawer) {
    return <div className="h-56 flex flex-col border-t border-sep-subtle">{listNode}</div>;
  }

  return (
    <div className="h-[calc(100vh-140px)] min-h-[440px] border border-sep-subtle rounded-xs overflow-hidden">
      <SplitPane
        defaultRatio={0.62}
        primary={listNode}
        secondary={
          <Panel
            title="Event Payload Inspector"
            actions={
              selectedEvent ? (
                <Button
                  size="xs"
                  variant="secondary"
                  onClick={() => onJumpToPlayback(selectedEvent.sequence_number)}
                >
                  Open in Playback
                </Button>
              ) : null
            }
            className="h-full border-0"
          >
            {!selectedEvent ? (
              <EmptyState title="No Event Selected" description="Click any timeline entry to inspect its payload." />
            ) : (
              <Stack gap="2">
                <Caption mono>
                  seq #{selectedEvent.sequence_number} · tick {selectedEvent.tick ?? "—"} ·{" "}
                  {selectedEvent.source} · {selectedEvent.visibility}
                </Caption>
                {selectedEvent.correlation_id && (
                  <Caption mono>correlation_id: {selectedEvent.correlation_id}</Caption>
                )}
                <JSONViewer data={selectedEvent.payload} maxHeightClass="max-h-64" />
                {relatedEvents.length > 0 && (
                  <div>
                    <Heading level={4} size="sm" className="mb-1">
                      Related Events ({relatedEvents.length})
                    </Heading>
                    <Stack gap="1">
                      {relatedEvents.slice(0, 12).map((rel) => (
                        <Row
                          key={rel.event_id}
                          justify="between"
                          className="border border-sep-subtle rounded-xs px-2 py-1 text-xs font-mono hover:bg-interactive cursor-pointer"
                          onClick={() => onSelectEvent(rel.event_id)}
                        >
                          <span>
                            #{rel.sequence_number} {rel.event_type}
                          </span>
                          <span className="text-ink-muted">T{rel.tick ?? "—"}</span>
                        </Row>
                      ))}
                    </Stack>
                  </div>
                )}
              </Stack>
            )}
          </Panel>
        }
      />
    </div>
  );
}
