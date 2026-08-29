import * as Tabs from "@radix-ui/react-tabs";
import {
  Calculator,
  CheckCircle2,
  Plus,
  Scale,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  verifiersApi,
  type CrimeSeverity,
  type GuardrailAuditResponse,
  type HeirNodeInput,
  type HeirRelation,
  type HeirStatus,
  type PatchOpType,
  type PatchOperation,
  type VerifyCriminalAgeResponse,
  type VerifyInheritanceResponse,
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
import {
  foldVietnamese,
  parseClausePathOrMention,
} from "../lib/citations";
import { formatLatencyMs, formatScoreSafe, formatVnd } from "../lib/format";

const VALID_TABS = ["inheritance", "criminal-age", "guardrail"] as const;
type VerifierTab = (typeof VALID_TABS)[number];

const HEIR_RELATION_OPTIONS: Array<{ value: HeirRelation; label: string }> = [
  { value: "SPOUSE", label: "Vợ / Chồng (Hàng 1 - SPOUSE)" },
  { value: "CHILD", label: "Con đẻ / Con nuôi (Hàng 1 - CHILD)" },
  { value: "FATHER", label: "Cha đẻ / Cha nuôi (Hàng 1 - FATHER)" },
  { value: "MOTHER", label: "Mẹ đẻ / Mẹ nuôi (Hàng 1 - MOTHER)" },
  { value: "PATERNAL_GRANDFATHER", label: "Ông nội (Hàng 2 - PATERNAL_GRANDFATHER)" },
  { value: "PATERNAL_GRANDMOTHER", label: "Bà nội (Hàng 2 - PATERNAL_GRANDMOTHER)" },
  { value: "MATERNAL_GRANDFATHER", label: "Ông ngoại (Hàng 2 - MATERNAL_GRANDFATHER)" },
  { value: "MATERNAL_GRANDMOTHER", label: "Bà ngoại (Hàng 2 - MATERNAL_GRANDMOTHER)" },
  { value: "SIBLING", label: "Anh / Chị / Em ruột (Hàng 2 - SIBLING)" },
  { value: "GRANDCHILD_DIRECT", label: "Cháu ruột Hàng 2 (GRANDCHILD_DIRECT)" },
  { value: "GREAT_GRANDPARENT", label: "Cụ nội / Cụ ngoại (Hàng 3 - GREAT_GRANDPARENT)" },
  { value: "UNCLE_AUNT", label: "Bác / Chú / Cậu / Cô / Dì ruột (Hàng 3 - UNCLE_AUNT)" },
  { value: "NEPHEW_NIECE", label: "Cháu gọi bằng Bác/Chú/Cậu/Cô/Dì (Hàng 3 - NEPHEW_NIECE)" },
  { value: "GRANDCHILD_REPRESENTATION", label: "Cháu thế vị Điều 652" },
  { value: "OTHER_WILL_BENEFICIARY", label: "Người hưởng theo di chúc khác" },
];

const HEIR_STATUS_OPTIONS: Array<{ value: HeirStatus; label: string }> = [
  { value: "ALIVE", label: "Còn sống (ALIVE)" },
  { value: "PREDECEASED", label: "Chết trước (PREDECEASED)" },
  { value: "DISCLAIMED_620", label: "Từ chối nhận Điều 620" },
  { value: "UNWORTHY_621", label: "Truất quyền Điều 621" },
  { value: "DISINHERITED", label: "Không có tên trong di chúc" },
];

const SEVERITY_OPTIONS = [
  { value: "AUTO", label: "Tự tra cứu khung hình phạt CSDL" },
  { value: "LESS_SERIOUS", label: "Ít nghiêm trọng (đến 3 năm)" },
  { value: "SERIOUS", label: "Nghiêm trọng (trên 3 - 7 năm)" },
  { value: "VERY_SERIOUS", label: "Rất nghiêm trọng (trên 7 - 15 năm)" },
  { value: "EXTREMELY_SERIOUS", label: "Đặc biệt nghiêm trọng (> 15 năm)" },
];

const PATCH_OP_OPTIONS: Array<{ value: PatchOpType; label: string }> = [
  { value: "UPDATE_HEIR_STATUS", label: "Đổi tư cách người thừa kế (UPDATE_HEIR_STATUS)" },
  { value: "SET_FIELD", label: "Đổi giá trị tài sản / nợ (SET_FIELD)" },
  { value: "REMOVE_HEIR", label: "Loại người thừa kế khỏi danh sách (REMOVE_HEIR)" },
  { value: "ADD_HEIR", label: "Thêm người thừa kế mới (ADD_HEIR)" },
];

function flattenHeirNodes(
  nodes: ReadonlyArray<{ id: string; name: string; relation: string; children?: unknown[] }>
): Array<{ id: string; name: string; relation: string }> {
  const out: Array<{ id: string; name: string; relation: string }> = [];
  for (const n of nodes) {
    out.push({ id: n.id, name: n.name, relation: n.relation });
    if (Array.isArray(n.children) && n.children.length > 0) {
      out.push(
        ...flattenHeirNodes(
          n.children as ReadonlyArray<{
            id: string;
            name: string;
            relation: string;
            children?: unknown[];
          }>
        )
      );
    }
  }
  return out;
}

function stripHonorifics(folded: string): string {
  return folded
    .replace(/\([^)]*\)/g, "")
    .replace(/^(?:ong|ba|anh|chi|chau|em|co|chu|bac)\s+/g, "")
    .trim();
}

function resolveHeirTargetId(
  rawTarget: string | null | undefined,
  candidates: ReadonlyArray<{ id: string; name: string; relation: string }>
): string | null {
  const trimmed = (rawTarget ?? "").trim();
  if (!trimmed) {
    return null;
  }
  const exactId = candidates.find((c) => c.id === trimmed);
  if (exactId) {
    return exactId.id;
  }
  const foldedTarget = foldVietnamese(trimmed);
  if (foldedTarget === "spouse" || foldedTarget === "heir_spouse") {
    const spouseNode = candidates.find((c) => c.relation === "SPOUSE");
    if (spouseNode) {
      return spouseNode.id;
    }
  }
  const exactName = candidates.find((c) => foldVietnamese(c.name) === foldedTarget);
  if (exactName) {
    return exactName.id;
  }
  const bareTarget = stripHonorifics(foldedTarget);
  if (bareTarget.length >= 1) {
    const bareMatches = candidates.filter((c) => {
      const bareCandidate = stripHonorifics(foldVietnamese(c.name));
      return (
        bareCandidate === bareTarget ||
        (bareTarget.length >= 2 && foldVietnamese(c.name).includes(bareTarget))
      );
    });
    if (bareMatches.length === 1) {
      return bareMatches[0].id;
    }
  }
  return trimmed;
}

function normalizePatchesAgainstHeirs(
  rawPatches: PatchOperation[],
  candidates: ReadonlyArray<{ id: string; name: string; relation: string }>
): PatchOperation[] {
  return rawPatches.map((p) => {
    if (p.op === "ADD_HEIR") {
      const parentId = p.target_id ? resolveHeirTargetId(p.target_id, candidates) : null;
      return {
        ...p,
        target_id: parentId,
      };
    }
    if (!p.target_id) {
      return p;
    }
    return {
      ...p,
      target_id: resolveHeirTargetId(p.target_id, candidates),
    };
  });
}

export function SymbolicVerifiersPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { openStatute } = useStatuteDrawer();

  const rawTab = searchParams.get("tab") ?? "inheritance";
  const activeTab: VerifierTab = (VALID_TABS as readonly string[]).includes(rawTab)
    ? (rawTab as VerifierTab)
    : "inheritance";

  const handleTabChange = (val: string) => {
    setSearchParams({ tab: val }, { replace: true });
  };

  // --- Tab 1: Inheritance ---
  const [inhInputMode, setInhInputMode] = useState<"natural" | "structured">("natural");
  const [inhQuery, setInhQuery] = useState(
    "Ông Nam và bà Lan có tài sản chung 2,4 tỷ đồng, nợ chung 200 triệu đồng. Hai ông bà có 2 người con là Minh (28 tuổi, khỏe mạnh) và Hà (14 tuổi). Năm 2025 ông Nam mất, chi phí mai táng hết 50 triệu đồng. Trước khi mất ông Nam lập di chúc hợp pháp để lại toàn bộ di sản cho Minh. Hãy tính phần thừa kế của từng người."
  );
  const [deceasedName, setDeceasedName] = useState("Ông Nam");
  const [taiSanChung, setTaiSanChung] = useState("2400000000");
  const [taiSanRieng, setTaiSanRieng] = useState("0");
  const [noChung, setNoChung] = useState("200000000");
  const [noRieng, setNoRieng] = useState("0");
  const [maiTang, setMaiTang] = useState("50000000");
  const [hasValidWill, setHasValidWill] = useState(true);
  const [heirs, setHeirs] = useState<HeirNodeInput[]>([
    {
      id: "heir_spouse",
      name: "Bà Lan",
      relation: "SPOUSE",
      is_minor: false,
      is_incapable_of_work: false,
      is_di_tang_646: false,
      status: "ALIVE",
    },
    {
      id: "heir_minh",
      name: "Anh Minh",
      relation: "CHILD",
      is_minor: false,
      is_incapable_of_work: false,
      is_di_tang_646: false,
      status: "ALIVE",
      will_share_fraction: "1/1",
    },
    {
      id: "heir_ha",
      name: "Cháu Hà",
      relation: "CHILD",
      age: 14,
      is_minor: true,
      is_incapable_of_work: false,
      is_di_tang_646: false,
      status: "ALIVE",
    },
  ]);
  const [patches, setPatches] = useState<PatchOperation[]>([]);

  const [inhLoading, setInhLoading] = useState(false);
  const [inhError, setInhError] = useState<string | null>(null);
  const [inhResult, setInhResult] = useState<VerifyInheritanceResponse | null>(null);

  // --- Tab 2: Criminal Age ---
  const [crimInputMode, setCrimInputMode] = useState<"natural" | "structured">("natural");
  const [crimQuery, setCrimQuery] = useState(
    "Trần Văn K sinh tháng 8 năm 2010 (không xác định được ngày sinh). Ngày 15/08/2025, K cố ý thực hiện hành vi giết người theo Điều 123 Bộ luật Hình sự 2015. K có phải chịu trách nhiệm hình sự không?"
  );
  const [subjectName, setSubjectName] = useState("Trần Văn K");
  const [birthYear, setBirthYear] = useState("2010");
  const [birthMonth, setBirthMonth] = useState("8");
  const [birthDay, setBirthDay] = useState("");
  const [offenseDate, setOffenseDate] = useState("2025-08-15");
  const [offenseName, setOffenseName] = useState("Tội giết người");
  const [offenseArticle, setOffenseArticle] = useState("123");
  const [offenseClause, setOffenseClause] = useState("1");
  const [crimSeverity, setCrimSeverity] = useState("AUTO");
  const [isIntentional, setIsIntentional] = useState(true);

  const [crimLoading, setCrimLoading] = useState(false);
  const [crimError, setCrimError] = useState<string | null>(null);
  const [crimResult, setCrimResult] = useState<VerifyCriminalAgeResponse | null>(null);

  // --- Tab 3: Guardrail ---
  const [guardText, setGuardText] = useState(
    "Căn cứ Khoản 1 Điều 651 Bộ luật Dân sự 2015 và Khoản 1 Điều 644 Bộ luật Dân sự 2015 về người thừa kế không phụ thuộc nội dung di chúc. Lưu ý đối với hành vi vi phạm hành chính về trật tự công cộng, người làm bài viện dẫn Điều 7 Nghị định 144/2021/NĐ-CP cần kiểm tra hiệu lực so với Nghị định 282/2025/NĐ-CP."
  );
  const [guardLoading, setGuardLoading] = useState(false);
  const [guardError, setGuardError] = useState<string | null>(null);
  const [guardResult, setGuardResult] = useState<GuardrailAuditResponse | null>(null);

  const handleRunInheritance = async (e?: FormEvent) => {
    e?.preventDefault();
    setInhError(null);
    setInhLoading(true);
    try {
      if (inhInputMode === "natural") {
        const cleanQuery = inhQuery.trim();
        if (cleanQuery.length < 2) {
          setInhError("Vui lòng nhập tình huống thừa kế bằng tiếng Việt (tối thiểu 2 ký tự).");
          return;
        }
        let effectivePatches: PatchOperation[] | undefined;
        if (patches.length > 0) {
          const preExtract = await verifiersApi.verifyInheritance({ query: cleanQuery });
          const extractedCandidates = flattenHeirNodes(preExtract.case_state.heirs ?? []);
          effectivePatches = normalizePatchesAgainstHeirs(patches, extractedCandidates);
        }
        const res = await verifiersApi.verifyInheritance({
          query: cleanQuery,
          patches: effectivePatches,
        });
        setInhResult(res);
      } else {
        const structuredCandidates = flattenHeirNodes(heirs);
        const effectivePatches =
          patches.length > 0
            ? normalizePatchesAgainstHeirs(patches, structuredCandidates)
            : undefined;
        const res = await verifiersApi.verifyInheritance({
          case_state: {
            deceased_name: deceasedName.trim() || "Người để lại di sản",
            tai_san_chung_vnd: Number.parseInt(taiSanChung || "0", 10) || 0,
            tai_san_rieng_vnd: Number.parseInt(taiSanRieng || "0", 10) || 0,
            no_chung_vo_chong_vnd: Number.parseInt(noChung || "0", 10) || 0,
            no_rieng_vnd: Number.parseInt(noRieng || "0", 10) || 0,
            chi_phi_mai_tang_vnd: Number.parseInt(maiTang || "0", 10) || 0,
            has_valid_will: hasValidWill,
            heirs,
          },
          patches: effectivePatches,
        });
        setInhResult(res);
      }
    } catch (err) {
      setInhError(
        err instanceof Error ? err.message : "Không thể thực thi bộ giải chia thừa kế."
      );
    } finally {
      setInhLoading(false);
    }
  };

  const handleLoadExtractedIntoStructured = () => {
    if (!inhResult) {
      return;
    }
    const st = inhResult.case_state;
    setDeceasedName(st.deceased_name ?? "Người để lại di sản");
    setTaiSanChung(String(st.tai_san_chung_vnd ?? 0));
    setTaiSanRieng(String(st.tai_san_rieng_vnd ?? 0));
    setNoChung(String(st.no_chung_vo_chong_vnd ?? 0));
    setNoRieng(String(st.no_rieng_vnd ?? 0));
    setMaiTang(String(st.chi_phi_mai_tang_vnd ?? 0));
    setHasValidWill(Boolean(st.has_valid_will));
    setHeirs((st.heirs ?? []) as HeirNodeInput[]);
    setInhInputMode("structured");
  };

  const handleRunCriminalAge = async (e?: FormEvent) => {
    e?.preventDefault();
    setCrimError(null);
    setCrimLoading(true);
    try {
      const payload =
        crimInputMode === "natural"
          ? { query: crimQuery.trim() }
          : {
              structured_input: {
                subject_name: subjectName.trim() || "Chủ thể",
                birth_year: birthYear ? Number.parseInt(birthYear, 10) : null,
                birth_month: birthMonth ? Number.parseInt(birthMonth, 10) : null,
                birth_day: birthDay ? Number.parseInt(birthDay, 10) : null,
                offense_date: offenseDate || null,
                offense_name: offenseName.trim() || "Hành vi phạm tội",
                offense_article_blhs: offenseArticle
                  ? Number.parseInt(offenseArticle, 10)
                  : null,
                offense_clause_blhs: offenseClause
                  ? Number.parseInt(offenseClause, 10)
                  : null,
                severity:
                  crimSeverity === "AUTO" ? null : (crimSeverity as CrimeSeverity),
                is_intentional: isIntentional,
              },
            };
      const res = await verifiersApi.verifyCriminalAge(payload);
      setCrimResult(res);
    } catch (err) {
      setCrimError(
        err instanceof Error ? err.message : "Không thể kiểm chứng độ tuổi chịu TNHS."
      );
    } finally {
      setCrimLoading(false);
    }
  };

  const handleRunGuardrail = async (e?: FormEvent) => {
    e?.preventDefault();
    setGuardError(null);
    if (guardText.trim().length < 2) {
      setGuardError("Vui lòng nhập đoạn văn bản pháp lý cần kiểm toán (tối thiểu 2 ký tự).");
      return;
    }
    setGuardLoading(true);
    try {
      const res = await verifiersApi.verifyGuardrail({ text: guardText.trim() });
      setGuardResult(res);
    } catch (err) {
      setGuardError(
        err instanceof Error ? err.message : "Không thể chạy bộ kiểm toán Guardrail."
      );
    } finally {
      setGuardLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-[1440px] px-4 py-6">
      <div className="mb-6 border-b border-hairline pb-4">
        <p className="tabular-mono text-xs font-semibold uppercase tracking-wider text-accent">
          Deterministic Symbolic Solvers &amp; Sub-10ms Citation Guardrail
        </p>
        <h1 className="mt-1 text-xl font-semibold text-primary">
          Phòng Thí nghiệm Kiểm chứng Pháp lý Neuro-Symbolic v3
        </h1>
        <p className="mt-1 text-xs text-muted">
          Kiểm tra độc lập phép chia thừa kế phân số chính xác (Fraction), quy tắc tuổi TNHS Điều
          12 &amp; Điều 417 BLTTHS, và kiểm toán trích dẫn cấp Khoản/Điểm.
        </p>
      </div>

      <Tabs.Root value={activeTab} onValueChange={handleTabChange} className="space-y-6">
        <Tabs.List
          aria-label="Chọn bộ kiểm chứng Symbolic"
          className="inline-flex flex-wrap gap-1 rounded-md border border-hairline bg-rail p-1"
        >
          <Tabs.Trigger
            value="inheritance"
            data-testid="verifier-tab-inheritance"
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-sm px-4 py-1.5 text-xs font-medium text-secondary data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Calculator className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            <span>Chia Thừa kế BLDS (Fraction + What-If)</span>
          </Tabs.Trigger>
          <Tabs.Trigger
            value="criminal-age"
            data-testid="verifier-tab-criminal-age"
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-sm px-4 py-1.5 text-xs font-medium text-secondary data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Scale className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            <span>Độ tuổi Chịu TNHS (Điều 9, 12 &amp; 417)</span>
          </Tabs.Trigger>
          <Tabs.Trigger
            value="guardrail"
            data-testid="verifier-tab-guardrail"
            className="inline-flex min-h-[36px] items-center gap-1.5 rounded-sm px-4 py-1.5 text-xs font-medium text-secondary data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <ShieldCheck className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            <span>Kiểm toán Trích dẫn Guardrail (&lt; 10ms)</span>
          </Tabs.Trigger>
        </Tabs.List>

        {/* TAB 1: INHERITANCE */}
        <Tabs.Content value="inheritance" className="space-y-6 focus:outline-none">
          <form
            onSubmit={(e) => void handleRunInheritance(e)}
            className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold text-primary">
                Bộ giải Chia Di sản Thừa kế Tất định (Điều 612, 620, 621, 644, 651, 652 BLDS)
              </h2>
              <div className="inline-flex gap-1 rounded-md border border-hairline bg-rail p-1">
                <Button
                  variant={inhInputMode === "natural" ? "primary" : "ghost"}
                  size="sm"
                  onClick={() => setInhInputMode("natural")}
                >
                  Đề bài tự nhiên
                </Button>
                <Button
                  variant={inhInputMode === "structured" ? "primary" : "ghost"}
                  size="sm"
                  onClick={() => setInhInputMode("structured")}
                >
                  Cấu trúc dữ kiện
                </Button>
              </div>
            </div>

            {inhInputMode === "natural" ? (
              <div className="space-y-1.5">
                <label htmlFor="inh-query-input" className="block text-xs font-medium text-primary">
                  Tình huống thừa kế bằng tiếng Việt
                </label>
                <textarea
                  id="inh-query-input"
                  data-testid="inh-query-input"
                  rows={4}
                  value={inhQuery}
                  onChange={(e) => setInhQuery(e.target.value)}
                  className="block w-full rounded-md border border-hairline bg-canvas p-3 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                />
              </div>
            ) : (
              <div className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label
                      htmlFor="inh-deceased"
                      className="mb-1 block text-xs font-medium text-primary"
                    >
                      Người để lại di sản
                    </label>
                    <input
                      id="inh-deceased"
                      type="text"
                      value={deceasedName}
                      onChange={(e) => setDeceasedName(e.target.value)}
                      className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inh-tsc"
                      className="mb-1 block text-xs font-medium text-primary"
                    >
                      Tài sản chung vợ chồng (VND)
                    </label>
                    <input
                      id="inh-tsc"
                      type="number"
                      min={0}
                      value={taiSanChung}
                      onChange={(e) => setTaiSanChung(e.target.value)}
                      className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inh-tsr"
                      className="mb-1 block text-xs font-medium text-primary"
                    >
                      Tài sản riêng (VND)
                    </label>
                    <input
                      id="inh-tsr"
                      type="number"
                      min={0}
                      value={taiSanRieng}
                      onChange={(e) => setTaiSanRieng(e.target.value)}
                      className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inh-nochung"
                      className="mb-1 block text-xs font-medium text-primary"
                    >
                      Nợ chung vợ chồng (VND)
                    </label>
                    <input
                      id="inh-nochung"
                      type="number"
                      min={0}
                      value={noChung}
                      onChange={(e) => setNoChung(e.target.value)}
                      className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inh-norieng"
                      className="mb-1 block text-xs font-medium text-primary"
                    >
                      Nghĩa vụ tài sản riêng (VND)
                    </label>
                    <input
                      id="inh-norieng"
                      type="number"
                      min={0}
                      value={noRieng}
                      onChange={(e) => setNoRieng(e.target.value)}
                      className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inh-maitang"
                      className="mb-1 block text-xs font-medium text-primary"
                    >
                      Chi phí mai táng (VND)
                    </label>
                    <input
                      id="inh-maitang"
                      type="number"
                      min={0}
                      value={maiTang}
                      onChange={(e) => setMaiTang(e.target.value)}
                      className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                    />
                  </div>
                </div>

                <label className="inline-flex min-h-[32px] cursor-pointer items-center gap-2 text-xs font-medium text-primary">
                  <input
                    type="checkbox"
                    checked={hasValidWill}
                    onChange={(e) => setHasValidWill(e.target.checked)}
                    className="h-4 w-4 rounded border-hairline text-accent"
                  />
                  <span>Có di chúc hợp pháp (has_valid_will)</span>
                </label>

                <div className="space-y-2 rounded-md border border-hairline bg-rail p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-primary">
                      Danh sách diện thừa kế ({heirs.length})
                    </span>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        setHeirs((prev) => [
                          ...prev,
                          {
                            id: `heir_${prev.length + 1}`,
                            name: `Người thừa kế ${prev.length + 1}`,
                            relation: "CHILD",
                            status: "ALIVE",
                            is_minor: false,
                            is_incapable_of_work: false,
                            is_di_tang_646: false,
                          },
                        ])
                      }
                    >
                      <Plus className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                      <span>Thêm người thừa kế</span>
                    </Button>
                  </div>

                  {heirs.map((h, idx) => (
                    <div
                      key={h.id}
                      className="grid items-center gap-2 rounded-sm border border-hairline bg-surface p-2.5 sm:grid-cols-6"
                    >
                      <div className="space-y-1">
                        <span className="tabular-mono block text-xs text-muted">ID: {h.id}</span>
                        <input
                          type="text"
                          aria-label={`Tên người thừa kế ${idx + 1}`}
                          value={h.name}
                          onChange={(e) =>
                            setHeirs((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, name: e.target.value } : item
                              )
                            )
                          }
                          className="min-h-[34px] w-full rounded-sm border border-hairline bg-canvas px-2.5 py-1 text-xs text-primary"
                        />
                      </div>
                      <RadixSelectField
                        value={h.relation}
                        onValueChange={(val) =>
                          setHeirs((prev) =>
                            prev.map((item, i) =>
                              i === idx ? { ...item, relation: val as HeirRelation } : item
                            )
                          )
                        }
                        options={HEIR_RELATION_OPTIONS}
                        ariaLabel={`Quan hệ của ${h.name}`}
                      />
                      <RadixSelectField
                        value={h.status ?? "ALIVE"}
                        onValueChange={(val) =>
                          setHeirs((prev) =>
                            prev.map((item, i) =>
                              i === idx ? { ...item, status: val as HeirStatus } : item
                            )
                          )
                        }
                        options={HEIR_STATUS_OPTIONS}
                        ariaLabel={`Tư cách của ${h.name}`}
                      />
                      <input
                        type="text"
                        aria-label={`Tỷ lệ di chúc cho ${h.name}`}
                        placeholder="Tỷ lệ DC (vd 1/2)"
                        value={h.will_share_fraction ?? ""}
                        onChange={(e) =>
                          setHeirs((prev) =>
                            prev.map((item, i) =>
                              i === idx
                                ? { ...item, will_share_fraction: e.target.value || null }
                                : item
                            )
                          )
                        }
                        className="tabular-mono min-h-[34px] rounded-sm border border-hairline bg-canvas px-2.5 py-1 text-xs text-primary"
                      />
                      <label className="inline-flex items-center gap-1.5 text-xs text-secondary">
                        <input
                          type="checkbox"
                          checked={Boolean(h.is_minor || h.is_incapable_of_work)}
                          onChange={(e) =>
                            setHeirs((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, is_minor: e.target.checked } : item
                              )
                            )
                          }
                        />
                        <span>Chưa thành niên/Mất KNLĐ</span>
                      </label>
                      <div className="flex justify-end">
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={`Xóa người thừa kế ${h.name}`}
                          onClick={() =>
                            setHeirs((prev) => prev.filter((_, i) => i !== idx))
                          }
                        >
                          <Trash2
                            className="h-3.5 w-3.5 text-danger"
                            strokeWidth={1.5}
                            aria-hidden="true"
                          />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* What-If Patches Builder */}
            <div className="space-y-2 rounded-md border border-hairline bg-rail p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold text-primary">
                    Kịch bản Giả định What-If (patches: {patches.length})
                  </p>
                  <p className="text-xs text-muted">
                    Thử nghiệm biến động pháp lý (ví dụ: một người từ chối nhận di sản Điều 620)
                  </p>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    const defaultTarget =
                      inhInputMode === "structured"
                        ? heirs[0]?.id ?? "heir_spouse"
                        : inhResult?.case_state.heirs?.[0]?.id ?? "spouse";
                    setPatches((prev) => [
                      ...prev,
                      {
                        op: "UPDATE_HEIR_STATUS",
                        target_id: defaultTarget,
                        value: "DISCLAIMED_620",
                      },
                    ]);
                  }}
                >
                  <Plus className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                  <span>Thêm biến đổi What-If</span>
                </Button>
              </div>

              {patches.map((p, idx) => (
                <div
                  key={idx}
                  className="grid items-center gap-2 rounded-sm border border-hairline bg-surface p-2.5 sm:grid-cols-4"
                >
                  <RadixSelectField
                    value={p.op}
                    onValueChange={(val) => {
                      const nextOp = val as PatchOpType;
                      const defaultTarget =
                        inhInputMode === "structured"
                          ? heirs[0]?.id ?? "heir_spouse"
                          : inhResult?.case_state.heirs?.[0]?.id ?? "spouse";
                      setPatches((prev) =>
                        prev.map((item, i) => {
                          if (i !== idx) {
                            return item;
                          }
                          if (nextOp === "SET_FIELD") {
                            return {
                              op: "SET_FIELD",
                              target_id: null,
                              field: "tai_san_rieng_vnd",
                              value: 200000000,
                            };
                          }
                          if (nextOp === "REMOVE_HEIR") {
                            return {
                              op: "REMOVE_HEIR",
                              target_id: defaultTarget,
                              field: null,
                              value: null,
                            };
                          }
                          if (nextOp === "ADD_HEIR") {
                            return {
                              op: "ADD_HEIR",
                              target_id: null,
                              field: null,
                              value: {
                                id: `heir_added_${idx + 1}`,
                                name: `Người thừa kế thêm ${idx + 1}`,
                                relation: "CHILD",
                                status: "ALIVE",
                              },
                            };
                          }
                          return {
                            op: "UPDATE_HEIR_STATUS",
                            target_id: defaultTarget,
                            field: null,
                            value: "DISCLAIMED_620",
                          };
                        })
                      );
                    }}
                    options={PATCH_OP_OPTIONS}
                    ariaLabel={`Loại biến đổi What-If ${idx + 1}`}
                  />
                  <input
                    type="text"
                    aria-label={`Đối tượng hoặc trường biến đổi ${idx + 1}`}
                    placeholder={
                      p.op === "SET_FIELD"
                        ? "Tên trường (tai_san_rieng_vnd)"
                        : p.op === "ADD_HEIR"
                          ? "ID nhánh cha (để trống nếu Hàng 1)"
                          : "ID hoặc Tên người thừa kế (vd: spouse, Bà Lan)"
                    }
                    value={(p.op === "SET_FIELD" ? p.field : p.target_id) ?? ""}
                    onChange={(e) =>
                      setPatches((prev) =>
                        prev.map((item, i) =>
                          i === idx
                            ? item.op === "SET_FIELD"
                              ? { ...item, field: e.target.value, target_id: null }
                              : { ...item, target_id: e.target.value || null, field: null }
                            : item
                        )
                      )
                    }
                    className="min-h-[34px] rounded-sm border border-hairline bg-canvas px-2.5 py-1 text-xs text-primary"
                  />
                  <input
                    type="text"
                    aria-label={`Giá trị mới What-If ${idx + 1}`}
                    placeholder={
                      p.op === "REMOVE_HEIR"
                        ? "Không cần giá trị"
                        : p.op === "ADD_HEIR"
                          ? "Tên người thừa kế thêm mới"
                          : "Giá trị mới (DISCLAIMED_620 hoặc số VND)"
                    }
                    disabled={p.op === "REMOVE_HEIR"}
                    value={
                      p.op === "ADD_HEIR"
                        ? typeof p.value === "object" && p.value !== null && "name" in p.value
                          ? String((p.value as { name: string }).name)
                          : ""
                        : p.value != null
                          ? String(p.value)
                          : ""
                    }
                    onChange={(e) => {
                      const raw = e.target.value;
                      const maybeNum = Number(raw);
                      setPatches((prev) =>
                        prev.map((item, i) => {
                          if (i !== idx) {
                            return item;
                          }
                          if (item.op === "ADD_HEIR") {
                            const prevObj =
                              typeof item.value === "object" && item.value !== null
                                ? (item.value as Record<string, unknown>)
                                : {};
                            return {
                              ...item,
                              value: {
                                id: String(prevObj.id ?? `heir_added_${idx + 1}`),
                                name: raw || `Người thừa kế thêm ${idx + 1}`,
                                relation: String(prevObj.relation ?? "CHILD"),
                                status: "ALIVE",
                              },
                            };
                          }
                          return {
                            ...item,
                            value:
                              item.op === "SET_FIELD" && raw !== "" && Number.isFinite(maybeNum)
                                ? maybeNum
                                : raw,
                          };
                        })
                      );
                    }}
                    className="tabular-mono min-h-[34px] rounded-sm border border-hairline bg-canvas px-2.5 py-1 text-xs text-primary disabled:opacity-50"
                  />
                  <div className="flex justify-end">
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Xóa biến đổi What-If ${idx + 1}`}
                      onClick={() => setPatches((prev) => prev.filter((_, i) => i !== idx))}
                    >
                      <Trash2
                        className="h-3.5 w-3.5 text-danger"
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                    </Button>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex justify-end">
              <Button
                type="submit"
                variant="primary"
                size="md"
                disabled={inhLoading}
                data-testid="run-inheritance-btn"
              >
                <Calculator className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>{inhLoading ? "Đang tính phân số..." : "Giải & Kiểm chứng Bảo toàn"}</span>
              </Button>
            </div>
          </form>

          {inhLoading && <SkeletonBlock lines={5} label="Đang giải bài toán chia thừa kế" />}

          {!inhLoading && inhError && (
            <ErrorStatePanel
              title="Lỗi kiểm chứng thừa kế"
              message={inhError}
              onRetry={() => void handleRunInheritance()}
            />
          )}

          {!inhLoading && !inhError && !inhResult && (
            <EmptyStatePanel
              title="Chưa chạy kiểm chứng chia thừa kế"
              description="Bấm Giải & Kiểm chứng Bảo toàn để tính phân số chính xác và đối chiếu Điều 644 / 651 / 652 BLDS."
              actionLabel="Chạy bài mẫu ngay"
              onAction={() => void handleRunInheritance()}
            />
          )}

          {!inhLoading && inhResult && (
            <div
              data-testid="inheritance-result-panel"
              className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline pb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusPill
                    tone={inhResult.result.conservation_verified ? "success" : "danger"}
                  >
                    {inhResult.result.conservation_verified
                      ? "ĐẠT BẢO TOÀN DI SẢN 100%"
                      : "CẢNH BÁO LỆCH BẢO TOÀN"}
                  </StatusPill>
                  {inhResult.result.art_644_applied && (
                    <StatusPill tone="warning">Áp dụng Điều 644 (2/3 kỷ phần)</StatusPill>
                  )}
                  <span className="tabular-mono text-xs text-muted">
                    Phương thức: {inhResult.extraction_method} |{" "}
                    {formatLatencyMs(inhResult.latency_ms)}
                  </span>
                </div>

                {inhInputMode === "natural" && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={handleLoadExtractedIntoStructured}
                  >
                    Đưa vào khung Cấu trúc dữ kiện
                  </Button>
                )}
              </div>

              <div className="rounded-md border border-accent-border bg-accent-subtle p-3.5">
                <span className="text-xs font-medium text-accent">Di sản ròng đưa vào phân chia:</span>
                <p className="tabular-mono text-lg font-bold text-accent">
                  {formatVnd(inhResult.result.net_estate_vnd)}
                </p>
              </div>

              <div className="overflow-x-auto rounded-md border border-hairline">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-rail text-muted">
                    <tr>
                      <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                        Người hưởng di sản
                      </th>
                      <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                        Quan hệ
                      </th>
                      <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                        Phân số chính xác
                      </th>
                      <th className="border-b border-hairline px-3 py-2.5 text-right font-semibold">
                        Bù Điều 644
                      </th>
                      <th className="border-b border-hairline px-3 py-2.5 text-right font-semibold">
                        Số tiền nhận (VND)
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {(inhResult.result.allocations ?? []).map((alloc) => (
                      <tr key={alloc.heir_id} className="border-b border-hairline last:border-b-0">
                        <td className="px-3 py-2.5 font-semibold text-primary">
                          {alloc.heir_name}
                        </td>
                        <td className="px-3 py-2.5 text-secondary">{alloc.relation}</td>
                        <td className="tabular-mono px-3 py-2.5 text-accent">
                          {alloc.exact_fraction}
                        </td>
                        <td className="tabular-mono px-3 py-2.5 text-right text-secondary">
                          {formatVnd(alloc.forced_heir_644_topup_vnd ?? 0)}
                        </td>
                        <td className="tabular-mono px-3 py-2.5 text-right font-bold text-primary">
                          {formatVnd(alloc.amount_vnd)}
                        </td>
                      </tr>
                    ))}
                    {(inhResult.result.state_escheat_622_vnd ?? 0) > 0 && (
                      <tr className="border-b border-hairline last:border-b-0">
                        <td className="px-3 py-2.5 font-semibold text-primary">
                          Nhà nước (Điều 622 BLDS 2015)
                        </td>
                        <td className="px-3 py-2.5 text-secondary">
                          Tài sản không có người nhận thừa kế
                        </td>
                        <td className="tabular-mono px-3 py-2.5 text-accent">1/1</td>
                        <td className="tabular-mono px-3 py-2.5 text-right text-secondary">
                          {formatVnd(0)}
                        </td>
                        <td className="tabular-mono px-3 py-2.5 text-right font-bold text-primary">
                          {formatVnd(inhResult.result.state_escheat_622_vnd)}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>

              {(inhResult.result.steps ?? []).length > 0 && (
                <div className="space-y-1.5 rounded-md border border-hairline bg-canvas p-3.5">
                  <p className="text-xs font-semibold text-primary">Các bước giải tất định:</p>
                  <ol className="list-inside list-decimal space-y-1 text-xs leading-relaxed text-secondary">
                    {(inhResult.result.steps ?? []).map((st, idx) => (
                      <li key={idx}>{st}</li>
                    ))}
                  </ol>
                </div>
              )}

              {(inhResult.result.citations ?? []).length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {(inhResult.result.citations ?? []).map((c, idx) => {
                    const parsed = parseClausePathOrMention(c);
                    return parsed ? (
                      <button
                        key={idx}
                        type="button"
                        onClick={() =>
                          openStatute({
                            lawCode: parsed.lawCode,
                            articleNumber: parsed.articleNumber,
                            clauseNumber: parsed.clauseNumber,
                          })
                        }
                        className="min-h-[30px] rounded-sm border border-accent-border bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        {parsed.label}
                      </button>
                    ) : (
                      <StatusPill key={idx}>{c}</StatusPill>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </Tabs.Content>

        {/* TAB 2: CRIMINAL AGE */}
        <Tabs.Content value="criminal-age" className="space-y-6 focus:outline-none">
          <form
            onSubmit={(e) => void handleRunCriminalAge(e)}
            className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold text-primary">
                Kiểm chứng Độ tuổi Chịu TNHS (Điều 9, 28 tội danh Khoản 2 Điều 12 BLHS &amp; Điều
                417 BLTTHS)
              </h2>
              <div className="inline-flex gap-1 rounded-md border border-hairline bg-rail p-1">
                <Button
                  variant={crimInputMode === "natural" ? "primary" : "ghost"}
                  size="sm"
                  onClick={() => setCrimInputMode("natural")}
                >
                  Đề bài tự nhiên
                </Button>
                <Button
                  variant={crimInputMode === "structured" ? "primary" : "ghost"}
                  size="sm"
                  onClick={() => setCrimInputMode("structured")}
                >
                  Tham số ngày sinh &amp; Điều luật
                </Button>
              </div>
            </div>

            {crimInputMode === "natural" ? (
              <div className="space-y-1.5">
                <label htmlFor="crim-query-input" className="block text-xs font-medium text-primary">
                  Tình huống xác định tuổi chịu TNHS
                </label>
                <textarea
                  id="crim-query-input"
                  data-testid="crim-query-input"
                  rows={3}
                  value={crimQuery}
                  onChange={(e) => setCrimQuery(e.target.value)}
                  className="block w-full rounded-md border border-hairline bg-canvas p-3 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                />
              </div>
            ) : (
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label
                    htmlFor="crim-subject"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Tên chủ thể
                  </label>
                  <input
                    id="crim-subject"
                    type="text"
                    value={subjectName}
                    onChange={(e) => setSubjectName(e.target.value)}
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-offense-name"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Hành vi / Tội danh
                  </label>
                  <input
                    id="crim-offense-name"
                    type="text"
                    value={offenseName}
                    onChange={(e) => setOffenseName(e.target.value)}
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-offense-date"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Ngày thực hiện hành vi
                  </label>
                  <input
                    id="crim-offense-date"
                    type="date"
                    value={offenseDate}
                    onChange={(e) => setOffenseDate(e.target.value)}
                    className="min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-birth-year"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Năm sinh
                  </label>
                  <input
                    id="crim-birth-year"
                    type="number"
                    value={birthYear}
                    onChange={(e) => setBirthYear(e.target.value)}
                    className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-birth-month"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Tháng sinh (bỏ trống nếu khuyết)
                  </label>
                  <input
                    id="crim-birth-month"
                    type="number"
                    min={1}
                    max={12}
                    value={birthMonth}
                    onChange={(e) => setBirthMonth(e.target.value)}
                    className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-birth-day"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Ngày sinh (bỏ trống để áp Điều 417)
                  </label>
                  <input
                    id="crim-birth-day"
                    type="number"
                    min={1}
                    max={31}
                    value={birthDay}
                    onChange={(e) => setBirthDay(e.target.value)}
                    className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-art-blhs"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Điều BLHS 2015
                  </label>
                  <input
                    id="crim-art-blhs"
                    type="number"
                    value={offenseArticle}
                    onChange={(e) => setOffenseArticle(e.target.value)}
                    className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <label
                    htmlFor="crim-clause-blhs"
                    className="mb-1 block text-xs font-medium text-primary"
                  >
                    Khoản BLHS
                  </label>
                  <input
                    id="crim-clause-blhs"
                    type="number"
                    value={offenseClause}
                    onChange={(e) => setOffenseClause(e.target.value)}
                    className="tabular-mono min-h-[36px] w-full rounded-md border border-hairline bg-canvas px-3 py-1.5 text-xs text-primary"
                  />
                </div>
                <div>
                  <span className="mb-1 block text-xs font-medium text-primary">
                    Loại tội phạm (Điều 9)
                  </span>
                  <RadixSelectField
                    value={crimSeverity}
                    onValueChange={setCrimSeverity}
                    options={SEVERITY_OPTIONS}
                    ariaLabel="Chọn phân loại tội phạm Điều 9"
                    className="w-full"
                  />
                </div>
                <label className="inline-flex items-center gap-2 text-xs font-medium text-primary sm:col-span-3">
                  <input
                    type="checkbox"
                    checked={isIntentional}
                    onChange={(e) => setIsIntentional(e.target.checked)}
                    className="h-4 w-4 rounded border-hairline text-accent"
                  />
                  <span>Lỗi cố ý (is_intentional)</span>
                </label>
              </div>
            )}

            <div className="flex justify-end">
              <Button
                type="submit"
                variant="primary"
                size="md"
                disabled={crimLoading}
                data-testid="run-criminal-age-btn"
              >
                <Scale className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>{crimLoading ? "Đang đối chiếu..." : "Kiểm chứng Độ tuổi TNHS"}</span>
              </Button>
            </div>
          </form>

          {crimLoading && <SkeletonBlock lines={4} label="Đang đối chiếu độ tuổi chịu TNHS" />}

          {!crimLoading && crimError && (
            <ErrorStatePanel
              title="Lỗi kiểm chứng độ tuổi TNHS"
              message={crimError}
              onRetry={() => void handleRunCriminalAge()}
            />
          )}

          {!crimLoading && !crimError && !crimResult && (
            <EmptyStatePanel
              title="Chưa chạy kiểm chứng độ tuổi TNHS"
              description="Đối chiếu chính xác danh mục 28 điều luật tại Khoản 2 Điều 12 BLHS và nguyên tắc có lợi cho người bị buộc tội tại Điều 417 BLTTHS."
              actionLabel="Chạy bài mẫu ngay"
              onAction={() => void handleRunCriminalAge()}
            />
          )}

          {!crimLoading && crimResult && (
            <div
              data-testid="criminal-age-result-panel"
              className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-3">
                <StatusPill
                  tone={
                    crimResult.result.liable_for_criminal_responsibility ? "warning" : "success"
                  }
                >
                  {crimResult.conclusion}
                </StatusPill>
                <span className="tabular-mono text-xs text-muted">
                  Phương thức: {crimResult.extraction_method} |{" "}
                  {formatLatencyMs(crimResult.latency_ms)}
                </span>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Tuổi pháp lý tính được</span>
                  <p className="tabular-mono mt-1 text-base font-bold text-primary">
                    {formatScoreSafe(crimResult.result.age_years, 2)} tuổi
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Điều 417 BLTTHS</span>
                  <p className="mt-1 text-xs font-semibold text-primary">
                    {crimResult.result.art_417_applied
                      ? crimResult.result.art_417_rule ?? "Đã áp dụng ngày cuối tháng/năm"
                      : "Có đủ ngày tháng năm sinh"}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Phân loại Điều 9 BLHS</span>
                  <p className="tabular-mono mt-1 text-xs font-semibold text-primary">
                    {crimResult.result.severity_resolved}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Danh mục 28 tội K2 Đ12</span>
                  <p className="mt-1 text-xs font-semibold text-primary">
                    {crimResult.result.in_art_12_clause_2_catalog
                      ? "Thuộc danh mục 28 tội"
                      : "Không thuộc danh mục"}
                  </p>
                </div>
              </div>

              <p className="legal-prose whitespace-pre-line rounded-md border border-hairline bg-rail p-4 text-sm text-primary">
                {crimResult.result.reasoning_summary}
              </p>

              {(crimResult.result.applicable_articles ?? []).length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {(crimResult.result.applicable_articles ?? []).map((artStr, idx) => {
                    const parsed = parseClausePathOrMention(artStr);
                    return parsed ? (
                      <button
                        key={idx}
                        type="button"
                        onClick={() =>
                          openStatute({
                            lawCode: parsed.lawCode,
                            articleNumber: parsed.articleNumber,
                            clauseNumber: parsed.clauseNumber,
                          })
                        }
                        className="min-h-[30px] rounded-sm border border-accent-border bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        {parsed.label}
                      </button>
                    ) : (
                      <StatusPill key={idx}>{artStr}</StatusPill>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </Tabs.Content>

        {/* TAB 3: GUARDRAIL */}
        <Tabs.Content value="guardrail" className="space-y-6 focus:outline-none">
          <form
            onSubmit={(e) => void handleRunGuardrail(e)}
            className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
          >
            <div>
              <h2 className="text-base font-semibold text-primary">
                Kiểm toán Trích dẫn Pháp luật, Hiệu lực Thời gian &amp; Rò rỉ CJK
              </h2>
              <p className="text-xs text-muted">
                Xác thực tồn tại cấp Điều - Khoản - Điểm trong dưới 10ms trực tiếp trên chỉ mục
                Kho Luật 2026.
              </p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="guardrail-text-input" className="block text-xs font-medium text-primary">
                Đoạn văn bản hoặc câu trả lời pháp lý cần kiểm toán
              </label>
              <textarea
                id="guardrail-text-input"
                data-testid="guardrail-text-input"
                rows={4}
                value={guardText}
                onChange={(e) => setGuardText(e.target.value)}
                className="block w-full rounded-md border border-hairline bg-canvas p-3 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <div className="flex justify-end">
              <Button
                type="submit"
                variant="primary"
                size="md"
                disabled={guardLoading}
                data-testid="run-guardrail-btn"
              >
                <ShieldCheck className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>{guardLoading ? "Đang kiểm toán..." : "Chạy Guardrail Audit"}</span>
              </Button>
            </div>
          </form>

          {guardLoading && <SkeletonBlock lines={4} label="Đang chạy kiểm toán Guardrail" />}

          {!guardLoading && guardError && (
            <ErrorStatePanel
              title="Lỗi chạy Guardrail"
              message={guardError}
              onRetry={() => void handleRunGuardrail()}
            />
          )}

          {!guardLoading && !guardError && !guardResult && (
            <EmptyStatePanel
              title="Chưa chạy kiểm toán văn bản"
              description="Bấm Chạy Guardrail Audit để kiểm tra độ chính xác trích dẫn và phát hiện văn bản hết hiệu lực."
              actionLabel="Kiểm toán đoạn mẫu ngay"
              onAction={() => void handleRunGuardrail()}
            />
          )}

          {!guardLoading && guardResult && (
            <div
              data-testid="guardrail-result-panel"
              className="space-y-4 rounded-lg border border-hairline bg-surface p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusPill
                    tone={guardResult.guardrail.severe_violation ? "danger" : "success"}
                  >
                    {guardResult.guardrail.severe_violation
                      ? "PHÁT HIỆN VI PHẠM NGHIÊM TRỌNG"
                      : "KIỂM TOÁN HỢP LỆ"}
                  </StatusPill>
                  <StatusPill
                    tone={guardResult.guardrail.has_cjk_leak ? "danger" : "success"}
                  >
                    {guardResult.guardrail.has_cjk_leak ? "Có rò rỉ CJK" : "0% Rò rỉ CJK"}
                  </StatusPill>
                </div>
                <span className="tabular-mono text-xs font-semibold text-accent">
                  Thời gian xử lý: {formatLatencyMs(guardResult.guardrail.latency_ms)}
                </span>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Tổng trích dẫn</span>
                  <p className="tabular-mono mt-1 text-base font-bold text-primary">
                    {guardResult.guardrail.total_citations}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Đang hiệu lực (ACTIVE)</span>
                  <p className="tabular-mono mt-1 text-base font-bold text-success">
                    {guardResult.guardrail.verified_active_count}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Cảnh báo Hết hiệu lực</span>
                  <p className="tabular-mono mt-1 text-base font-bold text-warning">
                    {guardResult.guardrail.warn_superseded_count}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-canvas p-3">
                  <span className="text-xs text-muted">Độ chính xác (Precision)</span>
                  <p className="tabular-mono mt-1 text-base font-bold text-primary">
                    {formatScoreSafe(guardResult.guardrail.precision * 100, 1)}%
                  </p>
                </div>
              </div>

              {(guardResult.guardrail.superseded_warnings ?? []).length > 0 && (
                <div className="space-y-1 rounded-md border border-warning-border bg-warning-bg p-3.5 text-xs text-primary">
                  <p className="font-semibold text-warning">Cảnh báo hiệu lực thời gian:</p>
                  <ul className="list-inside list-disc space-y-1">
                    {(guardResult.guardrail.superseded_warnings ?? []).map((w, idx) => (
                      <li key={idx}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

              {(guardResult.citations ?? []).length === 0 ? (
                <div className="flex items-center gap-2 rounded-md border border-hairline bg-rail p-3 text-xs text-secondary">
                  <CheckCircle2 className="h-4 w-4 text-muted" strokeWidth={1.5} aria-hidden="true" />
                  <span>Không phát hiện trích dẫn điều luật cụ thể trong đoạn văn bản.</span>
                </div>
              ) : (
                <div className="overflow-x-auto rounded-md border border-hairline">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead className="bg-rail text-muted">
                      <tr>
                        <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                          Cụm trích dẫn gốc
                        </th>
                        <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                          Phân loại
                        </th>
                        <th className="border-b border-hairline px-3 py-2.5 font-semibold">
                          Chi tiết đối chiếu
                        </th>
                        <th className="border-b border-hairline px-3 py-2.5 text-right font-semibold">
                          Thao tác
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {(guardResult.citations ?? []).map((cit, idx) => (
                        <tr key={idx} className="border-b border-hairline last:border-b-0">
                          <td className="px-3 py-2.5 font-medium text-primary">
                            {cit.raw_mention}
                          </td>
                          <td className="px-3 py-2.5">
                            <StatusPill
                              tone={
                                cit.status === "VERIFIED_ACTIVE"
                                  ? "success"
                                  : cit.status === "WARN_SUPERSEDED"
                                    ? "warning"
                                    : cit.status === "EXTERNAL_STATUTE"
                                      ? "neutral"
                                      : "danger"
                              }
                            >
                              {cit.status}
                            </StatusPill>
                          </td>
                          <td className="px-3 py-2.5 text-secondary">{cit.detail}</td>
                          <td className="px-3 py-2.5 text-right">
                            {cit.law_code && cit.article_number ? (
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={() =>
                                  openStatute({
                                    lawCode: cit.law_code as string,
                                    articleNumber: cit.article_number as number,
                                    clauseNumber: cit.clause_number,
                                    pointLetter: cit.point_letter,
                                  })
                                }
                              >
                                Mở Điều {cit.article_number}
                              </Button>
                            ) : (
                              <span className="text-muted">--</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </Tabs.Content>
      </Tabs.Root>
    </div>
  );
}
