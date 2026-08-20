import type { components } from "./schema";
import { ApiClientError, fetchWithAuthRaw, parseErrorResponse } from "./client";

export type GuardrailAuditResult = components["schemas"]["GuardrailAuditResult"];
export type CorpusSearchHit = components["schemas"]["CorpusSearchHit"];
export type CurriculumSearchHit = components["schemas"]["CurriculumSearchHit"];
export type StudyMode = components["schemas"]["StudyMode"];
export type ExamArchetype = components["schemas"]["ExamArchetype"];

export interface SseSessionMeta {
  session_id: string;
  turn_index: number;
  title: string;
  study_mode: StudyMode;
  archetype_mode: ExamArchetype;
}

export interface SseRetrievalProvenance {
  study_mode?: string;
  archetype_mode?: string;
  topic_continuity?: string;
  corpus_hits?: CorpusSearchHit[];
  curriculum_hits?: CurriculumSearchHit[];
  state_snapshot_after?: Record<string, unknown>;
}

export interface SymbolicAllocationRow {
  heir_id?: string;
  heir_name?: string;
  relation?: string;
  exact_fraction?: string;
  amount_vnd?: number;
  forced_heir_644_topup_vnd?: number;
  subject_name?: string;
  age_years?: number;
  severity?: string;
  in_art_12_clause_2_catalog?: boolean;
  liable?: boolean;
}

export interface SseSymbolicAnchor {
  mode: string;
  extraction_method?: string;
  verdict?: string;
  net_estate_vnd?: number;
  art_644_applied?: boolean;
  structured_table?: SymbolicAllocationRow[];
  citations?: string[];
}

export interface SseTelemetry {
  raw_llm_used?: boolean;
  provider?: string;
  model?: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  ttft_ms?: number | null;
  total_ms?: number;
  guardrail_ms?: number;
  was_repaired?: boolean;
}

export interface SseDonePayload {
  session_id: string;
  turn_index: number;
  title: string;
  telemetry: SseTelemetry;
}

export interface SseErrorPayload {
  code: string;
  message: string;
  retryable?: boolean;
}

export interface SseStreamCallbacks {
  onSessionMeta?: (meta: SseSessionMeta) => void;
  onProvenance?: (prov: SseRetrievalProvenance) => void;
  onSymbolicAnchor?: (anchor: SseSymbolicAnchor) => void;
  onThinkDelta?: (delta: string) => void;
  onAnswerDelta?: (delta: string) => void;
  onCitationAudit?: (audit: GuardrailAuditResult) => void;
  onAnswerReplace?: (payload: { answer: string; reason: string }) => void;
  onDone?: (done: SseDonePayload) => void;
  onError?: (err: SseErrorPayload) => void;
}

function dispatchSseFrame(rawFrame: string, callbacks: SseStreamCallbacks): void {
  const lines = rawFrame.split("\n");
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return;
  }
  const rawJson = dataLines.join("\n");
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawJson);
  } catch {
    return;
  }

  switch (eventName) {
    case "session_meta":
      callbacks.onSessionMeta?.(parsed as SseSessionMeta);
      break;
    case "retrieval_provenance":
      callbacks.onProvenance?.(parsed as SseRetrievalProvenance);
      break;
    case "symbolic_anchor":
      callbacks.onSymbolicAnchor?.(parsed as SseSymbolicAnchor);
      break;
    case "think_delta": {
      const content = (parsed as { content?: string }).content;
      if (typeof content === "string") {
        callbacks.onThinkDelta?.(content);
      }
      break;
    }
    case "answer_delta": {
      const content = (parsed as { content?: string }).content;
      if (typeof content === "string") {
        callbacks.onAnswerDelta?.(content);
      }
      break;
    }
    case "citation_audit":
      callbacks.onCitationAudit?.(parsed as GuardrailAuditResult);
      break;
    case "answer_replace":
      callbacks.onAnswerReplace?.(parsed as { answer: string; reason: string });
      break;
    case "done":
      callbacks.onDone?.(parsed as SseDonePayload);
      break;
    case "error":
      callbacks.onError?.(parsed as SseErrorPayload);
      break;
    default:
      break;
  }
}

export async function streamSseEndpoint(params: {
  path: string;
  method: "POST" | "PUT";
  body: unknown;
  callbacks: SseStreamCallbacks;
  signal?: AbortSignal;
}): Promise<void> {
  const { path, method, body, callbacks, signal } = params;
  const res = await fetchWithAuthRaw(path, {
    method,
    body,
    signal,
    headers: {
      Accept: "text/event-stream",
    },
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  if (!res.body) {
    throw new ApiClientError({
      status: 500,
      code: "EMPTY_STREAM_BODY",
      message: "Máy chủ không trả về luồng dữ liệu phản hồi SSE.",
    });
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let sepIndex = buffer.indexOf("\n\n");
      while (sepIndex !== -1) {
        const frame = buffer.slice(0, sepIndex).trim();
        buffer = buffer.slice(sepIndex + 2);
        if (frame) {
          dispatchSseFrame(frame, callbacks);
        }
        sepIndex = buffer.indexOf("\n\n");
      }
    }
    const tail = (buffer + decoder.decode()).trim();
    if (tail) {
      dispatchSseFrame(tail, callbacks);
    }
  } finally {
    reader.releaseLock();
  }
}
