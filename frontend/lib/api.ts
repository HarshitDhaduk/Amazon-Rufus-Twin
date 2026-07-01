import {
  AnalyzeRequest,
  AnalyzeResponse,
  MarketEstimate,
  PersonaContext,
  ReportCard,
  SSEEvent,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function analyzeProducts(req: AnalyzeRequest): Promise<AnalyzeResponse> {
  const res = await fetch(`${API_BASE}/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });

  if (!res.ok) {
    const error = await res.json().catch(() => ({ detail: "Unknown error" }));
    throw new Error(error.detail ?? `HTTP ${res.status}`);
  }

  return res.json();
}

export interface StreamCallbacks {
  onPersona?: (persona: PersonaContext) => void;
  onQueryPlan?: (plan: { query_type: string; routing: Record<string, unknown> }) => void;
  onToken: (token: string) => void;
  onReportCard: (report: ReportCard) => void;
  onMarketEstimate: (estimate: MarketEstimate) => void;
  onError: (err: Error) => void;
  onDone: () => void;
}

/**
 * Stream analysis via SSE.
 *
 * Event sequence (matches the backend contract in routers/analyze.py):
 *   persona → query_plan → token (many) → report_card → market_estimate → [DONE]
 *
 * Pass an AbortSignal to cancel the stream — e.g. on component unmount — so
 * the underlying fetch reader is released and the recommendation generation
 * on the server can short-circuit when the client disconnects.
 */
export async function streamAnalysis(
  req: AnalyzeRequest,
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  try {
    const res = await fetch(`${API_BASE}/analyze/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
      signal,
    });

    if (!res.ok) {
      const error = await res.json().catch(() => ({ detail: "Unknown error" }));
      throw new Error(error.detail ?? `HTTP ${res.status}`);
    }

    if (!res.body) {
      throw new Error("Streaming is not supported by this browser (no response body).");
    }

    reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split("\n\n");
      buffer = chunks.pop() ?? "";

      for (const chunk of chunks) {
        const line = chunk.trim();
        if (!line || !line.startsWith("data: ")) continue;
        const data = line.slice(6).trim();
        if (data === "[DONE]") {
          callbacks.onDone();
          return;
        }

        let event: SSEEvent;
        try {
          event = JSON.parse(data) as SSEEvent;
        } catch (parseErr) {
          // Malformed chunk (partial frame, non-JSON payload). Log but keep
          // reading — the rest of the stream may still be intact.
          // eslint-disable-next-line no-console
          conso