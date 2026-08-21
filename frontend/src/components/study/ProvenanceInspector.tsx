import * as Tabs from "@radix-ui/react-tabs";
import { Activity, Calculator, Database, ShieldCheck } from "lucide-react";
import type { GuardrailAuditResult } from "../../api/endpoints";
import type {
  SseRetrievalProvenance,
  SseSymbolicAnchor,
  SseTelemetry,
} from "../../api/sse";
import { useStatuteDrawer } from "../../contexts/StatuteDrawerContext";
import { parseClausePathOrMention } from "../../lib/citations";
import { formatLatencyMs, formatScoreSafe, formatVnd } from "../../lib/format";
import { EmptyStatePanel, StatusPill } from "../ui/Primitives";

export interface InspectedTurnData {
  turnIndex: number;
  provenance?: SseRetrievalProvenance | null;
  symbolicAnchor?: SseSymbolicAnchor | null;
  citationAudit?: GuardrailAuditResult | null;
  telemetry?: SseTelemetry | null;
}

export function ProvenanceInspector({
  data,
}: {
  data: InspectedTurnData | null;
}) {
  const { openStatute } = useStatuteDrawer();

  if (!data) {
    return (
      <div className="p-4" data-testid="provenance-inspector">
        <EmptyStatePanel
          title="Chưa chọn lượt trả lời để soi chiếu X-Ray"
          description="Gửi câu hỏi pháp lý hoặc bấm nút X-Ray trên một lượt trả lời để kiểm tra nguồn truy xuất Hybrid RAG, phép tính Symbolic và Guardrail."
        />
      </div>
    );
  }

  const corpusHits = data.provenance?.corpus_hits ?? [];
  const curriculumHits = data.provenance?.curriculum_hits ?? [];
  const anchor = data.symbolicAnchor ?? null;
  const audit = data.citationAudit ?? null;
  const telemetry = data.telemetry ?? null;

  return (
    <div className="flex h-full flex-col bg-rail" data-testid="provenance-inspector">
      <div className="border-b border-hairline px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">
            X-Ray Provenance (Lượt #{data.turnIndex + 1})
          </h2>
          {data.provenance?.archetype_mode && (
            <StatusPill tone="accent">{data.provenance.archetype_mode}</StatusPill>
          )}
        </div>
      </div>

      <Tabs.Root defaultValue="anchor" className="flex min-h-0 flex-1 flex-col">
        <Tabs.List
          aria-label="Các lớp kiểm chứng X-Ray"
          className="grid grid-cols-3 gap-1 border-b border-hairline bg-surface p-1.5"
        >
          <Tabs.Trigger
            value="anchor"
            data-testid="xray-tab-anchor"
            className="inline-flex min-h-[32px] items-center justify-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-secondary transition-colors data-[state=active]:bg-accent-subtle data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Calculator className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Symbolic</span>
          </Tabs.Trigger>
          <Tabs.Trigger
            value="rag"
            data-testid="xray-tab-rag"
            className="inline-flex min-h-[32px] items-center justify-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-secondary transition-colors data-[state=active]:bg-accent-subtle data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Database className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>RAG ({corpusHits.length})</span>
          </Tabs.Trigger>
          <Tabs.Trigger
            value="audit"
            data-testid="xray-tab-audit"
            className="inline-flex min-h-[32px] items-center justify-center gap-1 rounded-sm px-2 py-1 text-xs font-medium text-secondary transition-colors data-[state=active]:bg-accent-subtle data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <ShieldCheck className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Guardrail</span>
          </Tabs.Trigger>
        </Tabs.List>

        <div className="flex-1 overflow-y-auto p-3.5">
          <Tabs.Content value="anchor" className="space-y-3 focus:outline-none">
            {anchor ? (
              <div className="space-y-3 rounded-md border border-hairline bg-surface p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <StatusPill tone="success">{anchor.mode}</StatusPill>
                  {anchor.extraction_method && (
                    <span className="tabular-mono text-xs text-muted">
                      {anchor.extraction_method}
                    </span>
                  )}
                </div>

                {anchor.verdict && (
                  <p className="rounded-sm border border-accent-border bg-accent-subtle p-2.5 text-xs font-semibold text-accent">
                    {anchor.verdict}
                  </p>
                )}

                {anchor.structured_table && anchor.structured_table.length > 0 && (
                  <div className="overflow-x-auto rounded-sm border border-hairline">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="bg-rail text-muted">
                        <tr>
                          <th className="border-b border-hairline px-2.5 py-2 font-semibold">
                            Chủ thể
                          </th>
                          <th className="border-b border-hairline px-2.5 py-2 font-semibold">
                            Tỷ lệ / Phân loại
                          </th>
                          <th className="border-b border-hairline px-2.5 py-2 text-right font-semibold">
                            Giá trị / Kết luận
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {anchor.structured_table.map((row, idx) => (
                          <tr key={idx} className="border-b border-hairline last:border-b-0">
                            <td className="px-2.5 py-2 font-medium text-primary">
                              {row.heir_name ?? row.subject_name ?? "--"}
                              {row.relation ? (
                                <span className="ml-1 text-muted">({row.relation})</span>
                              ) : null}
                            </td>
                            <td className="tabular-mono px-2.5 py-2 text-secondary">
                              {row.exact_fraction ??
                                (row.age_years != null
                                  ? `${row.age_years} tuổi (${row.severity ?? ""})`
                                  : "--")}
                            </td>
                            <td className="tabular-mono px-2.5 py-2 text-right font-semibold text-primary">
                              {row.amount_vnd != null
                                ? formatVnd(row.amount_vnd)
                                : row.liable != null
                                  ? row.liable
                                    ? "Chịu TNHS"
                                    : "Không chịu TNHS"
                                  : "--"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {anchor.citations && anchor.citations.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-xs font-medium text-muted">Căn cứ Symbolic:</p>
                    <div className="flex flex-wrap gap-1.5">
                      {anchor.citations.map((c, idx) => {
                        const parsed = parseClausePathOrMention(c);
                        if (parsed) {
                          return (
                            <button
                              key={`${c}-${idx}`}
                              type="button"
                              onClick={() =>
                                openStatute({
                                  lawCode: parsed.lawCode,
                                  articleNumber: parsed.articleNumber,
                                  clauseNumber: parsed.clauseNumber,
                                })
                              }
                              className="min-h-[28px] rounded-sm border border-accent-border bg-accent-subtle px-2 py-1 text-xs font-medium text-accent hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                            >
                              {parsed.label}
                            </button>
                          );
                        }
                        return (
                          <StatusPill key={`${c}-${idx}`} tone="neutral">
                            {c}
                          </StatusPill>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <EmptyStatePanel
                title="Không kích hoạt bộ giải Toán / Độ tuổi tất định"
                description="Lượt trả lời hiện tại thuộc nhóm Lý luận / Nhận định / Hỏi đáp linh hoạt, sử dụng trực tiếp Hybrid RAG và Guardrail."
              />
            )}
          </Tabs.Content>

          <Tabs.Content value="rag" className="space-y-3 focus:outline-none">
            {corpusHits.length === 0 && curriculumHits.length === 0 ? (
              <EmptyStatePanel
                title="Chưa có dữ liệu truy xuất"
                description="Chưa ghi nhận trích đoạn điều luật hoặc giáo trình cho lượt này."
              />
            ) : (
              <>
                {corpusHits.map((hit, idx) => (
                  <div
                    key={`${hit.article_code}-${hit.clause_path ?? idx}`}
                    className="space-y-2 rounded-md border border-hairline bg-surface p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          openStatute({
                            lawCode: hit.law_code,
                            articleNumber: hit.article_number,
                            clauseNumber: hit.clause_number,
                            pointLetter: hit.point_letter,
                          })
                        }
                        className="min-h-[28px] rounded-sm border border-accent-border bg-accent-subtle px-2 py-0.5 text-left text-xs font-semibold text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        {hit.clause_path ?? hit.article_code}
                      </button>
                      <StatusPill tone={hit.status === "ACTIVE" ? "success" : "warning"}>
                        {hit.status}
                      </StatusPill>
                    </div>
                    <p className="text-xs font-semibold text-primary">{hit.title}</p>
                    <p className="line-clamp-3 text-xs leading-relaxed text-secondary">
                      {hit.snippet}
                    </p>
                    <div className="tabular-mono flex flex-wrap gap-2 text-xs text-muted">
                      <span>RRF: {formatScoreSafe(hit.rrf_score, 4)}</span>
                      <span>FTS: {formatScoreSafe(hit.fts_score, 3)}</span>
                      <span>Vec: {formatScoreSafe(hit.vector_score, 3)}</span>
                    </div>
                  </div>
                ))}

                {curriculumHits.map((u) => (
                  <div
                    key={u.id}
                    className="space-y-1.5 rounded-md border border-hairline bg-surface p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="tabular-mono text-xs font-semibold text-secondary">
                        {u.unit_code}
                      </span>
                      <StatusPill tone="neutral">Chương {u.chapter_number}</StatusPill>
                    </div>
                    <p className="text-xs font-semibold text-primary">{u.section_title}</p>
                    <p className="line-clamp-2 text-xs text-muted">{u.content}</p>
                  </div>
                ))}
              </>
            )}
          </Tabs.Content>

          <Tabs.Content value="audit" className="space-y-3 focus:outline-none">
            {audit && (
              <div className="space-y-3 rounded-md border border-hairline bg-surface p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <StatusPill tone={audit.severe_violation ? "danger" : "success"}>
                    {audit.severe_violation ? "Phát hiện vi phạm" : "Guardrail ĐẠT"}
                  </StatusPill>
                  <span className="tabular-mono text-xs font-medium text-muted">
                    {formatLatencyMs(audit.latency_ms)}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded-sm border border-hairline bg-canvas p-2">
                    <span className="block text-muted">Độ chính xác trích dẫn</span>
                    <span className="tabular-mono font-semibold text-primary">
                      {formatScoreSafe(audit.precision * 100, 1)}%
                    </span>
                  </div>
                  <div className="rounded-sm border border-hairline bg-canvas p-2">
                    <span className="block text-muted">Hợp lệ / Hết hiệu lực</span>
                    <span className="tabular-mono font-semibold text-primary">
                      {audit.verified_active_count} / {audit.warn_superseded_count}
                    </span>
                  </div>
                </div>

                {(audit.citations ?? []).length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-xs font-semibold text-secondary">
                      Danh mục trích dẫn đã kiểm toán:
                    </p>
                    {(audit.citations ?? []).map((cit, idx) => (
                      <div
                        key={`${cit.raw_mention}-${idx}`}
                        className="flex items-start justify-between gap-2 rounded-sm border border-hairline bg-canvas p-2 text-xs"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-medium text-primary">{cit.raw_mention}</p>
                          <p className="break-words text-muted">{cit.detail}</p>
                        </div>
                        {cit.law_code && cit.article_number ? (
                          <button
                            type="button"
                            onClick={() =>
                              openStatute({
                                lawCode: cit.law_code as string,
                                articleNumber: cit.article_number as number,
                                clauseNumber: cit.clause_number,
                                pointLetter: cit.point_letter,
                              })
                            }
                            className="min-h-[28px] shrink-0 rounded-sm border border-accent-border bg-accent-subtle px-2 py-0.5 font-medium text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                          >
                            Tra cứu
                          </button>
                        ) : (
                          <StatusPill tone="neutral">{cit.status}</StatusPill>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {telemetry && (
              <div className="space-y-2 rounded-md border border-hairline bg-surface p-3.5">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-primary">
                  <Activity className="h-3.5 w-3.5 text-accent" strokeWidth={1.5} aria-hidden="true" />
                  <span>Telemetry Thực tế (Zero-Sycophancy)</span>
                </div>
                <dl className="grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded-sm border border-hairline bg-canvas p-2">
                    <dt className="text-muted">Raw LLM Used</dt>
                    <dd className="tabular-mono font-semibold text-primary">
                      {telemetry.raw_llm_used ? "true (Cloud/Local LLM)" : "false (Deterministic)"}
                    </dd>
                  </div>
                  <div className="rounded-sm border border-hairline bg-canvas p-2">
                    <dt className="text-muted">Provider / Model</dt>
                    <dd className="tabular-mono truncate font-semibold text-primary">
                      {telemetry.provider ?? "offline"} / {telemetry.model ?? "--"}
                    </dd>
                  </div>
                  <div className="rounded-sm border border-hairline bg-canvas p-2">
                    <dt className="text-muted">TTFT / Tổng thời gian</dt>
                    <dd className="tabular-mono font-semibold text-primary">
                      {telemetry.ttft_ms != null ? formatLatencyMs(telemetry.ttft_ms) : "--"} /{" "}
                      {formatLatencyMs(telemetry.total_ms)}
                    </dd>
                  </div>
                  <div className="rounded-sm border border-hairline bg-canvas p-2">
                    <dt className="text-muted">Guardrail Latency</dt>
                    <dd className="tabular-mono font-semibold text-primary">
                      {formatLatencyMs(telemetry.guardrail_ms ?? audit?.latency_ms ?? 0)}
                    </dd>
                  </div>
                </dl>
              </div>
            )}
          </Tabs.Content>
        </div>
      </Tabs.Root>
    </div>
  );
}
