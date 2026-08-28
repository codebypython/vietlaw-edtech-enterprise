import { BookOpenCheck, ExternalLink, GraduationCap, Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  corpusApi,
  curriculumApi,
  type CurriculumChapterSummary,
  type CurriculumSearchHit,
  type CurriculumUnitItem,
} from "../api/endpoints";
import {
  Button,
  EmptyStatePanel,
  ErrorStatePanel,
  SkeletonBlock,
  StatusPill,
} from "../components/ui/Primitives";
import { useStatuteDrawer } from "../contexts/StatuteDrawerContext";
import { extractStatuteReferencesFromText } from "../lib/citations";
import { formatScoreSafe } from "../lib/format";

function unitTypeLabel(unitType: string): { label: string; tone: "accent" | "success" | "neutral" } {
  if (unitType === "barem") {
    return { label: "KHUNG BAREM CHẤM THI", tone: "accent" };
  }
  if (unitType === "theory") {
    return { label: "LÝ LUẬN TRỌNG TÂM", tone: "success" };
  }
  return { label: "GIÁO TRÌNH ĐẠI CƯƠNG", tone: "neutral" };
}

export function CurriculumHubPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { openStatute } = useStatuteDrawer();

  const [chapters, setChapters] = useState<CurriculumChapterSummary[]>([]);
  const [totalUnits, setTotalUnits] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [seededArticleMap, setSeededArticleMap] = useState<
    Map<string, Set<number>>
  >(() => new Map());

  const [searchInput, setSearchInput] = useState("");
  const [searchHits, setSearchHits] = useState<CurriculumSearchHit[] | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const chapterParamRaw = searchParams.get("chapter");
  const parsedChapterParam =
    chapterParamRaw !== null ? Number.parseInt(chapterParamRaw, 10) : Number.NaN;

  const loadCurriculumAndIndex = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await curriculumApi.listChapters();
      setChapters(res.chapters ?? []);
      setTotalUnits(res.total_units ?? 0);

      // Build exact seeded (lawCode -> articleNumber) map across all pages so statute pills never trigger 404
      const map = new Map<string, Set<number>>();
      let offset = 0;
      const pageSize = 100;
      while (offset < 5000) {
        const page = await corpusApi.listArticles({ limit: pageSize, offset });
        for (const item of page.items) {
          let set = map.get(item.law_code);
          if (!set) {
            set = new Set<number>();
            map.set(item.law_code, set);
          }
          set.add(item.article_number);
        }
        offset += page.items.length;
        if (page.items.length === 0 || offset >= page.total) {
          break;
        }
      }
      setSeededArticleMap(map);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể tải dữ liệu giáo trình Pháp luật Đại cương."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCurriculumAndIndex();
  }, [loadCurriculumAndIndex]);

  const activeChapterNumber = useMemo<number | null>(() => {
    if (chapters.length === 0) {
      return null;
    }
    if (
      Number.isFinite(parsedChapterParam) &&
      chapters.some((c) => c.chapter_number === parsedChapterParam)
    ) {
      return parsedChapterParam;
    }
    const ch1 = chapters.find((c) => c.chapter_number === 1);
    return ch1 ? ch1.chapter_number : chapters[0].chapter_number;
  }, [chapters, parsedChapterParam]);

  const activeChapter = useMemo(
    () => chapters.find((c) => c.chapter_number === activeChapterNumber) ?? null,
    [activeChapterNumber, chapters]
  );

  const handleSelectChapter = (chapterNum: number) => {
    setSearchHits(null);
    setSearchError(null);
    setSearchParams({ chapter: String(chapterNum) }, { replace: true });
  };

  const handleSearchSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const q = searchInput.trim();
    if (!q) {
      setSearchHits(null);
      setSearchError(null);
      return;
    }
    if (q.length < 2) {
      setSearchHits(null);
      setSearchError("Từ khóa tìm kiếm cần có tối thiểu 2 ký tự.");
      return;
    }
    setSearchLoading(true);
    setSearchError(null);
    try {
      const res = await curriculumApi.search({
        query: q,
        top_k: 12,
      });
      setSearchHits(res.hits ?? []);
    } catch (err) {
      setSearchError(
        err instanceof Error ? err.message : "Tìm kiếm học liệu giáo trình thất bại."
      );
    } finally {
      setSearchLoading(false);
    }
  };

  const renderUnitCard = (unit: CurriculumUnitItem, rankScore?: number) => {
    const badge = unitTypeLabel(unit.unit_type);
    const basisList = Array.isArray(unit.legal_basis) ? unit.legal_basis : [];
    const verifiedRefs =
      seededArticleMap.size > 0
        ? extractStatuteReferencesFromText(
            `${unit.content}\n${basisList.join("; ")}`,
            seededArticleMap
          )
        : [];

    return (
      <article
        key={unit.id}
        data-testid={`curriculum-unit-${unit.unit_code}`}
        className="space-y-3 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill tone={badge.tone}>{badge.label}</StatusPill>
            <span className="tabular-mono text-xs font-medium text-muted">
              {unit.unit_code}
            </span>
          </div>
          {rankScore != null && (
            <span className="tabular-mono text-xs text-muted">
              Điểm khớp: {formatScoreSafe(rankScore, 3)}
            </span>
          )}
        </div>

        <h3 className="text-base font-semibold text-primary">{unit.section_title}</h3>

        <div className="legal-prose whitespace-pre-line text-sm text-secondary">
          {unit.content}
        </div>

        {(verifiedRefs.length > 0 || basisList.length > 0) && (
          <div className="space-y-2.5 border-t border-hairline pt-3">
            {verifiedRefs.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-xs font-semibold text-primary">
                  Điều luật liên quan trong Kho Luật 2026 (Mở trực tiếp):
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {verifiedRefs.slice(0, 10).map((ref, idx) => (
                    <button
                      key={`${ref.lawCode}-${ref.articleNumber}-${ref.clauseNumber ?? 0}-${idx}`}
                      type="button"
                      data-testid="curriculum-statute-btn"
                      onClick={() =>
                        openStatute({
                          lawCode: ref.lawCode,
                          articleNumber: ref.articleNumber,
                          clauseNumber: ref.clauseNumber,
                        })
                      }
                      className="inline-flex min-h-[30px] items-center gap-1 rounded-sm border border-accent-border bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <BookOpenCheck
                        className="h-3.5 w-3.5"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                      <span>{ref.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {basisList.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-xs font-medium text-muted">
                  Chủ đề &amp; Căn cứ học liệu (Tra cứu Kho Luật):
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {basisList.map((tag, idx) => (
                    <button
                      key={`${tag}-${idx}`}
                      type="button"
                      onClick={() => navigate(`/corpus?q=${encodeURIComponent(tag)}`)}
                      className="inline-flex min-h-[28px] items-center gap-1 rounded-sm border border-hairline bg-rail px-2.5 py-1 text-xs text-secondary transition-colors hover:border-accent-border hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <span>{tag}</span>
                      <ExternalLink
                        className="h-3 w-3 shrink-0"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </article>
    );
  };

  const baremUnits = useMemo(
    () => (activeChapter?.units ?? []).filter((u) => u.unit_type === "barem"),
    [activeChapter]
  );
  const theoryAndTextbookUnits = useMemo(
    () => (activeChapter?.units ?? []).filter((u) => u.unit_type !== "barem"),
    [activeChapter]
  );

  return (
    <div className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-hairline pb-4">
        <div>
          <p className="tabular-mono text-xs font-semibold uppercase tracking-wider text-accent">
            Học liệu Chuẩn hóa ({totalUnits} đơn vị kiến thức)
          </p>
          <h1 className="mt-1 text-xl font-semibold text-primary">
            Giáo trình Pháp luật Đại cương &amp; Khung Barem Chấm thi
          </h1>
          <p className="mt-1 text-xs text-muted">
            Hệ thống hóa toàn bộ các chương lý luận Nhà nước - Pháp luật, Hiến pháp, Hành chính,
            Dân sự, Hình sự, Lao động và Phòng chống tham nhũng.
          </p>
        </div>

        <form onSubmit={(e) => void handleSearchSubmit(e)} className="flex w-full gap-2 sm:w-auto">
          <label htmlFor="curriculum-search-input" className="sr-only">
            Tìm kiếm trong giáo trình Pháp luật Đại cương
          </label>
          <input
            id="curriculum-search-input"
            type="search"
            value={searchInput}
            onChange={(e) => {
              setSearchInput(e.target.value);
              if (!e.target.value.trim()) {
                setSearchHits(null);
              }
            }}
            placeholder="Tìm khái niệm, cấu thành VPPL, lỗi..."
            className="min-h-[38px] flex-1 rounded-md border border-hairline bg-surface px-3 py-1.5 text-xs text-primary sm:w-72 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
          />
          <Button type="submit" variant="primary" size="md" disabled={searchLoading}>
            <Search className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            <span>Tìm kiếm</span>
          </Button>
        </form>
      </div>

      {loading && <SkeletonBlock lines={7} label="Đang tải toàn bộ chương mục giáo trình" />}

      {!loading && error && (
        <ErrorStatePanel
          title="Lỗi tải giáo trình"
          message={error}
          onRetry={() => void loadCurriculumAndIndex()}
        />
      )}

      {!loading && !error && chapters.length === 0 && (
        <EmptyStatePanel
          title="Chưa có dữ liệu giáo trình"
          description="Không tìm thấy chương giáo trình nào trong cơ sở dữ liệu."
        />
      )}

      {!loading && !error && chapters.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-12">
          <aside
            aria-label="Danh sách chương giáo trình"
            className="space-y-2 lg:col-span-4 xl:col-span-3"
          >
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
              Mục lục Chương ({chapters.length})
            </h2>
            {chapters.map((ch) => {
              const isSelected = searchHits === null && ch.chapter_number === activeChapterNumber;
              return (
                <button
                  key={ch.chapter_number}
                  type="button"
                  data-testid={`chapter-btn-${ch.chapter_number}`}
                  onClick={() => handleSelectChapter(ch.chapter_number)}
                  className={`block w-full rounded-md border p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                    isSelected
                      ? "border-accent-border bg-accent-subtle"
                      : "border-hairline bg-surface hover:bg-subtle"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="tabular-mono text-xs font-semibold text-accent">
                      {ch.chapter_number === 0
                        ? "Tổng quan"
                        : `Chương ${ch.chapter_number}`}
                    </span>
                    <StatusPill tone="neutral">{ch.units.length} mục</StatusPill>
                  </div>
                  <p className="mt-1 line-clamp-2 text-xs font-medium text-primary">
                    {ch.chapter_title}
                  </p>
                </button>
              );
            })}
          </aside>

          <section className="min-w-0 space-y-5 lg:col-span-8 xl:col-span-9">
            {searchLoading && (
              <SkeletonBlock lines={5} label="Đang tìm kiếm học liệu giáo trình" />
            )}

            {!searchLoading && searchError && (
              <ErrorStatePanel
                title="Không thể tìm kiếm giáo trình"
                message={searchError}
              />
            )}

            {!searchLoading && searchHits !== null && (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-primary">
                    Kết quả tìm kiếm học liệu ({searchHits.length})
                  </h2>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      setSearchHits(null);
                      setSearchInput("");
                    }}
                  >
                    Quay lại xem theo chương
                  </Button>
                </div>
                {searchHits.length === 0 ? (
                  <EmptyStatePanel
                    title="Không có mục giáo trình phù hợp"
                    description="Thử dùng từ khóa ngắn gọn hơn như 'quy phạm pháp luật', 'lỗi cố ý' hoặc 'thừa kế'."
                    actionLabel="Xóa bộ lọc tìm kiếm"
                    onAction={() => {
                      setSearchHits(null);
                      setSearchInput("");
                    }}
                  />
                ) : (
                  searchHits.map((hit) => renderUnitCard(hit, hit.rank_score))
                )}
              </div>
            )}

            {!searchLoading && searchHits === null && activeChapter && (
              <div
                data-testid={`curriculum-chapter-content-${activeChapter.chapter_number}`}
                className="space-y-6"
              >
                <div className="rounded-lg border border-hairline bg-rail p-4">
                  <div className="flex items-center gap-2 text-xs font-semibold text-accent">
                    <GraduationCap className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                    <span>
                      {activeChapter.chapter_number === 0
                        ? "Chương Tổng quan"
                        : `Chương ${activeChapter.chapter_number}`}
                    </span>
                  </div>
                  <h2 className="mt-1 text-lg font-semibold text-primary">
                    {activeChapter.chapter_title}
                  </h2>
                </div>

                {baremUnits.length > 0 && (
                  <div className="space-y-3">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">
                      Khung Barem &amp; Phương pháp Giải bài ({baremUnits.length})
                    </h2>
                    {baremUnits.map((u) => renderUnitCard(u))}
                  </div>
                )}

                {theoryAndTextbookUnits.length > 0 && (
                  <div className="space-y-3">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">
                      Nội dung Lý luận &amp; Giáo trình Chi tiết ({theoryAndTextbookUnits.length})
                    </h2>
                    {theoryAndTextbookUnits.map((u) => renderUnitCard(u))}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
