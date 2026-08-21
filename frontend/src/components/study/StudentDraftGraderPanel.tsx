import { AlertTriangle, CheckCircle2, ClipboardCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { studyApi, type StudyGradeResponse } from "../../api/endpoints";
import { useStatuteDrawer } from "../../contexts/StatuteDrawerContext";
import { formatScoreSafe } from "../../lib/format";
import { LegalMarkdown } from "../ui/LegalMarkdown";
import {
  Button,
  ErrorStatePanel,
  RadixSelectField,
  SkeletonBlock,
  StatusPill,
} from "../ui/Primitives";

const ARCHETYPE_OPTIONS = [
  { value: "AUTO", label: "Tự động nhận diện (AUTO)" },
  { value: "CIVIL_INHERIT", label: "Chia thừa kế BLDS (CIVIL_INHERIT)" },
  { value: "VPPL_ELEMENTS", label: "Cấu thành VPPL (VPPL_ELEMENTS)" },
  { value: "CRIMINAL_AGE", label: "Độ tuổi chịu TNHS (CRIMINAL_AGE)" },
  { value: "QPPL_STRUCTURE", label: "Cơ cấu Quy phạm PL (QPPL_STRUCTURE)" },
  { value: "QHPL_STRUCTURE", label: "Quan hệ Pháp luật (QHPL_STRUCTURE)" },
  { value: "TRUE_FALSE", label: "Nhận định Đúng / Sai (TRUE_FALSE)" },
];

function criterionTone(status: string): "success" | "warning" | "danger" {
  if (status === "PASS") {
    return "success";
  }
  if (status === "PARTIAL") {
    return "warning";
  }
  return "danger";
}

export function StudentDraftGraderPanel({
  sessionId,
  prefillQuestion,
  prefillArchetype,
}: {
  sessionId: string | null;
  prefillQuestion?: string;
  prefillArchetype?: string;
}) {
  const { openStatute } = useStatuteDrawer();

  const [question, setQuestion] = useState(prefillQuestion ?? "");
  const [studentDraft, setStudentDraft] = useState("");
  const [rubricHint, setRubricHint] = useState("");
  const [archetypeMode, setArchetypeMode] = useState(prefillArchetype ?? "AUTO");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<StudyGradeResponse | null>(null);

  useEffect(() => {
    if (prefillQuestion !== undefined && prefillQuestion !== "") {
      setQuestion(prefillQuestion);
    }
  }, [prefillQuestion]);

  useEffect(() => {
    if (prefillArchetype) {
      setArchetypeMode(prefillArchetype);
    }
  }, [prefillArchetype]);

  const executeGrade = async () => {
    setError(null);
    if (question.trim().length < 2) {
      setError("Vui lòng nhập nội dung đề bài hoặc câu hỏi pháp lý (tối thiểu 2 ký tự).");
      return;
    }
    if (studentDraft.trim().length < 2) {
      setError("Vui lòng nhập bài làm nháp của sinh viên để hệ thống chấm chữa.");
      return;
    }

    setLoading(true);
    try {
      const res = await studyApi.gradeDraft({
        question: question.trim(),
        student_draft: studentDraft.trim(),
        rubric_hint: rubricHint.trim() || null,
        session_id: sessionId,
        archetype_mode: archetypeMode,
        stream: false,
      });
      setResult(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể thực hiện chấm bài nháp."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void executeGrade();
  };

  const combinedAlerts = Array.from(
    new Set([
      ...(result?.citation_audit.superseded_warnings ?? []),
      ...(result?.errors_detected ?? []),
    ])
  );

  return (
    <div className="space-y-5" data-testid="student-draft-grader">
      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-primary">
              Chấm &amp; Chữa Bài làm Nháp Sinh viên theo Barem
            </h2>
            <p className="text-xs text-muted">
              Đối chiếu cấu trúc Barem, phép tính Symbolic và cảnh báo văn bản hết hiệu lực
              2025-2026 (như Nghị định 144/2021/NĐ-CP thay bởi Nghị định 282/2025/NĐ-CP).
            </p>
          </div>
          <RadixSelectField
            value={archetypeMode}
            onValueChange={setArchetypeMode}
            options={ARCHETYPE_OPTIONS}
            ariaLabel="Chọn dạng bài chấm nháp"
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="grader-question" className="block text-xs font-semibold text-primary">
            Đề bài / Tình huống pháp lý
          </label>
          <textarea
            id="grader-question"
            rows={3}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Nhập đề bài hoặc bấm chọn câu hỏi từ khung Bóc tách tệp đề thi..."
            className="block w-full rounded-md border border-hairline bg-canvas p-3 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="grader-draft" className="block text-xs font-semibold text-primary">
            Bài làm nháp của sinh viên
          </label>
          <textarea
            id="grader-draft"
            rows={5}
            value={studentDraft}
            onChange={(e) => setStudentDraft(e.target.value)}
            placeholder="Dán bài làm tự luận hoặc nhận định của bạn để hệ thống chấm điểm từng tiêu chí..."
            className="block w-full rounded-md border border-hairline bg-canvas p-3 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="grader-rubric-hint" className="block text-xs font-medium text-secondary">
            Gợi ý Barem của giảng viên (Tùy chọn)
          </label>
          <input
            id="grader-rubric-hint"
            type="text"
            value={rubricHint}
            onChange={(e) => setRubricHint(e.target.value)}
            placeholder="Ví dụ: Chú ý tách rõ Lý trí và Ý chí trong Mặt chủ quan..."
            className="block min-h-[38px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
          />
        </div>

        <div className="flex justify-end">
          <Button
            type="submit"
            variant="primary"
            size="md"
            disabled={loading}
            data-testid="submit-grade-btn"
          >
            <ClipboardCheck className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            <span>{loading ? "Đang chấm theo Barem..." : "Chấm bài & Kiểm toán Luật"}</span>
          </Button>
        </div>
      </form>

      {loading && <SkeletonBlock lines={5} label="Đang chấm bài nháp của sinh viên" />}

      {!loading && error && (
        <ErrorStatePanel
          title="Chấm bài chưa thành công"
          message={error}
          onRetry={() => void executeGrade()}
        />
      )}

      {!loading && result && (
        <div
          data-testid="grade-result-panel"
          className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
        >
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline pb-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <StatusPill tone="accent">{result.archetype_mode}</StatusPill>
                <span className="tabular-mono text-xs text-muted">
                  Mã bài chấm: {result.submission_id.slice(0, 8)}
                </span>
              </div>
              <h2 className="text-base font-semibold text-primary">
                Kết quả Chấm điểm Chi tiết theo Thang Barem
              </h2>
            </div>

            <div className="rounded-md border border-accent-border bg-accent-subtle px-4 py-2 text-right">
              <span className="block text-xs font-medium text-accent">Tổng điểm đạt được</span>
              <span
                data-testid="grade-total-score"
                className="tabular-mono text-xl font-bold text-accent"
              >
                {formatScoreSafe(result.total_score, 2)} / {formatScoreSafe(result.max_score ?? 10, 1)}
              </span>
            </div>
          </div>

          {combinedAlerts.length > 0 && (
            <div
              data-testid="grade-errors-warnings"
              className="space-y-2 rounded-md border border-warning-border bg-warning-bg p-4"
            >
              <div className="flex items-center gap-2 text-xs font-semibold text-warning">
                <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                <span>Cảnh báo Sai sót Pháp lý &amp; Hiệu lực Văn bản (2025-2026)</span>
              </div>
              <ul className="list-inside list-disc space-y-1 text-xs leading-relaxed text-primary">
                {combinedAlerts.map((alertItem, idx) => (
                  <li key={`alert-${idx}`} className="break-words">
                    {alertItem}
                  </li>
                ))}
              </ul>
              {(result.citation_audit.citations ?? []).length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {(result.citation_audit.citations ?? [])
                    .filter((c) => c.law_code && c.article_number)
                    .map((c, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() =>
                          openStatute({
                            lawCode: c.law_code as string,
                            articleNumber: c.article_number as number,
                            clauseNumber: c.clause_number,
                          })
                        }
                        className="min-h-[28px] rounded-sm border border-accent-border bg-surface px-2.5 py-1 text-xs font-medium text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        Đối chiếu {c.law_code} Điều {c.article_number}
                        {c.superseded_by_code ? ` -> ${c.superseded_by_code}` : ""}
                      </button>
                    ))}
                </div>
              )}
            </div>
          )}

          <div className="overflow-x-auto rounded-md border border-hairline">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-rail text-muted">
                <tr>
                  <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                    Tiêu chí Barem
                  </th>
                  <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                    Trạng thái
                  </th>
                  <th className="border-b border-hairline px-3 py-2.5 text-right font-semibold">
                    Điểm số
                  </th>
                  <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                    Nhận xét chuyên môn
                  </th>
                </tr>
              </thead>
              <tbody>
                {result.criteria.map((crit, idx) => (
                  <tr key={idx} className="border-b border-hairline last:border-b-0">
                    <td className="px-3 py-2.5 font-medium text-primary">{crit.criterion}</td>
                    <td className="px-3 py-2.5">
                      <StatusPill tone={criterionTone(crit.status)}>{crit.status}</StatusPill>
                    </td>
                    <td className="tabular-mono px-3 py-2.5 text-right font-semibold text-primary">
                      {formatScoreSafe(crit.awarded_points, 2)} /{" "}
                      {formatScoreSafe(crit.max_points, 2)}
                    </td>
                    <td className="px-3 py-2.5 text-secondary">{crit.comment}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {(result.missing_elements ?? []).length > 0 && (
            <div className="rounded-md border border-hairline bg-rail p-3.5">
              <p className="text-xs font-semibold text-primary">Ý trọng tâm còn thiếu:</p>
              <ul className="mt-1.5 list-inside list-disc space-y-1 text-xs text-secondary">
                {(result.missing_elements ?? []).map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {(result.suggestions ?? []).length > 0 && (
            <div className="rounded-md border border-success-border bg-success-bg p-3.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-success">
                <CheckCircle2 className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Khuyến nghị cải thiện bài thi:</span>
              </div>
              <ul className="mt-1.5 list-inside list-disc space-y-1 text-xs text-primary">
                {(result.suggestions ?? []).map((s, idx) => (
                  <li key={idx}>{s}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="rounded-md border border-hairline bg-canvas p-4">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted">
              Nhận xét Tổng hợp
            </p>
            <LegalMarkdown content={result.feedback_markdown} className="text-sm" />
          </div>
        </div>
      )}
    </div>
  );
}
