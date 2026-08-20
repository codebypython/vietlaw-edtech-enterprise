import * as Dialog from "@radix-ui/react-dialog";
import { AlertTriangle, ArrowRight, BookOpen, ExternalLink, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiClientError } from "../api/client";
import { corpusApi, type LegalArticleDetailResponse } from "../api/endpoints";
import { useStatuteDrawer } from "../contexts/StatuteDrawerContext";
import { formatDateVi } from "../lib/format";
import {
  Button,
  EmptyStatePanel,
  ErrorStatePanel,
  SkeletonBlock,
  StatusPill,
} from "./ui/Primitives";

function statusTone(status: string): "success" | "warning" | "danger" {
  if (status === "ACTIVE") {
    return "success";
  }
  if (status === "SUPERSEDED") {
    return "warning";
  }
  return "danger";
}

function statusLabel(status: string): string {
  if (status === "ACTIVE") {
    return "ĐANG HIỆU LỰC (ACTIVE)";
  }
  if (status === "SUPERSEDED") {
    return "HẾT HIỆU LỰC - ĐÃ THAY THẾ (SUPERSEDED)";
  }
  return "ĐÃ BÃI BỎ (REPEALED)";
}

export function StatuteDrawer() {
  const { target, closeStatute, openStatute } = useStatuteDrawer();
  const navigate = useNavigate();

  const [detail, setDetail] = useState<LegalArticleDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const highlightedClauseRef = useRef<HTMLDivElement | null>(null);

  const loadArticle = useCallback(async () => {
    if (!target) {
      return;
    }
    setLoading(true);
    setError(null);
    setNotFound(false);
    setDetail(null);

    try {
      const data = await corpusApi.lookupArticle(target.lawCode, target.articleNumber);
      setDetail(data);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 404) {
        setNotFound(true);
      } else {
        setError(
          err instanceof Error
            ? err.message
            : "Không thể tra cứu nguyên văn điều luật từ máy chủ."
        );
      }
    } finally {
      setLoading(false);
    }
  }, [target]);

  useEffect(() => {
    if (target) {
      void loadArticle();
    }
  }, [target, loadArticle]);

  useEffect(() => {
    if (detail && target?.clauseNumber != null && highlightedClauseRef.current) {
      highlightedClauseRef.current.scrollIntoView({ block: "nearest" });
    }
  }, [detail, target?.clauseNumber, target?.pointLetter]);

  const handleOpenReplacement = useCallback(
    async (replacementCode: string) => {
      try {
        const list = await corpusApi.listArticles({
          law_code: replacementCode,
          limit: 20,
        });
        const sameNum = list.items.find(
          (a) => a.article_number === detail?.article.article_number
        );
        const chosen = sameNum ?? list.items[0];
        if (chosen) {
          openStatute({
            lawCode: chosen.law_code,
            articleNumber: chosen.article_number,
          });
          return;
        }
      } catch {
        // Fallback to Corpus Explorer navigation below
      }
      closeStatute();
      navigate(`/corpus?code=${encodeURIComponent(replacementCode)}`);
    },
    [closeStatute, detail?.article.article_number, navigate, openStatute]
  );

  const isOpen = Boolean(target);
  const titleText = detail
    ? `Điều ${detail.article.article_number}. ${detail.article.title}`
    : target
      ? `Tra cứu Điều ${target.articleNumber} - ${target.lawCode}`
      : "Chi tiết Điều luật";

  return (
    <Dialog.Root open={isOpen} onOpenChange={(open) => !open && closeStatute()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay-backdrop fixed inset-0 z-40" />
        <Dialog.Content
          data-testid="statute-drawer"
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-2xl flex-col border-l border-hairline bg-surface shadow-xl focus:outline-none"
        >
          <div className="flex items-start justify-between gap-3 border-b border-hairline bg-rail px-5 py-4">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <BookOpen
                  className="h-4 w-4 shrink-0 text-accent"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <span className="tabular-mono text-xs font-semibold text-accent">
                  {detail?.article.article_code ??
                    (target ? `${target.lawCode}:D${target.articleNumber}` : "")}
                </span>
                {detail && (
                  <StatusPill tone={statusTone(detail.article.status)}>
                    {statusLabel(detail.article.status)}
                  </StatusPill>
                )}
              </div>
              <Dialog.Title className="mt-1.5 break-words text-base font-semibold text-primary">
                {titleText}
              </Dialog.Title>
              <Dialog.Description className="mt-0.5 break-words text-xs text-muted">
                {detail
                  ? `${detail.article.law_title} | Hiệu lực từ ${formatDateVi(
                      detail.article.effective_from
                    )}${
                      detail.article.effective_to
                        ? ` đến ${formatDateVi(detail.article.effective_to)}`
                        : ""
                    }`
                  : "Đối chiếu nguyên văn Điều - Khoản - Điểm từ Kho Luật Pháp điển 2025-2026."}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Đóng ngăn tra cứu điều luật">
                <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </Dialog.Close>
          </div>

          <div className="flex-1 overflow-y-auto p-5">
            {loading && <SkeletonBlock lines={6} label="Đang tải nguyên văn điều luật" />}

            {!loading && error && (
              <ErrorStatePanel
                title="Lỗi tải điều luật"
                message={error}
                onRetry={() => void loadArticle()}
              />
            )}

            {!loading && notFound && target && (
              <EmptyStatePanel
                title={`Chưa có Điều ${target.articleNumber} (${target.lawCode}) trong tập điều luật chọn lọc`}
                description="Bạn có thể chuyển sang Kho Luật để tìm kiếm lai (Hybrid RRF) trên toàn bộ điều khoản tương đương."
                actionLabel="Tìm trong Kho Luật 2026"
                onAction={() => {
                  const q = `Điều ${target.articleNumber} ${target.lawCode}`;
                  closeStatute();
                  navigate(`/corpus?q=${encodeURIComponent(q)}`);
                }}
              />
            )}

            {!loading && detail && (
              <div className="space-y-5">
                {(detail.temporal_warning || detail.article.status !== "ACTIVE") && (
                  <div
                    role="region"
                    aria-label="Cảnh báo hiệu lực pháp lý"
                    className="rounded-md border border-warning-border bg-warning-bg p-4"
                  >
                    <div className="flex items-start gap-3">
                      <AlertTriangle
                        className="mt-0.5 h-5 w-5 shrink-0 text-warning"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                      <div className="min-w-0 flex-1 space-y-2">
                        <p className="text-xs font-semibold text-warning">
                          Cảnh báo Hiệu lực Thời gian (2025-2026)
                        </p>
                        <p className="break-words text-xs leading-relaxed text-primary">
                          {detail.temporal_warning?.message ??
                            `Văn bản ${detail.article.law_code} hiện ở trạng thái ${detail.article.status}.`}
                        </p>
                        {detail.article.superseded_by_code && (
                          <div className="pt-1">
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() =>
                                void handleOpenReplacement(
                                  detail.article.superseded_by_code as string
                                )
                              }
                            >
                              <span>
                                Mở văn bản thay thế: {detail.article.superseded_by_code}
                              </span>
                              <ArrowRight
                                className="h-3.5 w-3.5"
                                strokeWidth={1.5}
                                aria-hidden="true"
                              />
                            </Button>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {detail.article.chapter_title && (
                  <div className="rounded-sm border border-hairline bg-rail px-3 py-2 text-xs font-medium text-secondary">
                    {detail.article.chapter_title}
                  </div>
                )}

                {detail.clauses.length > 0 ? (
                  <div className="space-y-3">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
                      Cấu trúc phân cấp Khoản / Điểm ({detail.clauses.length} đơn vị)
                    </h3>
                    <div className="space-y-2.5">
                      {(() => {
                        let assignedFirstHighlight = false;
                        return detail.clauses.map((cl) => {
                          const isHighlighted =
                            target?.clauseNumber != null &&
                            cl.clause_number === target.clauseNumber &&
                            (!target.pointLetter ||
                              cl.point_letter?.toLowerCase() ===
                                target.pointLetter.toLowerCase());
                          const attachRef = isHighlighted && !assignedFirstHighlight;
                          if (attachRef) {
                            assignedFirstHighlight = true;
                          }
                          const isPoint = Boolean(cl.point_letter);

                          return (
                            <div
                              key={cl.id}
                              ref={attachRef ? highlightedClauseRef : undefined}
                              data-highlighted={isHighlighted ? "true" : undefined}
                              className={`rounded-md border p-3.5 transition-colors ${
                                isPoint ? "ml-4" : ""
                              } ${
                                isHighlighted
                                  ? "border-accent-border bg-accent-subtle"
                                  : "border-hairline bg-canvas"
                              }`}
                            >
                              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                                <span className="tabular-mono text-xs font-semibold text-accent">
                                  {cl.clause_path}
                                </span>
                                <span className="text-xs font-medium text-muted">
                                  {cl.point_letter
                                    ? `Khoản ${cl.clause_number ?? ""} - Điểm ${cl.point_letter}`
                                    : cl.clause_number
                                      ? `Khoản ${cl.clause_number}`
                                      : "Nội dung điều luật"}
                                </span>
                              </div>
                              <p className="legal-prose whitespace-pre-line text-sm text-primary">
                                {cl.content}
                              </p>
                            </div>
                          );
                        });
                      })()}
                    </div>
                  </div>
                ) : (
                  <div className="rounded-md border border-hairline bg-canvas p-4">
                    <p className="legal-prose whitespace-pre-line text-sm text-primary">
                      {detail.article.full_text}
                    </p>
                  </div>
                )}

                <details className="rounded-md border border-hairline bg-rail p-3">
                  <summary className="cursor-pointer text-xs font-medium text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                    Xem toàn văn liền mạch ({detail.article.article_code})
                  </summary>
                  <p className="legal-prose mt-3 whitespace-pre-line border-t border-hairline pt-3 text-sm text-primary">
                    {detail.article.full_text}
                  </p>
                </details>
              </div>
            )}
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-hairline bg-rail px-5 py-3">
            {detail ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  const clauseSuffix =
                    target?.clauseNumber != null ? `&clause=${target.clauseNumber}` : "";
                  const url = `/corpus?code=${encodeURIComponent(
                    detail.article.law_code
                  )}&article=${detail.article.article_number}${clauseSuffix}`;
                  closeStatute();
                  navigate(url);
                }}
              >
                <ExternalLink className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                <span>Mở trong Kho Luật</span>
              </Button>
            ) : (
              <span />
            )}
            <Button variant="primary" size="sm" onClick={closeStatute}>
              Đóng
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
