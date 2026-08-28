import * as Tabs from "@radix-ui/react-tabs";
import { AlertTriangle, BookOpen, Filter, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  corpusApi,
  type CorpusSearchHit,
  type DocumentStatus,
  type LegalArticleSummary,
  type LegalDocumentSummary,
} from "../api/endpoints";
import {
  Button,
  EmptyStatePanel,
  ErrorStatePanel,
  RadixSelectField,
  SkeletonBlock,
  StatusPill,
} from "../components/ui/Primitives";
import { useStatuteDrawer } from "../contexts/StatuteDrawerContext";
import { formatDateVi, formatScoreSafe } from "../lib/format";

const STATUS_FILTER_OPTIONS = [
  { value: "ALL", label: "Mọi trạng thái hiệu lực" },
  { value: "ACTIVE", label: "Đang hiệu lực (ACTIVE)" },
  { value: "SUPERSEDED", label: "Đã thay thế (SUPERSEDED)" },
  { value: "REPEALED", label: "Đã bãi bỏ (REPEALED)" },
];

function docTone(status: string): "success" | "warning" | "danger" {
  if (status === "ACTIVE") {
    return "success";
  }
  if (status === "SUPERSEDED") {
    return "warning";
  }
  return "danger";
}

export function CorpusExplorerPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { openStatute } = useStatuteDrawer();

  const initialQueryParam = searchParams.get("q") ?? "";
  const initialCodeParam = (searchParams.get("code") ?? "").trim().toUpperCase() || "ALL";

  const [activeTab, setActiveTab] = useState<"browse" | "search">(
    initialQueryParam ? "search" : "browse"
  );

  const [documents, setDocuments] = useState<LegalDocumentSummary[]>([]);
  const [docsLoading, setDocsLoading] = useState(true);
  const [docsError, setDocsError] = useState<string | null>(null);

  const [selectedLawCode, setSelectedLawCode] = useState<string>(initialCodeParam || "ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [articleKeyword, setArticleKeyword] = useState<string>("");
  const [articles, setArticles] = useState<LegalArticleSummary[]>([]);
  const [articlesTotal, setArticlesTotal] = useState<number>(0);
  const [articlesOffset, setArticlesOffset] = useState<number>(0);
  const [articlesLoading, setArticlesLoading] = useState<boolean>(true);
  const [articlesError, setArticlesError] = useState<string | null>(null);

  const [hybridQuery, setHybridQuery] = useState<string>(
    initialQueryParam || "chia di sản thừa kế theo pháp luật hàng thừa kế thứ nhất"
  );
  const [asOfDate, setAsOfDate] = useState<string>("");
  const [includeSuperseded, setIncludeSuperseded] = useState<boolean>(true);
  const [searchHits, setSearchHits] = useState<CorpusSearchHit[]>([]);
  const [embeddingBackend, setEmbeddingBackend] = useState<string>("");
  const [searchLoading, setSearchLoading] = useState<boolean>(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState<boolean>(false);

  const openedDeepLinkRef = useRef<string>("");

  const loadDocuments = useCallback(async () => {
    setDocsLoading(true);
    setDocsError(null);
    try {
      const list = await corpusApi.listDocuments();
      setDocuments(list);
    } catch (err) {
      setDocsError(
        err instanceof Error ? err.message : "Không thể tải danh mục văn bản quy phạm pháp luật."
      );
    } finally {
      setDocsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  const loadArticles = useCallback(
    async (offsetVal: number) => {
      setArticlesLoading(true);
      setArticlesError(null);
      try {
        const res = await corpusApi.listArticles({
          law_code: selectedLawCode === "ALL" ? null : selectedLawCode,
          status:
            statusFilter === "ALL" ? null : (statusFilter as DocumentStatus),
          q: articleKeyword.trim() || null,
          limit: 20,
          offset: offsetVal,
        });
        setArticles(res.items);
        setArticlesTotal(res.total);
        setArticlesOffset(offsetVal);
      } catch (err) {
        setArticlesError(
          err instanceof Error ? err.message : "Không thể tải danh sách điều luật."
        );
      } finally {
        setArticlesLoading(false);
      }
    },
    [articleKeyword, selectedLawCode, statusFilter]
  );

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadArticles(0);
    }, 150);
    return () => window.clearTimeout(timer);
  }, [loadArticles]);

  const executeHybridSearch = useCallback(
    async (queryOverride?: string) => {
      const q = (queryOverride ?? hybridQuery).trim();
      if (q.length < 2) {
        setSearchError("Từ khóa tìm kiếm phải có ít nhất 2 ký tự.");
        return;
      }
      setSearchLoading(true);
      setSearchError(null);
      setHasSearched(true);
      try {
        const res = await corpusApi.search({
          query: q,
          top_k: 10,
          law_code: selectedLawCode === "ALL" ? null : selectedLawCode,
          include_superseded: includeSuperseded,
          as_of_date: asOfDate || null,
        });
        setSearchHits(res.hits);
        setEmbeddingBackend(res.embedding_backend);
      } catch (err) {
        setSearchError(
          err instanceof Error ? err.message : "Tìm kiếm lai Hybrid RRF thất bại."
        );
      } finally {
        setSearchLoading(false);
      }
    },
    [asOfDate, hybridQuery, includeSuperseded, selectedLawCode]
  );

  useEffect(() => {
    const codeParam = searchParams.get("code");
    const artParam = searchParams.get("article");
    const clauseParam = searchParams.get("clause");
    const qParam = searchParams.get("q");

    if (codeParam && codeParam !== selectedLawCode) {
      setSelectedLawCode(codeParam.toUpperCase());
    }

    if (codeParam && artParam) {
      const artNum = Number.parseInt(artParam, 10);
      const clauseNum = clauseParam ? Number.parseInt(clauseParam, 10) : null;
      const key = `${codeParam.toUpperCase()}:${artNum}:${clauseNum ?? 0}`;
      if (Number.isFinite(artNum) && artNum >= 1 && openedDeepLinkRef.current !== key) {
        openedDeepLinkRef.current = key;
        openStatute({
          lawCode: codeParam.toUpperCase(),
          articleNumber: artNum,
          clauseNumber: Number.isFinite(clauseNum as number) ? clauseNum : null,
        });
      }
    }

    if (qParam && qParam.trim().length >= 2) {
      setActiveTab("search");
      setHybridQuery(qParam);
      void executeHybridSearch(qParam);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const lawSelectOptions = useMemo(
    () => [
      { value: "ALL", label: `Tất cả văn bản (${documents.length})` },
      ...documents.map((d) => ({
        value: d.code,
        label: `${d.code} - ${d.title}`,
      })),
    ],
    [documents]
  );

  const selectedDocSummary = useMemo(
    () => documents.find((d) => d.code === selectedLawCode) ?? null,
    [documents, selectedLawCode]
  );

  const handleSelectDocFromRail = (code: string) => {
    setSelectedLawCode(code);
    const next = new URLSearchParams(searchParams);
    if (code === "ALL") {
      next.delete("code");
    } else {
      next.set("code", code);
    }
    next.delete("article");
    next.delete("clause");
    setSearchParams(next, { replace: true });
  };

  const handleHybridFormSubmit = (e: FormEvent) => {
    e.preventDefault();
    void executeHybridSearch();
  };

  return (
    <div className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-hairline pb-4">
        <div>
          <p className="tabular-mono text-xs font-semibold uppercase tracking-wider text-accent">
            PostgreSQL pgvector + tsvector RRF
          </p>
          <h1 className="mt-1 text-xl font-semibold text-primary">
            Kho Luật Pháp điển 2025-2026 (Điều - Khoản - Điểm)
          </h1>
          <p className="mt-1 text-xs text-muted">
            Đối chiếu hiệu lực thời gian thực tế, gắn cờ cảnh báo rõ ràng cho văn bản đã hết hiệu
            lực (Nghị định 144/2021, Luật VBQPPL 2015, Luật Đất đai 2013).
          </p>
        </div>

        <div className="w-full sm:w-auto">
          <RadixSelectField
            value={selectedLawCode}
            onValueChange={handleSelectDocFromRail}
            options={lawSelectOptions}
            ariaLabel="Lọc theo văn bản quy phạm pháp luật"
            className="w-full sm:min-w-[280px]"
          />
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        <section
          aria-label="Danh mục văn bản pháp luật"
          className="space-y-3 lg:col-span-4 xl:col-span-3"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">
              Danh mục Văn bản ({documents.length})
            </h2>
            {selectedLawCode !== "ALL" && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => handleSelectDocFromRail("ALL")}
              >
                Bỏ lọc
              </Button>
            )}
          </div>

          {docsLoading && <SkeletonBlock lines={6} label="Đang tải danh mục văn bản luật" />}

          {!docsLoading && docsError && (
            <ErrorStatePanel
              title="Lỗi tải danh mục luật"
              message={docsError}
              onRetry={() => void loadDocuments()}
            />
          )}

          {!docsLoading && !docsError && documents.length === 0 && (
            <EmptyStatePanel
              title="Kho luật chưa có văn bản"
              description="Chưa có văn bản pháp luật nào được nạp vào cơ sở dữ liệu."
            />
          )}

          {!docsLoading && !docsError && documents.length > 0 && (
            <div className="max-h-[680px] space-y-2 overflow-y-auto pr-1">
              {documents.map((doc) => {
                const isSelected = doc.code === selectedLawCode;
                return (
                  <button
                    key={doc.id}
                    type="button"
                    data-testid={`corpus-doc-${doc.code}`}
                    onClick={() => handleSelectDocFromRail(doc.code)}
                    className={`block w-full rounded-md border p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      isSelected
                        ? "border-accent-border bg-accent-subtle"
                        : "border-hairline bg-surface hover:bg-subtle"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="tabular-mono text-xs font-semibold text-accent">
                        {doc.code}
                      </span>
                      <StatusPill tone={docTone(doc.status)}>{doc.status}</StatusPill>
                    </div>
                    <p className="mt-1 line-clamp-2 text-xs font-semibold text-primary">
                      {doc.title}
                    </p>
                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-xs text-muted">
                      <span className="truncate">{doc.official_number}</span>
                      <span className="tabular-mono">{doc.article_count} điều</span>
                    </div>
                    {doc.status !== "ACTIVE" && doc.superseded_by_code && (
                      <p className="mt-1.5 rounded-sm border border-warning-border bg-warning-bg px-2 py-1 text-xs font-medium text-warning">
                        Thay thế bởi: {doc.superseded_by_code}
                      </p>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="min-w-0 lg:col-span-8 xl:col-span-9">
          {selectedDocSummary && selectedDocSummary.status !== "ACTIVE" && (
            <div
              data-testid="corpus-superseded-banner"
              className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-warning-border bg-warning-bg p-4"
            >
              <div className="flex items-start gap-2.5">
                <AlertTriangle
                  className="mt-0.5 h-5 w-5 shrink-0 text-warning"
                  strokeWidth={1.5}
                  aria-hidden="true"
                />
                <div className="space-y-0.5">
                  <p className="text-xs font-semibold text-warning">
                    Văn bản hết hiệu lực ({selectedDocSummary.status})
                  </p>
                  <p className="text-xs text-primary">
                    {selectedDocSummary.title} ({selectedDocSummary.official_number}) đã hết hiệu
                    lực
                    {selectedDocSummary.effective_to
                      ? ` từ sau ngày ${formatDateVi(selectedDocSummary.effective_to)}`
                      : ""}
                    {selectedDocSummary.superseded_by_code
                      ? ` và được thay thế bởi ${selectedDocSummary.superseded_by_code}.`
                      : "."}
                  </p>
                </div>
              </div>
              {selectedDocSummary.superseded_by_code && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    handleSelectDocFromRail(selectedDocSummary.superseded_by_code as string)
                  }
                >
                  Chuyển sang {selectedDocSummary.superseded_by_code}
                </Button>
              )}
            </div>
          )}

          <Tabs.Root
            value={activeTab}
            onValueChange={(v) => setActiveTab(v as "browse" | "search")}
            className="space-y-4"
          >
            <Tabs.List
              aria-label="Chế độ tra cứu Kho Luật"
              className="inline-flex gap-1 rounded-md border border-hairline bg-rail p-1"
            >
              <Tabs.Trigger
                value="browse"
                data-testid="corpus-tab-browse"
                className="inline-flex min-h-[34px] items-center gap-1.5 rounded-sm px-3.5 py-1.5 text-xs font-medium text-secondary data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <BookOpen className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                <span>Duyệt Điều luật Phân cấp ({articlesTotal})</span>
              </Tabs.Trigger>
              <Tabs.Trigger
                value="search"
                data-testid="corpus-tab-search"
                className="inline-flex min-h-[34px] items-center gap-1.5 rounded-sm px-3.5 py-1.5 text-xs font-medium text-secondary data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <Search className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                <span>Tìm kiếm Lai Hybrid RRF</span>
              </Tabs.Trigger>
            </Tabs.List>

            <Tabs.Content value="browse" className="space-y-4 focus:outline-none">
              <div className="flex flex-wrap items-center gap-3 rounded-md border border-hairline bg-surface p-3.5">
                <div className="min-w-[200px] flex-1">
                  <label htmlFor="corpus-article-filter" className="sr-only">
                    Lọc theo tiêu đề hoặc số điều
                  </label>
                  <input
                    id="corpus-article-filter"
                    type="search"
                    value={articleKeyword}
                    onChange={(e) => setArticleKeyword(e.target.value)}
                    placeholder="Lọc theo từ khóa hoặc tiêu đề điều luật..."
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                  />
                </div>
                <div className="flex items-center gap-2">
                  <Filter className="h-4 w-4 text-muted" strokeWidth={1.5} aria-hidden="true" />
                  <RadixSelectField
                    value={statusFilter}
                    onValueChange={setStatusFilter}
                    options={STATUS_FILTER_OPTIONS}
                    ariaLabel="Lọc trạng thái hiệu lực điều luật"
                  />
                </div>
              </div>

              {articlesLoading && (
                <SkeletonBlock lines={5} label="Đang tải danh sách điều luật" />
              )}

              {!articlesLoading && articlesError && (
                <ErrorStatePanel
                  title="Không thể tải danh sách điều luật"
                  message={articlesError}
                  onRetry={() => void loadArticles(articlesOffset)}
                />
              )}

              {!articlesLoading && !articlesError && articles.length === 0 && (
                <EmptyStatePanel
                  title="Không có điều luật khớp bộ lọc"
                  description="Thử xóa từ khóa lọc hoặc chọn Tất cả văn bản để xem đầy đủ 263 điều luật."
                  actionLabel="Đặt lại bộ lọc"
                  onAction={() => {
                    setArticleKeyword("");
                    setStatusFilter("ALL");
                    handleSelectDocFromRail("ALL");
                  }}
                />
              )}

              {!articlesLoading && !articlesError && articles.length > 0 && (
                <div className="space-y-3">
                  {articles.map((art) => (
                    <article
                      key={art.id}
                      data-testid={`article-card-${art.article_code}`}
                      className="rounded-md border border-hairline bg-surface p-4 shadow-sm"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="tabular-mono text-xs font-semibold text-accent">
                              {art.article_code}
                            </span>
                            <StatusPill tone={docTone(art.status)}>{art.status}</StatusPill>
                            {art.superseded_by_code && (
                              <StatusPill tone="warning">
                                Thay thế bởi {art.superseded_by_code}
                              </StatusPill>
                            )}
                          </div>
                          <h3 className="mt-1.5 text-sm font-semibold text-primary">
                            Điều {art.article_number}. {art.title}
                          </h3>
                          <p className="mt-0.5 text-xs text-muted">{art.law_title}</p>
                        </div>

                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            openStatute({
                              lawCode: art.law_code,
                              articleNumber: art.article_number,
                            })
                          }
                        >
                          Xem Khoản / Điểm
                        </Button>
                      </div>

                      <p className="legal-prose mt-3 line-clamp-3 text-sm text-secondary">
                        {art.full_text}
                      </p>
                    </article>
                  ))}

                  <div className="flex items-center justify-between rounded-md border border-hairline bg-rail px-4 py-2.5 text-xs text-muted">
                    <span className="tabular-mono">
                      Hiển thị {articlesOffset + 1} -{" "}
                      {Math.min(articlesOffset + articles.length, articlesTotal)} /{" "}
                      {articlesTotal} điều
                    </span>
                    <div className="flex gap-2">
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={articlesOffset === 0}
                        onClick={() => void loadArticles(Math.max(0, articlesOffset - 20))}
                      >
                        Trang trước
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={articlesOffset + 20 >= articlesTotal}
                        onClick={() => void loadArticles(articlesOffset + 20)}
                      >
                        Trang tiếp
                      </Button>
                    </div>
                  </div>
                </div>
              )}
            </Tabs.Content>

            <Tabs.Content value="search" className="space-y-4 focus:outline-none">
              <form
                onSubmit={handleHybridFormSubmit}
                className="space-y-3 rounded-md border border-hairline bg-surface p-4"
              >
                <div className="flex flex-col gap-2 sm:flex-row">
                  <div className="min-w-0 flex-1">
                    <label htmlFor="corpus-hybrid-query" className="sr-only">
                      Nhập câu truy vấn tìm kiếm lai Kho Luật
                    </label>
                    <input
                      id="corpus-hybrid-query"
                      data-testid="corpus-hybrid-input"
                      type="search"
                      value={hybridQuery}
                      onChange={(e) => setHybridQuery(e.target.value)}
                      placeholder="Ví dụ: Điều 644 người thừa kế không phụ thuộc nội dung di chúc..."
                      className="min-h-[38px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                    />
                  </div>
                  <Button
                    type="submit"
                    variant="primary"
                    size="md"
                    disabled={searchLoading}
                    data-testid="corpus-hybrid-submit"
                  >
                    <Search className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                    <span>{searchLoading ? "Đang tìm..." : "Tìm kiếm Hybrid"}</span>
                  </Button>
                </div>

                <div className="flex flex-wrap items-center gap-4 text-xs">
                  <div className="flex items-center gap-2">
                    <label htmlFor="corpus-as-of-date" className="font-medium text-secondary">
                      Ngày hiệu lực đối chiếu (as_of_date):
                    </label>
                    <input
                      id="corpus-as-of-date"
                      type="date"
                      value={asOfDate}
                      onChange={(e) => setAsOfDate(e.target.value)}
                      className="min-h-[32px] rounded-sm border border-hairline bg-canvas px-2.5 py-1 text-xs text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                    />
                  </div>

                  <label className="inline-flex min-h-[32px] cursor-pointer items-center gap-2 font-medium text-secondary">
                    <input
                      type="checkbox"
                      checked={includeSuperseded}
                      onChange={(e) => setIncludeSuperseded(e.target.checked)}
                      className="h-4 w-4 rounded border-hairline text-accent focus:ring-accent"
                    />
                    <span>Bao gồm văn bản đã thay thế (kèm cảnh báo)</span>
                  </label>

                  {embeddingBackend && (
                    <span className="tabular-mono text-muted">
                      Backend: {embeddingBackend}
                    </span>
                  )}
                </div>
              </form>

              {searchLoading && (
                <SkeletonBlock lines={5} label="Đang thực thi tìm kiếm lai tsvector + pgvector" />
              )}

              {!searchLoading && searchError && (
                <ErrorStatePanel
                  title="Lỗi tìm kiếm Kho Luật"
                  message={searchError}
                  onRetry={() => void executeHybridSearch()}
                />
              )}

              {!searchLoading && !searchError && !hasSearched && (
                <EmptyStatePanel
                  title="Nhập truy vấn để kích hoạt Hybrid RRF Search"
                  description="Kết hợp đối sánh chính xác mã điều khoản, PostgreSQL FTS tsvector và pgvector HNSW."
                  actionLabel="Chạy truy vấn mẫu"
                  onAction={() => void executeHybridSearch()}
                />
              )}

              {!searchLoading && !searchError && hasSearched && searchHits.length === 0 && (
                <EmptyStatePanel
                  title="Không tìm thấy điều khoản phù hợp"
                  description="Thử mở rộng từ khóa, xóa giới hạn ngày hiệu lực hoặc bật tùy chọn bao gồm văn bản đã thay thế."
                  actionLabel="Bật văn bản đã thay thế & Thử lại"
                  onAction={() => {
                    setIncludeSuperseded(true);
                    void executeHybridSearch();
                  }}
                />
              )}

              {!searchLoading && !searchError && searchHits.length > 0 && (
                <div className="space-y-3" data-testid="corpus-search-results">
                  {searchHits.map((hit, idx) => (
                    <article
                      key={`${hit.article_code}-${hit.clause_path ?? idx}`}
                      className="space-y-2.5 rounded-md border border-hairline bg-surface p-4 shadow-sm"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="tabular-mono text-xs font-semibold text-accent">
                            {hit.clause_path ?? hit.article_code}
                          </span>
                          <StatusPill tone={docTone(hit.status)}>{hit.status}</StatusPill>
                          {hit.match_sources.map((src) => (
                            <StatusPill key={src} tone="neutral">
                              {src}
                            </StatusPill>
                          ))}
                        </div>

                        <div className="tabular-mono flex flex-wrap items-center gap-3 text-xs text-muted">
                          <span>RRF: {formatScoreSafe(hit.rrf_score, 4)}</span>
                          <span>FTS: {formatScoreSafe(hit.fts_score, 4)}</span>
                          <span>Vector: {formatScoreSafe(hit.vector_score, 4)}</span>
                        </div>
                      </div>

                      {hit.temporal_warning && (
                        <div className="rounded-sm border border-warning-border bg-warning-bg px-3 py-2 text-xs font-medium text-warning">
                          {hit.temporal_warning.message}
                        </div>
                      )}

                      <div>
                        <h3 className="text-sm font-semibold text-primary">
                          Điều {hit.article_number}. {hit.title}
                        </h3>
                        <p className="text-xs text-muted">{hit.law_title}</p>
                      </div>

                      <p className="legal-prose whitespace-pre-line text-sm text-secondary">
                        {hit.snippet}
                      </p>

                      <div className="pt-1">
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            openStatute({
                              lawCode: hit.law_code,
                              articleNumber: hit.article_number,
                              clauseNumber: hit.clause_number,
                              pointLetter: hit.point_letter,
                            })
                          }
                        >
                          Mở nguyên văn Điều {hit.article_number} ({hit.law_code})
                        </Button>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </Tabs.Content>
          </Tabs.Root>
        </section>
      </div>
    </div>
  );
}
