import {
  Activity,
  CheckCircle2,
  FilePlus2,
  GitCompareArrows,
  Plus,
  RefreshCw,
  Trash2,
  UserCog,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  adminApi,
  type DocumentIngestResponse,
  type DocumentStatus,
  type LegalDocumentSummary,
  type LLMStatusResponse,
  type UserResponse,
  type UserRole,
} from "../api/endpoints";
import {
  Button,
  ErrorStatePanel,
  RadixSelectField,
  SkeletonBlock,
  StatusPill,
} from "../components/ui/Primitives";
import { useAuth } from "../contexts/AuthContext";

const DOC_STATUS_OPTIONS: Array<{ value: DocumentStatus; label: string }> = [
  { value: "ACTIVE", label: "Đang hiệu lực (ACTIVE)" },
  { value: "SUPERSEDED", label: "Đã thay thế (SUPERSEDED)" },
  { value: "REPEALED", label: "Đã bãi bỏ (REPEALED)" },
];

const USER_ROLE_OPTIONS: Array<{ value: UserRole; label: string }> = [
  { value: "LECTURER", label: "Giảng viên (LECTURER)" },
  { value: "ADMIN", label: "Quản trị viên (ADMIN)" },
  { value: "STUDENT", label: "Sinh viên (STUDENT)" },
];

interface DraftArticleRow {
  article_number: string;
  title: string;
  chapter_title: string;
  full_text: string;
}

export function AdminGovernancePage() {
  const { user } = useAuth();

  // 1. LLM Status
  const [llmStatus, setLlmStatus] = useState<LLMStatusResponse | null>(null);
  const [llmLoading, setLlmLoading] = useState(true);
  const [llmError, setLlmError] = useState<string | null>(null);

  // 2. Dynamic Corpus Ingest
  const [docCode, setDocCode] = useState("");
  const [docTitle, setDocTitle] = useState("");
  const [docType, setDocType] = useState("NGHI_DINH");
  const [officialNumber, setOfficialNumber] = useState("");
  const [issuingBody, setIssuingBody] = useState("Chính phủ");
  const [effectiveFrom, setEffectiveFrom] = useState("2026-01-01");
  const [docStatus, setDocStatus] = useState<DocumentStatus>("ACTIVE");
  const [articles, setArticles] = useState<DraftArticleRow[]>([
    {
      article_number: "1",
      title: "Phạm vi điều chỉnh",
      chapter_title: "Chương I: Quy định chung",
      full_text: "1. Văn bản này quy định chi tiết thi hành...",
    },
  ]);
  const [ingestBusy, setIngestBusy] = useState(false);
  const [ingestError, setIngestError] = useState<string | null>(null);
  const [ingestSuccess, setIngestSuccess] = useState<DocumentIngestResponse | null>(null);

  // 3. Supersede Document
  const [oldCode, setOldCode] = useState("");
  const [newCode, setNewCode] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("2025-12-15");
  const [supBusy, setSupBusy] = useState(false);
  const [supError, setSupError] = useState<string | null>(null);
  const [supSuccess, setSupSuccess] = useState<LegalDocumentSummary | null>(null);

  // 4. Admin Create User (ADMIN only)
  const [newUserEmail, setNewUserEmail] = useState("");
  const [newUserName, setNewUserName] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState<UserRole>("LECTURER");
  const [userBusy, setUserBusy] = useState(false);
  const [userError, setUserError] = useState<string | null>(null);
  const [createdUser, setCreatedUser] = useState<UserResponse | null>(null);

  const loadLlmStatus = useCallback(async () => {
    setLlmLoading(true);
    setLlmError(null);
    try {
      const st = await adminApi.getLlmStatus();
      setLlmStatus(st);
    } catch (err) {
      setLlmError(
        err instanceof Error ? err.message : "Không thể kiểm tra trạng thái cổng LLM."
      );
    } finally {
      setLlmLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLlmStatus();
  }, [loadLlmStatus]);

  const handleIngestSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setIngestError(null);
    setIngestSuccess(null);

    if (!docCode.trim() || !docTitle.trim() || !officialNumber.trim()) {
      setIngestError("Vui lòng điền đầy đủ Mã văn bản, Tên văn bản và Số hiệu chính thức.");
      return;
    }

    setIngestBusy(true);
    try {
      const res = await adminApi.ingestDocument({
        code: docCode.trim().toUpperCase(),
        title: docTitle.trim(),
        doc_type: docType.trim(),
        official_number: officialNumber.trim(),
        issuing_body: issuingBody.trim(),
        effective_from: effectiveFrom,
        status: docStatus,
        articles: articles.map((a) => ({
          article_number: Number.parseInt(a.article_number, 10) || 1,
          title: a.title.trim(),
          chapter_title: a.chapter_title.trim(),
          full_text: a.full_text.trim(),
        })),
      });
      setIngestSuccess(res);
    } catch (err) {
      setIngestError(
        err instanceof Error ? err.message : "Nạp văn bản pháp luật mới thất bại."
      );
    } finally {
      setIngestBusy(false);
    }
  };

  const handleSupersedeSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSupError(null);
    setSupSuccess(null);

    if (!oldCode.trim() || !newCode.trim() || !effectiveTo) {
      setSupError("Vui lòng nhập Mã văn bản cũ, Mã văn bản thay thế và Ngày hết hiệu lực.");
      return;
    }

    setSupBusy(true);
    try {
      const res = await adminApi.supersedeDocument(oldCode.trim().toUpperCase(), {
        superseded_by_code: newCode.trim().toUpperCase(),
        effective_to: effectiveTo,
      });
      setSupSuccess(res);
    } catch (err) {
      setSupError(
        err instanceof Error ? err.message : "Cập nhật trạng thái thay thế hiệu lực thất bại."
      );
    } finally {
      setSupBusy(false);
    }
  };

  const handleCreateUserSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setUserError(null);
    setCreatedUser(null);

    if (!newUserEmail.trim() || !newUserName.trim() || newUserPassword.length < 8) {
      setUserError("Vui lòng nhập Email, Họ tên và Mật khẩu tối thiểu 8 ký tự.");
      return;
    }

    setUserBusy(true);
    try {
      const res = await adminApi.createUser({
        email: newUserEmail.trim(),
        full_name: newUserName.trim(),
        password: newUserPassword,
        role: newUserRole,
      });
      setCreatedUser(res);
      setNewUserEmail("");
      setNewUserName("");
      setNewUserPassword("");
    } catch (err) {
      setUserError(err instanceof Error ? err.message : "Không thể cấp tài khoản mới.");
    } finally {
      setUserBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 px-4 py-6" data-testid="admin-console-page">
      <div className="border-b border-hairline pb-4">
        <p className="tabular-mono text-xs font-semibold uppercase tracking-wider text-accent">
          Quản trị Phân quyền RBAC ({user?.role})
        </p>
        <h1 className="mt-1 text-xl font-semibold text-primary">
          Bảng Điều khiển Quản trị Học liệu, Hiệu lực Văn bản &amp; Cổng LLM
        </h1>
        <p className="mt-1 text-xs text-muted">
          Giám sát trung thực trạng thái kết nối LLM Gateway, nạp động điều luật cấp Khoản/Điểm
          và quản lý vòng đời thay thế văn bản pháp luật.
        </p>
      </div>

      {/* Section 1: LLM Gateway Status */}
      <section className="space-y-3 rounded-lg border border-hairline bg-surface p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-accent" strokeWidth={1.5} aria-hidden="true" />
            <h2 className="text-base font-semibold text-primary">
              Trạng thái Cổng LLM Đa nhà cung cấp (GET /api/v1/admin/llm/status)
            </h2>
          </div>
          <Button variant="secondary" size="sm" onClick={() => void loadLlmStatus()}>
            <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Làm mới</span>
          </Button>
        </div>

        {llmLoading && <SkeletonBlock lines={3} label="Đang kiểm tra kết nối LLM Gateway" />}

        {!llmLoading && llmError && (
          <ErrorStatePanel
            title="Không thể đọc trạng thái LLM"
            message={llmError}
            onRetry={() => void loadLlmStatus()}
          />
        )}

        {!llmLoading && llmStatus && (
          <div className="grid gap-3 sm:grid-cols-4" data-testid="admin-llm-status-grid">
            <div className="rounded-md border border-hairline bg-canvas p-3">
              <span className="text-xs text-muted">Nhà cung cấp (Provider)</span>
              <p className="tabular-mono mt-1 text-sm font-bold text-primary">
                {llmStatus.provider}
              </p>
            </div>
            <div className="rounded-md border border-hairline bg-canvas p-3">
              <span className="text-xs text-muted">Kết nối trực tiếp LLM</span>
              <div className="mt-1">
                <StatusPill tone={llmStatus.raw_llm_available ? "success" : "warning"}>
                  {llmStatus.raw_llm_available
                    ? "ONLINE (Raw LLM Active)"
                    : "OFFLINE (Deterministic Fallback)"}
                </StatusPill>
              </div>
            </div>
            <div className="rounded-md border border-hairline bg-canvas p-3">
              <span className="text-xs text-muted">Model chính / Fast Model</span>
              <p className="tabular-mono mt-1 truncate text-xs font-semibold text-primary">
                {llmStatus.model_name ?? "N/A"} / {llmStatus.fast_model_name ?? "N/A"}
              </p>
            </div>
            <div className="rounded-md border border-hairline bg-canvas p-3">
              <span className="text-xs text-muted">Chế độ Dự phòng</span>
              <p className="tabular-mono mt-1 truncate text-xs font-semibold text-primary">
                {llmStatus.fallback_mode}
              </p>
            </div>
            <div className="rounded-md border border-hairline bg-rail p-3 text-xs text-secondary sm:col-span-4">
              {llmStatus.detail}
            </div>
          </div>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Section 2: Ingest Document */}
        <section className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm lg:col-span-7">
          <div className="flex items-center gap-2">
            <FilePlus2 className="h-4 w-4 text-accent" strokeWidth={1.5} aria-hidden="true" />
            <h2 className="text-base font-semibold text-primary">
              Nạp Động Văn bản Pháp luật Mới (POST /api/v1/admin/corpus/documents)
            </h2>
          </div>

          <form onSubmit={(e) => void handleIngestSubmit(e)} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="ing-code" className="mb-1 block text-xs font-medium text-primary">
                  Mã văn bản (code)
                </label>
                <input
                  id="ing-code"
                  type="text"
                  placeholder="VD: NQ012026"
                  value={docCode}
                  onChange={(e) => setDocCode(e.target.value)}
                  className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <label
                  htmlFor="ing-number"
                  className="mb-1 block text-xs font-medium text-primary"
                >
                  Số hiệu chính thức
                </label>
                <input
                  id="ing-number"
                  type="text"
                  placeholder="VD: 01/2026/NQ-HĐTP"
                  value={officialNumber}
                  onChange={(e) => setOfficialNumber(e.target.value)}
                  className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="ing-title" className="mb-1 block text-xs font-medium text-primary">
                  Tên đầy đủ văn bản
                </label>
                <input
                  id="ing-title"
                  type="text"
                  placeholder="Nghị quyết hướng dẫn áp dụng một số quy định..."
                  value={docTitle}
                  onChange={(e) => setDocTitle(e.target.value)}
                  className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <label htmlFor="ing-type" className="mb-1 block text-xs font-medium text-primary">
                  Loại văn bản
                </label>
                <input
                  id="ing-type"
                  type="text"
                  value={docType}
                  onChange={(e) => setDocType(e.target.value)}
                  className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <label htmlFor="ing-body" className="mb-1 block text-xs font-medium text-primary">
                  Cơ quan ban hành
                </label>
                <input
                  id="ing-body"
                  type="text"
                  value={issuingBody}
                  onChange={(e) => setIssuingBody(e.target.value)}
                  className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <label htmlFor="ing-eff" className="mb-1 block text-xs font-medium text-primary">
                  Ngày có hiệu lực
                </label>
                <input
                  id="ing-eff"
                  type="date"
                  value={effectiveFrom}
                  onChange={(e) => setEffectiveFrom(e.target.value)}
                  className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <span className="mb-1 block text-xs font-medium text-primary">
                  Trạng thái hiệu lực
                </span>
                <RadixSelectField
                  value={docStatus}
                  onValueChange={(v) => setDocStatus(v as DocumentStatus)}
                  options={DOC_STATUS_OPTIONS}
                  ariaLabel="Chọn trạng thái hiệu lực văn bản nạp mới"
                  className="w-full"
                />
              </div>
            </div>

            <div className="space-y-2 rounded-md border border-hairline bg-rail p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-primary">
                  Danh sách Điều luật ({articles.length})
                </span>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    setArticles((prev) => [
                      ...prev,
                      {
                        article_number: String(prev.length + 1),
                        title: "",
                        chapter_title: "",
                        full_text: "",
                      },
                    ])
                  }
                >
                  <Plus className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                  <span>Thêm Điều</span>
                </Button>
              </div>

              {articles.map((art, idx) => (
                <div
                  key={idx}
                  className="space-y-2 rounded-sm border border-hairline bg-surface p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-1 gap-2">
                      <input
                        type="number"
                        min={1}
                        aria-label={`Số điều thứ ${idx + 1}`}
                        value={art.article_number}
                        onChange={(e) =>
                          setArticles((prev) =>
                            prev.map((item, i) =>
                              i === idx ? { ...item, article_number: e.target.value } : item
                            )
                          )
                        }
                        className="tabular-mono min-h-[34px] w-20 rounded-sm border border-hairline bg-canvas px-2 text-xs text-primary"
                      />
                      <input
                        type="text"
                        aria-label={`Tiêu đề điều thứ ${idx + 1}`}
                        placeholder="Tiêu đề điều luật"
                        value={art.title}
                        onChange={(e) =>
                          setArticles((prev) =>
                            prev.map((item, i) =>
                              i === idx ? { ...item, title: e.target.value } : item
                            )
                          )
                        }
                        className="min-h-[34px] flex-1 rounded-sm border border-hairline bg-canvas px-2.5 text-xs text-primary"
                      />
                    </div>
                    {articles.length > 1 && (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={`Xóa điều thứ ${idx + 1}`}
                        onClick={() =>
                          setArticles((prev) => prev.filter((_, i) => i !== idx))
                        }
                      >
                        <Trash2
                          className="h-3.5 w-3.5 text-danger"
                          strokeWidth={1.5}
                          aria-hidden="true"
                        />
                      </Button>
                    )}
                  </div>
                  <textarea
                    rows={3}
                    aria-label={`Nội dung toàn văn điều thứ ${idx + 1}`}
                    placeholder="Nhập nguyên văn các Khoản 1., 2. và Điểm a), b) để hệ thống tự tách chỉ mục..."
                    value={art.full_text}
                    onChange={(e) =>
                      setArticles((prev) =>
                        prev.map((item, i) =>
                          i === idx ? { ...item, full_text: e.target.value } : item
                        )
                      )
                    }
                    className="block w-full rounded-sm border border-hairline bg-canvas p-2 text-xs text-primary"
                  />
                </div>
              ))}
            </div>

            {ingestError && (
              <ErrorStatePanel title="Lỗi nạp văn bản" message={ingestError} />
            )}

            {ingestSuccess && (
              <div className="flex items-center gap-2 rounded-md border border-success-border bg-success-bg p-3 text-xs text-success">
                <CheckCircle2 className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                <span>
                  Đã nạp thành công {ingestSuccess.code}: {ingestSuccess.articles_ingested} điều,{" "}
                  {ingestSuccess.clauses_generated} khoản/điểm.
                </span>
              </div>
            )}

            <div className="flex justify-end">
              <Button type="submit" variant="primary" size="md" disabled={ingestBusy}>
                {ingestBusy ? "Đang băm & nhúng vector..." : "Nạp vào Kho Luật PostgreSQL"}
              </Button>
            </div>
          </form>
        </section>

        {/* Section 3 & 4: Supersede + Admin User Provisioning */}
        <div className="space-y-6 lg:col-span-5">
          <section className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm">
            <div className="flex items-center gap-2">
              <GitCompareArrows
                className="h-4 w-4 text-accent"
                strokeWidth={1.5}
                aria-hidden="true"
              />
              <h2 className="text-base font-semibold text-primary">
                Cập nhật Thay thế Hiệu lực Văn bản
              </h2>
            </div>

            <form onSubmit={(e) => void handleSupersedeSubmit(e)} className="space-y-3">
              <div>
                <label htmlFor="sup-old" className="mb-1 block text-xs font-medium text-primary">
                  Mã văn bản hết hiệu lực (code)
                </label>
                <input
                  id="sup-old"
                  type="text"
                  placeholder="VD: ND1442021"
                  value={oldCode}
                  onChange={(e) => setOldCode(e.target.value)}
                  className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <label htmlFor="sup-new" className="mb-1 block text-xs font-medium text-primary">
                  Mã văn bản thay thế mới (superseded_by_code)
                </label>
                <input
                  id="sup-new"
                  type="text"
                  placeholder="VD: ND2822025"
                  value={newCode}
                  onChange={(e) => setNewCode(e.target.value)}
                  className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>
              <div>
                <label htmlFor="sup-date" className="mb-1 block text-xs font-medium text-primary">
                  Ngày chấm dứt hiệu lực (effective_to)
                </label>
                <input
                  id="sup-date"
                  type="date"
                  value={effectiveTo}
                  onChange={(e) => setEffectiveTo(e.target.value)}
                  className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                />
              </div>

              {supError && (
                <ErrorStatePanel title="Lỗi cập nhật hiệu lực" message={supError} />
              )}

              {supSuccess && (
                <div className="rounded-md border border-success-border bg-success-bg p-3 text-xs text-success">
                  Đã chuyển {supSuccess.code} sang trạng thái {supSuccess.status} (thay bởi{" "}
                  {supSuccess.superseded_by_code}).
                </div>
              )}

              <div className="flex justify-end">
                <Button type="submit" variant="primary" size="md" disabled={supBusy}>
                  {supBusy ? "Đang cập nhật..." : "Đánh dấu Hết hiệu lực"}
                </Button>
              </div>
            </form>
          </section>

          <section className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm">
            <div className="flex items-center gap-2">
              <UserCog className="h-4 w-4 text-accent" strokeWidth={1.5} aria-hidden="true" />
              <h2 className="text-base font-semibold text-primary">
                Cấp Tài khoản Giảng viên / Quản trị (POST /api/v1/admin/users)
              </h2>
            </div>

            {user?.role !== "ADMIN" ? (
              <div className="rounded-md border border-hairline bg-rail p-3.5 text-xs leading-relaxed text-secondary">
                Chức năng khởi tạo tài khoản đặc quyền chỉ mở cho vai trò{" "}
                <strong className="text-primary">ADMIN</strong>. Tài khoản{" "}
                <strong className="text-primary">{user?.role}</strong> của bạn vẫn có toàn quyền
                nạp học liệu và cập nhật hiệu lực văn bản pháp luật ở trên.
              </div>
            ) : (
              <form onSubmit={(e) => void handleCreateUserSubmit(e)} className="space-y-3">
                <div>
                  <label
                    htmlFor="adm-user-name"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Họ và tên
                  </label>
                  <input
                    id="adm-user-name"
                    type="text"
                    value={newUserName}
                    onChange={(e) => setNewUserName(e.target.value)}
                    placeholder="TS. Nguyễn Thị Minh"
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="adm-user-email"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Địa chỉ Email công vụ
                  </label>
                  <input
                    id="adm-user-email"
                    type="email"
                    value={newUserEmail}
                    onChange={(e) => setNewUserEmail(e.target.value)}
                    placeholder="giangvien.moi@vietlaw.edu.vn"
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="adm-user-pw"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Mật khẩu khởi tạo
                  </label>
                  <input
                    id="adm-user-pw"
                    type="password"
                    value={newUserPassword}
                    onChange={(e) => setNewUserPassword(e.target.value)}
                    placeholder="Tối thiểu 8 ký tự"
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <span className="mb-1 block text-xs font-medium text-primary">
                    Vai trò phân quyền (Role)
                  </span>
                  <RadixSelectField
                    value={newUserRole}
                    onValueChange={(v) => setNewUserRole(v as UserRole)}
                    options={USER_ROLE_OPTIONS}
                    ariaLabel="Chọn vai trò cho tài khoản mới"
                    className="w-full"
                  />
                </div>

                {userError && (
                  <ErrorStatePanel title="Lỗi tạo tài khoản" message={userError} />
                )}

                {createdUser && (
                  <div className="rounded-md border border-success-border bg-success-bg p-3 text-xs text-success">
                    Đã cấp tài khoản {createdUser.email} với vai trò {createdUser.role}.
                  </div>
                )}

                <div className="flex justify-end">
                  <Button type="submit" variant="primary" size="md" disabled={userBusy}>
                    {userBusy ? "Đang cấp tài khoản..." : "Tạo Tài khoản"}
                  </Button>
                </div>
              </form>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
