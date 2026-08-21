import { FileText, Upload, X } from "lucide-react";
import { useRef, useState, type ChangeEvent, type DragEvent } from "react";
import {
  studyApi,
  type DocumentExtractResponse,
  type ExtractedQuestionItem,
} from "../../api/endpoints";
import { formatNumberSafe } from "../../lib/format";
import { Button, EmptyStatePanel, ErrorStatePanel, StatusPill } from "../ui/Primitives";

const ALLOWED_EXTENSIONS = [".pdf", ".docx", ".txt", ".md"];
const MAX_BYTES = 10 * 1024 * 1024;

export function DocumentUploadPanel({
  onSelectForSolver,
  onSelectForGrader,
  onClose,
}: {
  onSelectForSolver: (item: ExtractedQuestionItem) => void;
  onSelectForGrader: (item: ExtractedQuestionItem) => void;
  onClose?: () => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [extracted, setExtracted] = useState<DocumentExtractResponse | null>(null);
  const [dragActive, setDragActive] = useState(false);

  const processFile = async (file: File) => {
    setError(null);
    const lowerName = file.name.toLowerCase();
    const validExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!validExt) {
      setError("Định dạng tệp không hỗ trợ. Vui lòng chọn tệp .pdf, .docx, .txt hoặc .md.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("Dung lượng tệp vượt quá giới hạn 10 MB.");
      return;
    }

    setUploading(true);
    try {
      const res = await studyApi.extractDocument(file);
      setExtracted(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Không thể bóc tách nội dung tệp đề thi."
      );
    } finally {
      setUploading(false);
    }
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      void processFile(file);
    }
    e.target.value = "";
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      void processFile(file);
    }
  };

  return (
    <div
      data-testid="document-upload-panel"
      className="space-y-4 rounded-lg border border-hairline bg-surface p-4 shadow-sm"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileText className="h-4 w-4 text-accent" strokeWidth={1.5} aria-hidden="true" />
          <h2 className="text-sm font-semibold text-primary">
            Tải Tệp Đề thi &amp; Bóc tách Đa câu hỏi (.pdf, .docx, .txt, .md)
          </h2>
        </div>
        {onClose && (
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Đóng khung tải tệp">
            <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
          </Button>
        )}
      </div>

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={handleDrop}
        className={`flex flex-col items-center justify-center rounded-md border border-dashed p-5 text-center transition-colors ${
          dragActive
            ? "border-accent bg-accent-subtle"
            : "border-border-strong bg-canvas"
        }`}
      >
        <Upload className="mb-2 h-5 w-5 text-secondary" strokeWidth={1.5} aria-hidden="true" />
        <p className="text-xs font-medium text-primary">
          Kéo-thả tệp đề thi vào đây hoặc chọn tệp từ thiết bị (tối đa 10 MB)
        </p>
        <p className="mt-1 text-xs text-muted">
          Tự động chuẩn hóa lỗi OCR tiếng Việt và nhận diện dạng bài Barem cho từng câu hỏi
        </p>
        <label htmlFor="exam-file-input" className="sr-only">
          Chọn tệp đề thi định dạng pdf, docx, txt hoặc md
        </label>
        <input
          ref={inputRef}
          id="exam-file-input"
          data-testid="exam-file-input"
          type="file"
          accept=".pdf,.docx,.txt,.md"
          onChange={handleFileChange}
          className="sr-only"
        />
        <div className="mt-3">
          <Button
            variant="secondary"
            size="sm"
            disabled={uploading}
            onClick={() => inputRef.current?.click()}
          >
            {uploading ? "Đang phân tích tệp..." : "Chọn tệp đề thi"}
          </Button>
        </div>
      </div>

      {error && <ErrorStatePanel title="Lỗi tải tệp đề thi" message={error} />}

      {extracted && (
        <div className="space-y-3" data-testid="extracted-questions-list">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-hairline bg-rail px-3 py-2 text-xs">
            <span className="truncate font-semibold text-primary">{extracted.filename}</span>
            <div className="flex items-center gap-2">
              <StatusPill tone="accent">{extracted.questions_count} câu hỏi</StatusPill>
              <span className="tabular-mono text-muted">
                {formatNumberSafe(extracted.total_characters)} ký tự
              </span>
            </div>
          </div>

          {extracted.questions.length === 0 ? (
            <EmptyStatePanel
              title="Chưa bóc tách được câu hỏi riêng lẻ"
              description="Tệp không có định dạng đánh số câu hỏi rõ ràng hoặc nội dung rỗng."
            />
          ) : (
          <div className="max-h-72 space-y-2.5 overflow-y-auto pr-1">
            {extracted.questions.map((q) => (
              <div
                key={q.index}
                data-testid={`extracted-question-${q.index}`}
                className="space-y-2 rounded-md border border-hairline bg-canvas p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="tabular-mono text-xs font-semibold text-primary">
                    Câu {q.index}
                    {q.section_title ? ` - ${q.section_title}` : ""}
                  </span>
                  <StatusPill tone="neutral">{q.detected_archetype}</StatusPill>
                </div>
                <p className="break-words text-xs leading-relaxed text-secondary">
                  {q.question_text}
                </p>
                <div className="flex flex-wrap gap-2 pt-1">
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => onSelectForSolver(q)}
                    data-testid={`use-question-solver-${q.index}`}
                  >
                    Đưa vào Giải đề
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => onSelectForGrader(q)}
                    data-testid={`use-question-grader-${q.index}`}
                  >
                    Đưa vào Chấm bài nháp
                  </Button>
                </div>
              </div>
            ))}
          </div>
          )}
        </div>
      )}
    </div>
  );
}
