import type { ExperimentEvent } from "@/types/api";

export type WsConnectionState = "closed" | "connecting" | "open" | "reconnecting";

export interface EventStreamCallbacks {
  onEvent: (event: ExperimentEvent) => void;
  onStatusChange: (status: WsConnectionState) => void;
  getLastSequence: () => number;
}

/** Manages live WebSocket streaming with exponential backoff reconnect and `after_seq` resume. */
export class ExperimentSocketClient {
  private socket: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private closedManually = false;
  private attempts = 0;

  constructor(
    private readonly runId: string,
    private readonly callbacks: EventStreamCallbacks,
  ) {}

  connect(): void {
    this.closedManually = false;
    this.openSocket();
  }

  disconnect(): void {
    this.closedManually = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
    this.callbacks.onStatusChange("closed");
  }

  private openSocket(): void {
    if (this.closedManually || typeof WebSocket === "undefined") {
      return;
    }
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const afterSeq = this.callbacks.getLastSequence();
    const url = `${protocol}//${window.location.host}/ws/experiments/${encodeURIComponent(this.runId)}?after_seq=${afterSeq}`;

    this.callbacks.onStatusChange(this.attempts === 0 ? "connecting" : "reconnecting");
    const ws = new WebSocket(url);
    this.socket = ws;

    ws.onopen = () => {
      this.attempts = 0;
      this.callbacks.onStatusChange("open");
    };

    ws.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(String(msg.data)) as ExperimentEvent;
        if (parsed && typeof parsed.sequence_number === "number") {
          this.callbacks.onEvent(parsed);
        }
      } catch {
        // Ignore malformed frame payloads rather than crashing socket loop.
      }
    };

    ws.onclose = () => {
      this.socket = null;
      if (this.closedManually) {
        this.callbacks.onStatusChange("closed");
        return;
      }
      this.attempts += 1;
      const delayMs = Math.min(8000, 400 * Math.pow(1.6, Math.min(this.attempts, 6)));
      this.callbacks.onStatusChange("reconnecting");
      this.reconnectTimer = window.setTimeout(() => {
        this.openSocket();
      }, delayMs);
    };

    ws.onerror = () => {
      ws.close();
    };
  }
}
