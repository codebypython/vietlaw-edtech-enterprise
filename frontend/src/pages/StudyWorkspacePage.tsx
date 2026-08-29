import * as Dialog from "@radix-ui/react-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import {
  CheckCircle2,
  Eye,
  FileUp,
  History,
  PencilLine,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  sessionsApi,
  studyApi,
  verifiersApi,
  type CriminalAgeInput,
  type ExtractedQuestionItem,
  type GuardrailAuditResult,
  type InheritanceCaseStateInput,
  type SessionSummary,
  type StudyMessageItem,
  type StudyMode,
} from "../api/endpoints";
import type {
  SseRetrievalProvenance,
  SseSymbolicAnchor,
  SseTelemetry,
} from "../api/sse";
import { DocumentUploadPanel } from "../components/study/DocumentUploadPanel";
import {
  ProvenanceInspector,
  type InspectedTurnData,
} from "../components/study/ProvenanceInspector";
import { SessionSidebar } from "../components/study/SessionSidebar";
import { StudentDraftGraderPanel } from "../components/study/StudentDraftGraderPanel";
import { LegalMarkdown } from "../components/ui/LegalMarkdown";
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
  buildStatuteLabel,
  parseClausePathOrMention,
  type StatuteReference,
} from "../lib/citations";

interface ConversationTurnPair {
  userTurnIndex: number;
  userContent: string;
  assistantContent: string;
  reasoningTrace: string;
  provenance: SseRetrievalProvenance | null;
  symbolicAnchor: SseSymbolicAnchor | null;
  citationAudit: GuardrailAuditResult | null;
  telemetry: SseTelemetry | null;
  wasRepaired: boolean;
  repairReason: string | null;
  isStreaming: boolean;
  persisted: boolean;
  errorMessage: string | null;
}

const ARCHETYPE_OPTIONS = [
  { value: "AUTO", label: "Tự động nhận diện (AUTO)" },
  { value: "CIVIL_INHERIT", label: "Chia thừa kế BLDS (CIVIL_INHERIT)" },
  { value: "VPPL_ELEMENTS", label: "Cấu thành VPPL (VPPL_ELEMENTS)" },
  { value: "CRIMINAL_AGE", label: "Độ tuổi chịu TNHS (CRIMINAL_AGE)" },
  { value: "QPPL_STRUCTURE", label: "Cơ cấu Quy phạm PL (QPPL_STRUCTURE)" },
  { value: "QHPL_STRUCTURE", label: "Quan hệ Pháp luật (QHPL_STRUCTURE)" },
  { value: "TRUE_FALSE", label: "Nhận định Đúng / Sai (TRUE_FALSE)" },
];

const SAMPLE_PROMPTS: ReadonlyArray<{ label: string; mode: StudyMode; archetype: string; prompt: string }> = [
  {
    label: "Giải bài toán Thừa kế BLDS 2015",
    mode: "EXAM_BAREM_SOLVER",
    archetype: "CIVIL_INHERIT",
    prompt:
      "Ông A và bà B là vợ chồng hợp pháp có tài sản chung 1,8 tỷ đồng, có 2 con chung là anh C (25 tuổi) và cháu D (15 tuổi). Năm 2025 ông A qua đời để lại di chúc hợp pháp cho anh C hưởng toàn bộ di sản của mình. Hãy chia di sản thừa kế của ông A theo Bộ luật Dân sự 2015.",
  },
  {
    label: "Đối chiếu Độ tuổi TNHS Điều 12 & 417",
    mode: "EXAM_BAREM_SOLVER",
    archetype: "CRIMINAL_AGE",
    prompt:
      "Nguyễn Văn M sinh tháng 5 năm 2010 (không rõ ngày sinh). Ngày 20/05/2025, M cố ý thực hiện hành vi cướp giật tài sản theo Khoản 1 Điều 171 BLHS 2015. Hỏi M có phải chịu trách nhiệm hình sự không?",
  },
  {
    label: "Tra cứu Hiệu lực Nghị định 282/2025",
    mode: "FLEXIBLE_LEGAL_QA",
    archetype: "AUTO",
    prompt:
      "Phân tích quy định xử phạt hành chính hành vi gây mất trật tự công cộng năm 2026 và tình trạng hiệu lực của Nghị định 144/2021/NĐ-CP so với Nghị định 282/2025/NĐ-CP.",
  },
];

function groupMessagesToTurnPairs(messages: StudyMessageItem[]): ConversationTurnPair[] {
  const pairs: ConversationTurnPair[] = [];
  let i = 0;
  while (i < messages.length) {
    const current = messages[i];
    if (current.role === "user") {
      const next = messages[i + 1];
      const hasAssistant = next && next.role === "assistant";
      const prov = hasAssistant
        ? (next.provenance as SseRetrievalProvenance | undefined) ?? null
        : null;
      const telem = hasAssistant
        ? (next.telemetry as SseTelemetry | undefined) ?? null
        : null;
      pairs.push({
        userTurnIndex: current.turn_index,
        userContent: current.content,
        assistantContent: hasAssistant ? next.content : "",
        reasoningTrace: hasAssistant ? next.reasoning_trace ?? "" : "",
        provenance: prov,
        symbolicAnchor: null,
        citationAudit: null,
        telemetry: telem,
        wasRepaired: Boolean(telem?.was_repaired),
        repairReason: telem?.was_repaired ? "guardrail_severe_violation_repair" : null,
        isStreaming: false,
        persisted: Boolean(hasAssistant),
        errorMessage: null,
      });
      i += hasAssistant ? 2 : 1;
    } else {
      i += 1;
    }
  }
  return pairs;
}

function collectTurnCitations(turn: ConversationTurnPair): StatuteReference[] {
  const refs: StatuteReference[] = [];
  const seen = new Set<string>();

  const pushRef = (ref: StatuteReference) => {
    const key = `${ref.lawCode}:${ref.articleNumber}`;
    if (!seen.has(key)) {
      seen.add(key);
      refs.push(ref);
    }
  };

  for (const c of turn.citationAudit?.citations ?? []) {
    if (
      c.law_code &&
      c.article_number &&
      (c.status === "VERIFIED_ACTIVE" || c.status === "WARN_SUPERSEDED")
    ) {
      pushRef({
        lawCode: c.law_code,
        articleNumber: c.article_number,
        clauseNumber: c.clause_number,
        pointLetter: c.point_letter,
        label: buildStatuteLabel({
          lawCode: c.law_code,
          articleNumber: c.article_number,
          clauseNumber: c.clause_number,
          pointLetter: c.point_letter,
        }),
      });
    }
  }

  for (const raw of turn.symbolicAnchor?.citations ?? []) {
    const parsed = parseClausePathOrMention(raw);
    if (parsed) {
      pushRef(parsed);
    }
  }

  for (const hit of turn.provenance?.corpus_hits ?? []) {
    pushRef({
      lawCode: hit.law_code,
      articleNumber: hit.article_number,
      clauseNumber: hit.clause_number,
      pointLetter: hit.point_letter,
      label: buildStatuteLabel({
        lawCode: hit.law_code,
        articleNumber: hit.article_number,
        clauseNumber: hit.clause_number,
        pointLetter: hit.point_letter,
      }),
    });
  }

  return refs;
}

export function StudyWorkspacePage() {
  const { sessionId } = useParams<{ sessionId?: string }>();
  const navigate = useNavigate();
  const { openStatute } = useStatuteDrawer();

  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionsTotal, setSessionsTotal] = useState(0);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const [loadingMoreSessions, setLoadingMoreSessions] = useState(false);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [sessionSearch, setSessionSearch] = useState("");

  const [studyMode, setStudyMode] = useState<StudyMode>("EXAM_BAREM_SOLVER");
  const [archetypeMode, setArchetypeMode] = useState<string>("AUTO");
  const [asOfDate, setAsOfDate] = useState<string>("");

  const [turnPairs, setTurnPairs] = useState<ConversationTurnPair[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [promptInput, setPromptInput] = useState("");
  const [isStreamingGlobal, setIsStreamingGlobal] = useState(false);

  const [showUploadPanel, setShowUploadPanel] = useState(false);
  const [graderPrefillQuestion, setGraderPrefillQuestion] = useState<string>("");
  const [graderPrefillArchetype, setGraderPrefillArchetype] = useState<string>("AUTO");

  const [editingTurnIndex, setEditingTurnIndex] = useState<number | null>(null);
  const [editingText, setEditingText] = useState<string>("");

  const [inspectedTurnIndex, setInspectedTurnIndex] = useState<number | null>(null);
  const [mobileSessionsOpen, setMobileSessionsOpen] = useState(false);
  const [mobileXrayOpen, setMobileXrayOpen] = useState(false);

  const streamingSessionIdRef = useRef<string | null>(null);
  const hydratedTurnKeysRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const mqMd = window.matchMedia("(min-width: 768px)");
    const mqLg = window.matchMedia("(min-width: 1024px)");
    const onMdChange = (e: MediaQueryListEvent) => {
      if (e.matches) {
        setMobileSessionsOpen(false);
      }
    };
    const onLgChange = (e: MediaQueryListEvent) => {
      if (e.matches) {
        setMobileXrayOpen(false);
      }
    };
    mqMd.addEventListener("change", onMdChange);
    mqLg.addEventListener("change", onLgChange);
    return () => {
      mqMd.removeEventListener("change", onMdChange);
      mqLg.removeEventListener("change", onLgChange);
    };
  }, []);

  const loadSessions = useCallback(async (qValue?: string) => {
    setSessionsLoading(true);
    setSessionsError(null);
    try {
      const res = await sessionsApi.list({
        q: (qValue ?? "").trim() || undefined,
        limit: 60,
        offset: 0,
      });
      setSessions(res.items);
      setSessionsTotal(res.total);
    } catch (err) {
      setSessionsError(
        err instanceof Error ? err.message : "Không thể tải danh sách phiên học tập."
      );
    } finally {
      setSessionsLoading(false);
    }
  }, []);

  const handleLoadMoreSessions = useCallback(async () => {
    if (loadingMoreSessions || sessions.length >= sessionsTotal) {
      return;
    }
    setLoadingMoreSessions(true);
    try {
      const res = await sessionsApi.list({
        q: sessionSearch.trim() || undefined,
        limit: 60,
        offset: sessions.length,
      });
      setSessions((prev) => {
        const existingIds = new Set(prev.map((s) => s.id));
        const extra = res.items.filter((s) => !existingIds.has(s.id));
        return [...prev, ...extra];
      });
      setSessionsTotal(res.total);
    } catch (err) {
      setSessionsError(
        err instanceof Error ? err.message : "Không thể tải thêm phiên học tập."
      );
    } finally {
      setLoadingMoreSessions(false);
    }
  }, [loadingMoreSessions, sessionSearch, sessions.length, sessionsTotal]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadSessions(sessionSearch);
    }, 180);
    return () => window.clearTimeout(timer);
  }, [sessionSearch, loadSessions]);

  const loadSessionDetail = useCallback(async (targetId: string) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const detail = await sessionsApi.getDetail(targetId);
      if (
        detail.study_mode === "EXAM_BAREM_SOLVER" ||
        detail.study_mode === "STUDENT_DRAFT_GRADER" ||
        detail.study_mode === "FLEXIBLE_LEGAL_QA"
      ) {
        setStudyMode(detail.study_mode);
      }
      const pairs = groupMessagesToTurnPairs(detail.messages ?? []);
      hydratedTurnKeysRef.current.clear();
      setTurnPairs(pairs);
      if (pairs.length > 0) {
        setInspectedTurnIndex(pairs[pairs.length - 1].userTurnIndex);
      } else {
        setInspectedTurnIndex(null);
      }
    } catch (err) {
      setDetailError(
        err instanceof Error ? err.message : "Không thể tải nội dung phiên học tập."
      );
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!sessionId) {
      if (!streamingSessionIdRef.current) {
        setTurnPairs([]);
        setDetailError(null);
        setInspectedTurnIndex(null);
      }
      return;
    }
    if (streamingSessionIdRef.current === sessionId) {
      return;
    }
    void loadSessionDetail(sessionId);
  }, [sessionId, loadSessionDetail]);

  // Lazily hydrate citationAudit & symbolicAnchor on reload for whichever turn is inspected
  useEffect(() => {
    if (!sessionId || turnPairs.length === 0) {
      return;
    }
    const target =
      turnPairs.find((t) => t.userTurnIndex === inspectedTurnIndex) ??
      turnPairs[turnPairs.length - 1];
    if (!target || target.isStreaming) {
      return;
    }

    const auditKey = `${sessionId}:${target.userTurnIndex}:audit`;
    if (!target.citationAudit && target.assistantContent.trim() && !hydratedTurnKeysRef.current.has(auditKey)) {
      hydratedTurnKeysRef.current.add(auditKey);
      void verifiersApi
        .verifyGuardrail({ text: target.assistantContent })
        .then((auditRes) => {
          setTurnPairs((prev) =>
            prev.map((tp) =>
              tp.userTurnIndex === target.userTurnIndex && !tp.citationAudit
                ? { ...tp, citationAudit: auditRes.guardrail }
                : tp
            )
          );
        })
        .catch(() => {
          hydratedTurnKeysRef.current.delete(auditKey);
        });
    }

    const anchorKey = `${sessionId}:${target.userTurnIndex}:anchor`;
    const snap = target.provenance?.state_snapshot_after as Record<string, unknown> | undefined;
    if (!target.symbolicAnchor && snap && !hydratedTurnKeysRef.current.has(anchorKey)) {
      if (snap.inheritance_state && typeof snap.inheritance_state === "object") {
        hydratedTurnKeysRef.current.add(anchorKey);
        void verifiersApi
          .verifyInheritance({
            case_state: snap.inheritance_state as InheritanceCaseStateInput,
          })
          .then((inhRes) => {
            const reconstructed: SseSymbolicAnchor = {
              mode: "CIVIL_INHERIT",
              extraction_method:
                typeof snap.extraction_method === "string"
                  ? snap.extraction_method
                  : inhRes.extraction_method,
              verdict: `Di sản ròng: ${inhRes.result.net_estate_vnd.toLocaleString("en-US")} đ | Bảo toàn: ${
                inhRes.result.conservation_verified ? "ĐẠT" : "LỖI"
              }`,
              net_estate_vnd: inhRes.result.net_estate_vnd,
              art_644_applied: inhRes.result.art_644_applied,
              structured_table: (inhRes.result.allocations ?? []).map((a) => ({
                heir_id: a.heir_id,
                heir_name: a.heir_name,
                relation: a.relation,
                exact_fraction: a.exact_fraction,
                amount_vnd: a.amount_vnd,
                forced_heir_644_topup_vnd: a.forced_heir_644_topup_vnd,
              })),
              citations: inhRes.result.citations,
            };
            setTurnPairs((prev) =>
              prev.map((tp) =>
                tp.userTurnIndex === target.userTurnIndex && !tp.symbolicAnchor
                  ? { ...tp, symbolicAnchor: reconstructed }
                  : tp
              )
            );
          })
          .catch(() => {
            hydratedTurnKeysRef.current.delete(anchorKey);
          });
      } else if (snap.criminal_input && typeof snap.criminal_input === "object") {
        hydratedTurnKeysRef.current.add(anchorKey);
        void verifiersApi
          .verifyCriminalAge({
            structured_input: snap.criminal_input as CriminalAgeInput,
          })
          .then((crimRes) => {
            const reconstructed: SseSymbolicAnchor = {
              mode: "CRIMINAL_AGE",
              extraction_method:
                typeof snap.extraction_method === "string"
                  ? snap.extraction_method
                  : crimRes.extraction_method,
              verdict: crimRes.conclusion,
              structured_table: [
                {
                  subject_name: crimRes.result.subject_name,
                  age_years: crimRes.result.age_years,
                  severity: crimRes.result.severity_resolved,
                  in_art_12_clause_2_catalog: crimRes.result.in_art_12_clause_2_catalog,
                  liable: crimRes.result.liable_for_criminal_responsibility,
                },
              ],
              citations: crimRes.result.applicable_articles,
            };
            setTurnPairs((prev) =>
              prev.map((tp) =>
                tp.userTurnIndex === target.userTurnIndex && !tp.symbolicAnchor
                  ? { ...tp, symbolicAnchor: reconstructed }
                  : tp
              )
            );
          })
          .catch(() => {
            hydratedTurnKeysRef.current.delete(anchorKey);
          });
      }
    }
  }, [sessionId, inspectedTurnIndex, turnPairs]);

  const handleSelectSession = (id: string) => {
    setMobileSessionsOpen(false);
    setEditingTurnIndex(null);
    navigate(`/chat/${id}`);
  };

  const handleCreateNewSession = () => {
    setMobileSessionsOpen(false);
    setEditingTurnIndex(null);
    streamingSessionIdRef.current = null;
    setTurnPairs([]);
    setInspectedTurnIndex(null);
    setPromptInput("");
    navigate("/chat");
  };

  const handleTogglePin = async (sess: SessionSummary) => {
    const updated = await sessionsApi.update(sess.id, {
      is_pinned: !sess.is_pinned,
    });
    setSessions((prev) => {
      const next = prev.map((item) => (item.id === updated.id ? updated : item));
      return [...next].sort((a, b) => {
        if (a.is_pinned !== b.is_pinned) {
          return a.is_pinned ? -1 : 1;
        }
        return b.updated_at.localeCompare(a.updated_at);
      });
    });
  };

  const handleRenameSession = async (targetId: string, newTitle: string) => {
    const updated = await sessionsApi.update(targetId, { title: newTitle });
    setSessions((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
  };

  const handleDeleteSession = async (targetId: string) => {
    await sessionsApi.remove(targetId);
    setSessions((prev) => prev.filter((item) => item.id !== targetId));
    setSessionsTotal((prev) => Math.max(0, prev - 1));
    if (sessionId === targetId) {
      streamingSessionIdRef.current = null;
      setTurnPairs([]);
      setInspectedTurnIndex(null);
      navigate("/chat", { replace: true });
    }
  };

  const runChatStream = useCallback(
    async (rawQuery: string, existingSessionId: string | null) => {
      const trimmed = rawQuery.trim();
      if (trimmed.length < 2 || isStreamingGlobal) {
        return;
      }

      const optimisticTurnIndex =
        turnPairs.length > 0 ? turnPairs[turnPairs.length - 1].userTurnIndex + 2 : 0;

      const placeholder: ConversationTurnPair = {
        userTurnIndex: optimisticTurnIndex,
        userContent: trimmed,
        assistantContent: "",
        reasoningTrace: "",
        provenance: null,
        symbolicAnchor: null,
        citationAudit: null,
        telemetry: null,
        wasRepaired: false,
        repairReason: null,
        isStreaming: true,
        persisted: false,
        errorMessage: null,
      };

      setIsStreamingGlobal(true);
      setInspectedTurnIndex(optimisticTurnIndex);
      setTurnPairs((prev) => [...prev, placeholder]);

      let activeTurnIdx = optimisticTurnIndex;
      let resolvedSessionId = existingSessionId;

      const updateActiveTurn = (
        updater: (prevTurn: ConversationTurnPair) => ConversationTurnPair
      ) => {
        setTurnPairs((prev) =>
          prev.map((t) => (t.userTurnIndex === activeTurnIdx ? updater(t) : t))
        );
      };

      try {
        await studyApi.chatStream(
          {
            session_id: existingSessionId,
            query: trimmed,
            study_mode: studyMode,
            archetype_mode: archetypeMode,
            stream: true,
            enable_self_repair: true,
            as_of_date: asOfDate || null,
          },
          {
            onSessionMeta: (meta) => {
              resolvedSessionId = meta.session_id;
              streamingSessionIdRef.current = meta.session_id;
              if (meta.turn_index !== activeTurnIdx) {
                const oldIdx = activeTurnIdx;
                activeTurnIdx = meta.turn_index;
                setInspectedTurnIndex(meta.turn_index);
                setTurnPairs((prev) =>
                  prev.map((t) =>
                    t.userTurnIndex === oldIdx ? { ...t, userTurnIndex: meta.turn_index } : t
                  )
                );
              }
            },
            onProvenance: (prov) => {
              updateActiveTurn((t) => ({ ...t, provenance: prov }));
            },
            onSymbolicAnchor: (anchor) => {
              updateActiveTurn((t) => ({ ...t, symbolicAnchor: anchor }));
            },
            onThinkDelta: (delta) => {
              updateActiveTurn((t) => ({
                ...t,
                reasoningTrace: t.reasoningTrace + delta,
              }));
            },
            onAnswerDelta: (delta) => {
              updateActiveTurn((t) => ({
                ...t,
                assistantContent: t.assistantContent + delta,
              }));
            },
            onCitationAudit: (audit) => {
              updateActiveTurn((t) => ({ ...t, citationAudit: audit }));
            },
            onAnswerReplace: (rep) => {
              updateActiveTurn((t) => ({
                ...t,
                assistantContent: rep.answer,
                wasRepaired: true,
                repairReason: rep.reason,
              }));
            },
            onDone: (done) => {
              resolvedSessionId = done.session_id;
              updateActiveTurn((t) => ({
                ...t,
                isStreaming: false,
                persisted: true,
                telemetry: done.telemetry,
                wasRepaired: t.wasRepaired || Boolean(done.telemetry?.was_repaired),
              }));
            },
            onError: (sseErr) => {
              updateActiveTurn((t) => ({
                ...t,
                isStreaming: false,
                errorMessage: sseErr.message || "Luồng xử lý LLM gặp sự cố.",
              }));
            },
          }
        );

        if (resolvedSessionId && resolvedSessionId !== sessionId) {
          navigate(`/chat/${resolvedSessionId}`, { replace: true });
        }
        await loadSessions(sessionSearch);
      } catch (err) {
        const msg =
          err instanceof Error
            ? err.message
            : "Yêu cầu gửi câu hỏi thất bại. Vui lòng bấm Thử lại.";
        updateActiveTurn((t) => ({
          ...t,
          isStreaming: false,
          errorMessage: msg,
        }));
      } finally {
        streamingSessionIdRef.current = null;
        setIsStreamingGlobal(false);
      }
    },
    [
      archetypeMode,
      asOfDate,
      isStreamingGlobal,
      loadSessions,
      navigate,
      sessionId,
      sessionSearch,
      studyMode,
      turnPairs,
    ]
  );

  const runRegenerateTurn = useCallback(
    async (targetTurnIndex: number, editedPrompt: string | null) => {
      if (!sessionId || isStreamingGlobal) {
        return;
      }
      const targetPair = turnPairs.find((t) => t.userTurnIndex === targetTurnIndex);
      const effectiveText = (editedPrompt ?? targetPair?.userContent ?? "").trim();
      if (effectiveText.length < 2) {
        return;
      }

      setEditingTurnIndex(null);
      setIsStreamingGlobal(true);
      streamingSessionIdRef.current = sessionId;
      setInspectedTurnIndex(targetTurnIndex);

      const freshTurn: ConversationTurnPair = {
        userTurnIndex: targetTurnIndex,
        userContent: effectiveText,
        assistantContent: "",
        reasoningTrace: "",
        provenance: null,
        symbolicAnchor: null,
        citationAudit: null,
        telemetry: null,
        wasRepaired: false,
        repairReason: null,
        isStreaming: true,
        persisted: false,
        errorMessage: null,
      };

      setTurnPairs((prev) => [
        ...prev.filter((t) => t.userTurnIndex < targetTurnIndex),
        freshTurn,
      ]);

      let activeRegenIdx = targetTurnIndex;
      const updateRegenTurn = (
        updater: (prevTurn: ConversationTurnPair) => ConversationTurnPair
      ) => {
        setTurnPairs((prev) =>
          prev.map((t) => (t.userTurnIndex === activeRegenIdx ? updater(t) : t))
        );
      };

      try {
        await sessionsApi.regenerateStream(
          sessionId,
          targetTurnIndex,
          {
            content: editedPrompt !== null ? effectiveText : null,
            study_mode: studyMode,
            archetype_mode: archetypeMode,
            stream: true,
            enable_self_repair: true,
          },
          {
            onSessionMeta: (meta) => {
              if (meta.turn_index !== activeRegenIdx) {
                const oldIdx = activeRegenIdx;
                activeRegenIdx = meta.turn_index;
                setInspectedTurnIndex(meta.turn_index);
                setTurnPairs((prev) =>
                  prev.map((t) =>
                    t.userTurnIndex === oldIdx ? { ...t, userTurnIndex: meta.turn_index } : t
                  )
                );
              }
            },
            onProvenance: (prov) => {
              updateRegenTurn((t) => ({ ...t, provenance: prov }));
            },
            onSymbolicAnchor: (anchor) => {
              updateRegenTurn((t) => ({ ...t, symbolicAnchor: anchor }));
            },
            onThinkDelta: (delta) => {
              updateRegenTurn((t) => ({
                ...t,
                reasoningTrace: t.reasoningTrace + delta,
              }));
            },
            onAnswerDelta: (delta) => {
              updateRegenTurn((t) => ({
                ...t,
                assistantContent: t.assistantContent + delta,
              }));
            },
            onCitationAudit: (audit) => {
              updateRegenTurn((t) => ({ ...t, citationAudit: audit }));
            },
            onAnswerReplace: (rep) => {
              updateRegenTurn((t) => ({
                ...t,
                assistantContent: rep.answer,
                wasRepaired: true,
                repairReason: rep.reason,
              }));
            },
            onDone: (done) => {
              updateRegenTurn((t) => ({
                ...t,
                isStreaming: false,
                persisted: true,
                telemetry: done.telemetry,
                wasRepaired: t.wasRepaired || Boolean(done.telemetry?.was_repaired),
              }));
            },
            onError: (sseErr) => {
              updateRegenTurn((t) => ({
                ...t,
                isStreaming: false,
                errorMessage: sseErr.message || "Không thể sinh lại câu trả lời.",
              }));
            },
          }
        );
        await loadSessions(sessionSearch);
      } catch (err) {
        updateRegenTurn((t) => ({
          ...t,
          isStreaming: false,
          errorMessage:
            err instanceof Error ? err.message : "Sinh lại tại chỗ thất bại.",
        }));
      } finally {
        streamingSessionIdRef.current = null;
        setIsStreamingGlobal(false);
      }
    },
    [archetypeMode, isStreamingGlobal, loadSessions, sessionId, sessionSearch, studyMode, turnPairs]
  );

  const handleRetryTurn = (turn: ConversationTurnPair) => {
    if (turn.persisted && sessionId) {
      void runRegenerateTurn(turn.userTurnIndex, null);
      return;
    }
    setTurnPairs((prev) => prev.filter((t) => t.userTurnIndex !== turn.userTurnIndex));
    void runChatStream(turn.userContent, sessionId ?? null);
  };

  const handleComposerSubmit = (e: FormEvent) => {
    e.preventDefault();
    const q = promptInput.trim();
    if (q.length < 2 || isStreamingGlobal) {
      return;
    }
    setPromptInput("");
    void runChatStream(q, sessionId ?? null);
  };

  const handleUseExtractedForSolver = (item: ExtractedQuestionItem) => {
    setStudyMode("EXAM_BAREM_SOLVER");
    setArchetypeMode(item.detected_archetype || "AUTO");
    setPromptInput(item.full_prompt);
    setShowUploadPanel(false);
  };

  const handleUseExtractedForGrader = (item: ExtractedQuestionItem) => {
    setGraderPrefillQuestion(item.full_prompt);
    setGraderPrefillArchetype(item.detected_archetype || "AUTO");
    setStudyMode("STUDENT_DRAFT_GRADER");
    setShowUploadPanel(false);
  };

  const inspectedData = useMemo<InspectedTurnData | null>(() => {
    if (turnPairs.length === 0) {
      return null;
    }
    const chosen =
      turnPairs.find((t) => t.userTurnIndex === inspectedTurnIndex) ??
      turnPairs[turnPairs.length - 1];
    return {
      turnIndex: chosen.userTurnIndex,
      provenance: chosen.provenance,
      symbolicAnchor: chosen.symbolicAnchor,
      citationAudit: chosen.citationAudit,
      telemetry: chosen.telemetry,
    };
  }, [inspectedTurnIndex, turnPairs]);

  return (
    <div className="mx-auto flex min-h-[calc(100vh-56px)] max-w-[1600px]">
      <aside
        aria-label="Quản lý phiên học tập PostgreSQL"
        className="hidden w-72 shrink-0 border-r border-hairline md:block xl:w-80"
      >
        <SessionSidebar
          sessions={sessions}
          totalCount={sessionsTotal}
          hasMore={sessions.length < sessionsTotal}
          loadingMore={loadingMoreSessions}
          onLoadMore={() => void handleLoadMoreSessions()}
          activeSessionId={sessionId ?? null}
          loading={sessionsLoading}
          error={sessionsError}
          searchQuery={sessionSearch}
          onSearchChange={setSessionSearch}
          onSelectSession={handleSelectSession}
          onCreateNewSession={handleCreateNewSession}
          onTogglePin={handleTogglePin}
          onRenameSession={handleRenameSession}
          onDeleteSession={handleDeleteSession}
          onRetryLoad={() => void loadSessions(sessionSearch)}
        />
      </aside>

      <Tabs.Root
        value={studyMode}
        onValueChange={(val) => setStudyMode(val as StudyMode)}
        className="flex min-w-0 flex-1 flex-col"
      >
        <div className="border-b border-hairline bg-surface px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2">
              <div className="md:hidden">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setMobileSessionsOpen(true)}
                  aria-label="Mở danh sách phiên học tập"
                  data-testid="mobile-sessions-trigger"
                >
                  <History className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                  <span>Phiên</span>
                </Button>
              </div>
              <h1 className="truncate text-base font-semibold text-primary">
                Không gian Học tập Sư phạm Đa chế độ
              </h1>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant={showUploadPanel ? "primary" : "secondary"}
                size="sm"
                onClick={() => setShowUploadPanel((prev) => !prev)}
                data-testid="toggle-upload-panel-btn"
              >
                <FileUp className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                <span>Tải tệp đề thi</span>
              </Button>

              <div className="lg:hidden">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setMobileXrayOpen(true)}
                  aria-label="Mở bảng soi chiếu X-Ray Provenance"
                  data-testid="mobile-xray-trigger"
                >
                  <Eye className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                  <span>X-Ray</span>
                </Button>
              </div>
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <Tabs.List
              aria-label="Chế độ học tập sư phạm"
              className="inline-flex flex-wrap gap-1 rounded-md border border-hairline bg-rail p-1"
            >
              <Tabs.Trigger
                value="EXAM_BAREM_SOLVER"
                data-testid="mode-tab-solver"
                className="min-h-[32px] rounded-sm px-3 py-1 text-xs font-medium text-secondary transition-colors data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Giải đề chuẩn Barem
              </Tabs.Trigger>
              <Tabs.Trigger
                value="STUDENT_DRAFT_GRADER"
                data-testid="mode-tab-grader"
                className="min-h-[32px] rounded-sm px-3 py-1 text-xs font-medium text-secondary transition-colors data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Chấm bài nháp Sinh viên
              </Tabs.Trigger>
              <Tabs.Trigger
                value="FLEXIBLE_LEGAL_QA"
                data-testid="mode-tab-qa"
                className="min-h-[32px] rounded-sm px-3 py-1 text-xs font-medium text-secondary transition-colors data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                Hỏi đáp Pháp lý Linh hoạt
              </Tabs.Trigger>
            </Tabs.List>

            {studyMode !== "STUDENT_DRAFT_GRADER" && (
              <div className="flex flex-wrap items-center gap-2">
                {studyMode === "EXAM_BAREM_SOLVER" && (
                  <RadixSelectField
                    value={archetypeMode}
                    onValueChange={setArchetypeMode}
                    options={ARCHETYPE_OPTIONS}
                    ariaLabel="Chọn dạng bài Barem"
                  />
                )}
                <div className="flex items-center gap-1.5">
                  <label htmlFor="chat-as-of-date" className="text-xs font-medium text-muted">
                    Ngày hiệu lực:
                  </label>
                  <input
                    id="chat-as-of-date"
                    type="date"
                    value={asOfDate}
                    onChange={(e) => setAsOfDate(e.target.value)}
                    className="min-h-[36px] rounded-md border border-hairline bg-surface px-2.5 py-1 text-xs text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                  />
                </div>
              </div>
            )}
          </div>
        </div>

        {(["EXAM_BAREM_SOLVER", "STUDENT_DRAFT_GRADER", "FLEXIBLE_LEGAL_QA"] as const)
          .filter((m) => m !== studyMode)
          .map((inactiveMode) => (
            <Tabs.Content key={inactiveMode} value={inactiveMode} className="hidden" />
          ))}

        <Tabs.Content value={studyMode} className="flex min-h-0 flex-1 flex-col focus:outline-none">
          <div className="flex-1 overflow-y-auto p-4 sm:p-6">
          <div className="mx-auto max-w-4xl space-y-5">
            {showUploadPanel && (
              <DocumentUploadPanel
                onSelectForSolver={handleUseExtractedForSolver}
                onSelectForGrader={handleUseExtractedForGrader}
                onClose={() => setShowUploadPanel(false)}
              />
            )}

            {studyMode === "STUDENT_DRAFT_GRADER" ? (
              <StudentDraftGraderPanel
                sessionId={sessionId ?? null}
                prefillQuestion={graderPrefillQuestion}
                prefillArchetype={graderPrefillArchetype}
              />
            ) : (
              <>
                {detailLoading && (
                  <SkeletonBlock lines={6} label="Đang tải lịch sử hội thoại từ PostgreSQL" />
                )}

                {!detailLoading && detailError && sessionId && (
                  <ErrorStatePanel
                    title="Không thể mở phiên học tập"
                    message={detailError}
                    onRetry={() => void loadSessionDetail(sessionId)}
                  />
                )}

                {!detailLoading && !detailError && turnPairs.length === 0 && (
                  <div className="space-y-4">
                    <EmptyStatePanel
                      title="Sẵn sàng giải đề chuẩn Barem & đối chiếu pháp luật 2025-2026"
                      description="Chọn một tình huống mẫu bên dưới, tải tệp đề thi (.pdf, .docx, .txt) hoặc nhập câu hỏi trực tiếp vào khung soạn thảo."
                    />
                    <div className="grid gap-3 sm:grid-cols-3">
                      {SAMPLE_PROMPTS.map((sample, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => {
                            setStudyMode(sample.mode);
                            setArchetypeMode(sample.archetype);
                            setPromptInput(sample.prompt);
                          }}
                          className="flex flex-col justify-between rounded-md border border-hairline bg-surface p-3.5 text-left transition-colors hover:border-accent-border hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        >
                          <div>
                            <div className="flex items-center gap-1.5 text-xs font-semibold text-accent">
                              <Sparkles
                                className="h-3.5 w-3.5 shrink-0"
                                strokeWidth={1.5}
                                aria-hidden="true"
                              />
                              <span>{sample.label}</span>
                            </div>
                            <p className="mt-1.5 line-clamp-3 text-xs leading-relaxed text-secondary">
                              {sample.prompt}
                            </p>
                          </div>
                          <span className="mt-2 inline-block text-xs font-medium text-muted">
                            Điền vào khung hỏi -&gt;
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {!detailLoading &&
                  !detailError &&
                  turnPairs.map((turn) => {
                    const isEditing = editingTurnIndex === turn.userTurnIndex;
                    const citations = collectTurnCitations(turn);
                    const needsRetry =
                      !turn.isStreaming &&
                      (Boolean(turn.errorMessage) || turn.assistantContent.trim() === "");

                    return (
                      <article
                        key={turn.userTurnIndex}
                        data-testid={`turn-pair-${turn.userTurnIndex}`}
                        className="space-y-3 rounded-lg border border-hairline bg-surface p-4 shadow-sm sm:p-5"
                      >
                        <div className="rounded-md border border-hairline bg-rail p-3.5">
                          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                            <span className="tabular-mono text-xs font-semibold text-secondary">
                              Câu hỏi sinh viên (Lượt #{turn.userTurnIndex + 1})
                            </span>
                            {!isEditing && sessionId && !turn.isStreaming && (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => {
                                  setEditingTurnIndex(turn.userTurnIndex);
                                  setEditingText(turn.userContent);
                                }}
                                data-testid={`edit-turn-${turn.userTurnIndex}`}
                              >
                                <PencilLine
                                  className="h-3.5 w-3.5"
                                  strokeWidth={1.5}
                                  aria-hidden="true"
                                />
                                <span>Sửa &amp; Sinh lại</span>
                              </Button>
                            )}
                          </div>

                          {isEditing ? (
                            <div className="space-y-2.5">
                              <label
                                htmlFor={`edit-turn-textarea-${turn.userTurnIndex}`}
                                className="sr-only"
                              >
                                Chỉnh sửa câu hỏi lượt {turn.userTurnIndex + 1}
                              </label>
                              <textarea
                                id={`edit-turn-textarea-${turn.userTurnIndex}`}
                                data-testid={`edit-turn-textarea-${turn.userTurnIndex}`}
                                rows={3}
                                value={editingText}
                                onChange={(e) => setEditingText(e.target.value)}
                                className="block w-full rounded-md border border-hairline bg-surface p-2.5 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                              />
                              <div className="flex justify-end gap-2">
                                <Button
                                  variant="secondary"
                                  size="sm"
                                  onClick={() => setEditingTurnIndex(null)}
                                >
                                  Hủy
                                </Button>
                                <Button
                                  variant="primary"
                                  size="sm"
                                  disabled={editingText.trim().length < 2 || isStreamingGlobal}
                                  onClick={() =>
                                    void runRegenerateTurn(turn.userTurnIndex, editingText)
                                  }
                                  data-testid={`submit-regenerate-${turn.userTurnIndex}`}
                                >
                                  Cập nhật &amp; Sinh lại tại chỗ
                                </Button>
                              </div>
                            </div>
                          ) : (
                            <p className="whitespace-pre-line break-words text-sm text-primary">
                              {turn.userContent}
                            </p>
                          )}
                        </div>

                        {turn.reasoningTrace && (
                          <details className="rounded-md border border-hairline bg-canvas p-3">
                            <summary className="cursor-pointer text-xs font-medium text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                              Tiến trình suy luận pháp lý &amp; kiểm tra điều kiện
                            </summary>
                            <pre className="mt-2 whitespace-pre-wrap break-words border-t border-hairline pt-2 font-sans text-xs leading-relaxed text-muted">
                              {turn.reasoningTrace}
                            </pre>
                          </details>
                        )}

                        {turn.wasRepaired && (
                          <div
                            role="status"
                            className="flex items-center gap-2 rounded-md border border-accent-border bg-accent-subtle px-3 py-2 text-xs text-accent"
                          >
                            <CheckCircle2
                              className="h-4 w-4 shrink-0"
                              strokeWidth={1.5}
                              aria-hidden="true"
                            />
                            <span>
                              Guardrail đã tự động hiệu đính câu trả lời khớp 100% với Symbolic
                              Anchor và hiệu lực pháp luật 2025-2026.
                            </span>
                          </div>
                        )}

                        {turn.isStreaming && turn.assistantContent.trim() === "" && (
                          <SkeletonBlock
                            lines={4}
                            label="Đang tổng hợp bài giải pháp lý và kiểm toán trích dẫn"
                          />
                        )}

                        {turn.assistantContent.trim() !== "" && (
                          <LegalMarkdown
                            testId={`assistant-answer-${turn.userTurnIndex}`}
                            content={turn.assistantContent}
                            className="text-base"
                          />
                        )}

                        {needsRetry && (
                          <div
                            data-testid={`turn-retry-box-${turn.userTurnIndex}`}
                            className="pt-1"
                          >
                            <ErrorStatePanel
                              title="Phản hồi chưa hoàn tất hoặc gặp gián đoạn kết nối"
                              message={
                                turn.errorMessage ??
                                "Máy chủ trả về nội dung rỗng. Bấm nút Thử lại bên dưới để chạy lại lượt hỏi này ngay lập tức."
                              }
                              onRetry={() => handleRetryTurn(turn)}
                              retryLabel="Thử lại ngay"
                            />
                          </div>
                        )}

                        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {citations.map((cit) => (
                              <button
                                key={`${cit.lawCode}-${cit.articleNumber}`}
                                type="button"
                                data-testid="citation-pill"
                                onClick={() =>
                                  openStatute({
                                    lawCode: cit.lawCode,
                                    articleNumber: cit.articleNumber,
                                    clauseNumber: cit.clauseNumber,
                                    pointLetter: cit.pointLetter,
                                  })
                                }
                                className="min-h-[30px] rounded-sm border border-accent-border bg-accent-subtle px-2.5 py-1 text-xs font-medium text-accent transition-opacity hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                              >
                                {cit.label}
                              </button>
                            ))}
                          </div>

                          <div className="flex items-center gap-1.5">
                            {turn.citationAudit && (
                              <StatusPill
                                tone={turn.citationAudit.severe_violation ? "warning" : "success"}
                              >
                                Guardrail: {turn.citationAudit.verified_active_count} hợp lệ
                              </StatusPill>
                            )}
                            {!turn.isStreaming && sessionId && (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => handleRetryTurn(turn)}
                                aria-label={`Sinh lại câu trả lời lượt ${turn.userTurnIndex + 1}`}
                                data-testid={`rerun-turn-${turn.userTurnIndex}`}
                              >
                                <RefreshCw
                                  className="h-3.5 w-3.5"
                                  strokeWidth={1.5}
                                  aria-hidden="true"
                                />
                                <span>Sinh lại</span>
                              </Button>
                            )}
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => {
                                setInspectedTurnIndex(turn.userTurnIndex);
                                if (window.innerWidth < 1024) {
                                  setMobileXrayOpen(true);
                                }
                              }}
                              data-testid={`inspect-turn-${turn.userTurnIndex}`}
                            >
                              <Eye
                                className="h-3.5 w-3.5"
                                strokeWidth={1.5}
                                aria-hidden="true"
                              />
                              <span>X-Ray</span>
                            </Button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
              </>
            )}
          </div>
        </div>

        {studyMode !== "STUDENT_DRAFT_GRADER" && (
          <form
            onSubmit={handleComposerSubmit}
            className="border-t border-hairline bg-surface p-3 sm:p-4"
          >
            <div className="mx-auto flex max-w-4xl items-end gap-2.5">
              <div className="min-w-0 flex-1">
                <label htmlFor="study-chat-input" className="sr-only">
                  Nhập câu hỏi hoặc tình huống pháp lý
                </label>
                <textarea
                  id="study-chat-input"
                  data-testid="study-chat-input"
                  rows={2}
                  value={promptInput}
                  onChange={(e) => setPromptInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      if (promptInput.trim().length >= 2 && !isStreamingGlobal) {
                        const q = promptInput.trim();
                        setPromptInput("");
                        void runChatStream(q, sessionId ?? null);
                      }
                    }
                  }}
                  placeholder="Nhập đề bài thừa kế, tình huống tuổi TNHS, nhận định Đúng/Sai hoặc câu hỏi pháp luật..."
                  className="block w-full resize-y rounded-md border border-hairline bg-canvas px-3.5 py-2.5 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                />
              </div>
              <Button
                type="submit"
                variant="primary"
                size="md"
                disabled={isStreamingGlobal || promptInput.trim().length < 2}
                data-testid="send-chat-btn"
              >
                <Send className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>{isStreamingGlobal ? "Đang giải..." : "Gửi câu hỏi"}</span>
              </Button>
            </div>
          </form>
        )}
        </Tabs.Content>
      </Tabs.Root>

      <aside
        aria-label="Soi chiếu nguồn gốc X-Ray Provenance"
        className="hidden w-80 shrink-0 border-l border-hairline lg:block xl:w-96"
      >
        <ProvenanceInspector data={inspectedData} />
      </aside>

      <Dialog.Root open={mobileSessionsOpen} onOpenChange={setMobileSessionsOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="overlay-backdrop fixed inset-0 z-40 md:hidden" />
          <Dialog.Content className="fixed inset-y-0 left-0 z-50 flex w-80 max-w-[88vw] flex-col border-r border-hairline bg-rail shadow-xl focus:outline-none md:hidden">
            <div className="flex items-center justify-between border-b border-hairline bg-surface px-4 py-3">
              <div>
                <Dialog.Title className="text-sm font-semibold text-primary">
                  Danh sách Phiên Học tập
                </Dialog.Title>
                <Dialog.Description className="text-xs text-muted">
                  Đồng bộ trực tiếp từ PostgreSQL
                </Dialog.Description>
              </div>
              <Dialog.Close asChild>
                <Button variant="ghost" size="icon" aria-label="Đóng danh sách phiên">
                  <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </Dialog.Close>
            </div>
            <div className="min-h-0 flex-1">
              <SessionSidebar
                sessions={sessions}
                totalCount={sessionsTotal}
                hasMore={sessions.length < sessionsTotal}
                loadingMore={loadingMoreSessions}
                onLoadMore={() => void handleLoadMoreSessions()}
                activeSessionId={sessionId ?? null}
                loading={sessionsLoading}
                error={sessionsError}
                searchQuery={sessionSearch}
                onSearchChange={setSessionSearch}
                onSelectSession={handleSelectSession}
                onCreateNewSession={handleCreateNewSession}
                onTogglePin={handleTogglePin}
                onRenameSession={handleRenameSession}
                onDeleteSession={handleDeleteSession}
                onRetryLoad={() => void loadSessions(sessionSearch)}
              />
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <Dialog.Root open={mobileXrayOpen} onOpenChange={setMobileXrayOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="overlay-backdrop fixed inset-0 z-40 lg:hidden" />
          <Dialog.Content
            data-testid="mobile-xray-dialog"
            className="fixed inset-y-0 right-0 z-50 flex w-96 max-w-[92vw] flex-col border-l border-hairline bg-rail shadow-xl focus:outline-none lg:hidden"
          >
            <div className="flex items-center justify-between border-b border-hairline bg-surface px-4 py-3">
              <div>
                <Dialog.Title className="text-sm font-semibold text-primary">
                  X-Ray Provenance &amp; Guardrail
                </Dialog.Title>
                <Dialog.Description className="text-xs text-muted">
                  Đối chiếu Hybrid RAG, Symbolic Anchor và Telemetry
                </Dialog.Description>
              </div>
              <Dialog.Close asChild>
                <Button variant="ghost" size="icon" aria-label="Đóng bảng X-Ray">
                  <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </Dialog.Close>
            </div>
            <div className="min-h-0 flex-1">
              <ProvenanceInspector data={inspectedData} />
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
