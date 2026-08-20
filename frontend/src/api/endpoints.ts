import type { components } from "./schema";
import { apiRequest } from "./client";
import { streamSseEndpoint, type SseStreamCallbacks } from "./sse";

export type Schemas = components["schemas"];

export type UserResponse = Schemas["UserResponse"];
export type UserRole = Schemas["UserRole"];
export type TokenPairResponse = Schemas["TokenPairResponse"];
export type LoginRequest = Schemas["LoginRequest"];
export type RegisterRequest = Schemas["RegisterRequest"];
export type AdminCreateUserRequest = Schemas["AdminCreateUserRequest"];

export type LegalDocumentSummary = Schemas["LegalDocumentSummary"];
export type DocumentStatus = Schemas["DocumentStatus"];
export type ArticleListResponse = Schemas["ArticleListResponse"];
export type LegalArticleSummary = Schemas["LegalArticleSummary"];
export type LegalArticleDetailResponse = Schemas["LegalArticleDetailResponse"];
export type ClauseItem = Schemas["ClauseItem"];
export type CorpusSearchRequest = Schemas["CorpusSearchRequest"];
export type CorpusSearchResponse = Schemas["CorpusSearchResponse"];
export type CorpusSearchHit = Schemas["CorpusSearchHit"];
export type DocumentIngestRequest = Schemas["DocumentIngestRequest"];
export type DocumentIngestResponse = Schemas["DocumentIngestResponse"];
export type SupersedeDocumentRequest = Schemas["SupersedeDocumentRequest"];

export type CurriculumChaptersResponse = Schemas["CurriculumChaptersResponse"];
export type CurriculumChapterSummary = Schemas["CurriculumChapterSummary"];
export type CurriculumUnitItem = Schemas["CurriculumUnitItem"];
export type CurriculumSearchRequest = Schemas["CurriculumSearchRequest"];
export type CurriculumSearchResponse = Schemas["CurriculumSearchResponse"];
export type CurriculumSearchHit = Schemas["CurriculumSearchHit"];

export type SessionListResponse = Schemas["SessionListResponse"];
export type SessionSummary = Schemas["SessionSummary"];
export type SessionCreateRequest = Schemas["SessionCreateRequest"];
export type SessionDetailResponse = Schemas["SessionDetailResponse"];
export type SessionUpdateRequest = Schemas["SessionUpdateRequest"];
export type StudyMessageItem = Schemas["StudyMessageItem"];
export type RegenerateRequest = Schemas["RegenerateRequest"];
export type StudyMode = Schemas["StudyMode"];
export type ExamArchetype = Schemas["ExamArchetype"];

export type StudyChatRequest = Schemas["StudyChatRequest"];
export type StudyChatResponse = Schemas["StudyChatResponse"];
export type StudyGradeRequest = Schemas["StudyGradeRequest"];
export type StudyGradeResponse = Schemas["StudyGradeResponse"];
export type RubricCriterionScore = Schemas["RubricCriterionScore"];
export type DocumentExtractResponse = Schemas["DocumentExtractResponse"];
export type ExtractedQuestionItem = Schemas["ExtractedQuestionItem"];

export type VerifyInheritanceRequest = Schemas["VerifyInheritanceRequest"];
export type VerifyInheritanceResponse = Schemas["VerifyInheritanceResponse"];
export type InheritanceCaseStateInput = Schemas["InheritanceCaseState-Input"];
export type InheritanceCaseStateOutput = Schemas["InheritanceCaseState-Output"];
export type HeirNodeInput = Schemas["HeirNode-Input"];
export type HeirRelation = Schemas["HeirRelation"];
export type HeirStatus = Schemas["HeirStatus"];
export type PatchOperation = Schemas["PatchOperation"];
export type PatchOpType = Schemas["PatchOpType"];

export type VerifyCriminalAgeRequest = Schemas["VerifyCriminalAgeRequest"];
export type VerifyCriminalAgeResponse = Schemas["VerifyCriminalAgeResponse"];
export type CriminalAgeInput = Schemas["CriminalAgeInput"];
export type CrimeSeverity = Schemas["CrimeSeverity"];

export type VerifyGuardrailRequest = Schemas["VerifyGuardrailRequest"];
export type GuardrailAuditResponse = Schemas["GuardrailAuditResponse"];
export type GuardrailAuditResult = Schemas["GuardrailAuditResult"];
export type AuditedCitation = Schemas["AuditedCitation"];
export type LLMStatusResponse = Schemas["LLMStatusResponse"];
export type TelemetryStatusResponse = Schemas["TelemetryStatusResponse"];

function toQueryString(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      sp.set(key, String(value));
    }
  }
  const str = sp.toString();
  return str ? `?${str}` : "";
}

export const authApi = {
  login: (payload: LoginRequest) =>
    apiRequest<TokenPairResponse>("/api/v1/auth/login", {
      method: "POST",
      body: payload,
      auth: false,
    }),
  register: (payload: RegisterRequest) =>
    apiRequest<TokenPairResponse>("/api/v1/auth/register", {
      method: "POST",
      body: payload,
      auth: false,
    }),
  logout: (refreshToken: string) =>
    apiRequest<void>("/api/v1/auth/logout", {
      method: "POST",
      body: { refresh_token: refreshToken },
      auth: false,
    }),
  getMe: () => apiRequest<UserResponse>("/api/v1/users/me"),
};

export const sessionsApi = {
  list: (params: { q?: string; limit?: number; offset?: number } = {}) =>
    apiRequest<SessionListResponse>(
      `/api/v1/sessions${toQueryString({
        q: params.q,
        limit: params.limit ?? 50,
        offset: params.offset ?? 0,
      })}`
    ),
  create: (payload: SessionCreateRequest) =>
    apiRequest<SessionSummary>("/api/v1/sessions", {
      method: "POST",
      body: payload,
    }),
  getDetail: (sessionId: string) =>
    apiRequest<SessionDetailResponse>(`/api/v1/sessions/${encodeURIComponent(sessionId)}`),
  update: (sessionId: string, payload: SessionUpdateRequest) =>
    apiRequest<SessionSummary>(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: payload,
    }),
  remove: (sessionId: string) =>
    apiRequest<void>(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    }),
  regenerateStream: (
    sessionId: string,
    turnIndex: number,
    payload: RegenerateRequest,
    callbacks: SseStreamCallbacks,
    signal?: AbortSignal
  ) =>
    streamSseEndpoint({
      path: `/api/v1/sessions/${encodeURIComponent(sessionId)}/messages/${turnIndex}/regenerate`,
      method: "PUT",
      body: { ...payload, stream: true },
      callbacks,
      signal,
    }),
};

export const studyApi = {
  chatStream: (
    payload: StudyChatRequest,
    callbacks: SseStreamCallbacks,
    signal?: AbortSignal
  ) =>
    streamSseEndpoint({
      path: "/api/v1/study/chat",
      method: "POST",
      body: { ...payload, stream: true },
      callbacks,
      signal,
    }),
  gradeDraft: (payload: StudyGradeRequest) =>
    apiRequest<StudyGradeResponse>("/api/v1/study/grade", {
      method: "POST",
      body: { ...payload, stream: false },
    }),
  extractDocument: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiRequest<DocumentExtractResponse>("/api/v1/study/extract-document", {
      method: "POST",
      formData,
    });
  },
};

export const corpusApi = {
  listDocuments: () => apiRequest<LegalDocumentSummary[]>("/api/v1/corpus/documents"),
  listArticles: (params: {
    law_code?: string | null;
    status?: DocumentStatus | null;
    q?: string | null;
    limit?: number;
    offset?: number;
  }) =>
    apiRequest<ArticleListResponse>(
      `/api/v1/corpus/articles${toQueryString({
        law_code: params.law_code,
        status: params.status,
        q: params.q,
        limit: params.limit ?? 25,
        offset: params.offset ?? 0,
      })}`
    ),
  lookupArticle: (lawCode: string, articleNumber: number) =>
    apiRequest<LegalArticleDetailResponse>(
      `/api/v1/corpus/lookup${toQueryString({
        law_code: lawCode,
        article_number: articleNumber,
      })}`
    ),
  search: (payload: CorpusSearchRequest) =>
    apiRequest<CorpusSearchResponse>("/api/v1/corpus/search", {
      method: "POST",
      body: payload,
    }),
};

export const curriculumApi = {
  listChapters: () => apiRequest<CurriculumChaptersResponse>("/api/v1/curriculum/chapters"),
  search: (payload: CurriculumSearchRequest) =>
    apiRequest<CurriculumSearchResponse>("/api/v1/curriculum/search", {
      method: "POST",
      body: payload,
    }),
};

export const verifiersApi = {
  verifyInheritance: (payload: VerifyInheritanceRequest) =>
    apiRequest<VerifyInheritanceResponse>("/api/v1/verify/inheritance", {
      method: "POST",
      body: payload,
    }),
  verifyCriminalAge: (payload: VerifyCriminalAgeRequest) =>
    apiRequest<VerifyCriminalAgeResponse>("/api/v1/verify/criminal-age", {
      method: "POST",
      body: payload,
    }),
  verifyGuardrail: (payload: VerifyGuardrailRequest) =>
    apiRequest<GuardrailAuditResponse>("/api/v1/verify/guardrail", {
      method: "POST",
      body: payload,
    }),
};

export const adminApi = {
  getLlmStatus: () => apiRequest<LLMStatusResponse>("/api/v1/admin/llm/status"),
  getTelemetryStatus: () =>
    apiRequest<TelemetryStatusResponse>("/api/v1/admin/telemetry/status"),
  ingestDocument: (payload: DocumentIngestRequest) =>
    apiRequest<DocumentIngestResponse>("/api/v1/admin/corpus/documents", {
      method: "POST",
      body: payload,
    }),
  supersedeDocument: (code: string, payload: SupersedeDocumentRequest) =>
    apiRequest<LegalDocumentSummary>(
      `/api/v1/admin/corpus/documents/${encodeURIComponent(code)}/supersede`,
      {
        method: "PATCH",
        body: payload,
      }
    ),
  createUser: (payload: AdminCreateUserRequest) =>
    apiRequest<UserResponse>("/api/v1/admin/users", {
      method: "POST",
      body: payload,
    }),
};
