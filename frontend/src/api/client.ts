import type { components } from "./schema";
import {
  clearStoredTokens,
  readStoredTokens,
  writeStoredTokens,
} from "../lib/authStorage";

type TokenPairResponse = components["schemas"]["TokenPairResponse"];

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly retryAfterSeconds: number | null;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    retryAfterSeconds?: number | null;
  }) {
    super(params.message);
    this.name = "ApiClientError";
    this.status = params.status;
    this.code = params.code;
    this.retryAfterSeconds = params.retryAfterSeconds ?? null;
  }
}

export function buildApiUrl(path: string): string {
  if (path.startsWith("http://") || path.startsWith("https://")) {
    return path;
  }
  return `${API_BASE_URL}${path}`;
}

function extractErrorDetail(status: number, body: unknown, retryAfter: number | null): {
  code: string;
  message: string;
} {
  if (status === 429) {
    const waitNote = retryAfter ? ` Vui lòng thử lại sau ${retryAfter} giây.` : "";
    return {
      code: "RATE_LIMIT_EXCEEDED",
      message: `Vượt giới hạn tần suất yêu cầu (429 Rate Limit).${waitNote}`,
    };
  }
  if (status === 413) {
    return {
      code: "PAYLOAD_TOO_LARGE",
      message: "Tệp tải lên vượt quá giới hạn dung lượng cho phép (tối đa 10 MB).",
    };
  }

  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return { code: `HTTP_${status}`, message: detail };
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const messages = detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            const loc = Array.isArray((item as { loc?: unknown[] }).loc)
              ? (item as { loc: unknown[] }).loc.slice(1).join(".")
              : "";
            const msg = String((item as { msg: unknown }).msg);
            return loc ? `${loc}: ${msg}` : msg;
          }
          return "";
        })
        .filter(Boolean);
      if (messages.length > 0) {
        return {
          code: "VALIDATION_ERROR",
          message: `Dữ liệu đầu vào không hợp lệ: ${messages.join("; ")}`,
        };
      }
    }
    if (detail && typeof detail === "object") {
      const dObj = detail as Record<string, unknown>;
      const code = typeof dObj.error_code === "string" ? dObj.error_code : `HTTP_${status}`;
      const msg = typeof dObj.message === "string" ? dObj.message : "";
      if (msg) {
        return { code, message: msg };
      }
    }
  }

  if (status === 401) {
    return {
      code: "UNAUTHORIZED",
      message: "Thông tin xác thực không hợp lệ hoặc phiên đăng nhập đã hết hạn.",
    };
  }
  if (status === 403) {
    return {
      code: "FORBIDDEN",
      message: "Tài khoản hiện tại không đủ quyền hạn truy cập tài nguyên này.",
    };
  }
  if (status === 404) {
    return {
      code: "NOT_FOUND",
      message: "Không tìm thấy dữ liệu hoặc tài nguyên được yêu cầu.",
    };
  }
  if (status === 422) {
    return {
      code: "UNPROCESSABLE_ENTITY",
      message: "Dữ liệu gửi lên không thỏa mãn điều kiện kiểm tra hợp lệ.",
    };
  }
  return {
    code: `HTTP_${status}`,
    message: `Yêu cầu thất bại với mã trạng thái HTTP ${status}.`,
  };
}

export async function parseErrorResponse(res: Response): Promise<ApiClientError> {
  const retryHeader = res.headers.get("Retry-After") || res.headers.get("X-RateLimit-Reset");
  const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : Number.NaN;
  const retryAfterSeconds =
    Number.isFinite(parsedRetry) && parsedRetry > 0 && parsedRetry < 3600 ? parsedRetry : null;

  let body: unknown = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      body = await res.json();
    } catch {
      body = null;
    }
  }
  const { code, message } = extractErrorDetail(res.status, body, retryAfterSeconds);
  return new ApiClientError({
    status: res.status,
    code,
    message,
    retryAfterSeconds,
  });
}

let inFlightRefresh: Promise<boolean> | null = null;

export async function refreshSessionSingleFlight(): Promise<boolean> {
  if (inFlightRefresh) {
    return inFlightRefresh;
  }

  inFlightRefresh = (async () => {
    const stored = readStoredTokens();
    if (!stored?.refreshToken) {
      clearStoredTokens(true);
      return false;
    }
    try {
      const res = await fetch(buildApiUrl("/api/v1/auth/refresh"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: stored.refreshToken }),
      });
      if (!res.ok) {
        if (res.status === 401 || res.status === 403 || res.status === 422) {
          clearStoredTokens(true);
        }
        return false;
      }
      const pair = (await res.json()) as TokenPairResponse;
      writeStoredTokens({
        accessToken: pair.access_token,
        refreshToken: pair.refresh_token,
      });
      return true;
    } catch {
      return false;
    } finally {
      inFlightRefresh = null;
    }
  })();

  return inFlightRefresh;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  formData?: FormData;
  auth?: boolean;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

export async function fetchWithAuthRaw(
  path: string,
  options: RequestOptions = {},
  isRetry = false
): Promise<Response> {
  const { method = "GET", body, formData, auth = true, signal, headers = {} } = options;
  const reqHeaders = new Headers(headers);

  let usedAccessToken: string | null = null;
  if (auth) {
    const tokens = readStoredTokens();
    if (tokens?.accessToken) {
      usedAccessToken = tokens.accessToken;
      reqHeaders.set("Authorization", `Bearer ${tokens.accessToken}`);
    }
  }

  let payloadBody: BodyInit | undefined;
  if (formData) {
    payloadBody = formData;
  } else if (body !== undefined) {
    reqHeaders.set("Content-Type", "application/json");
    payloadBody = JSON.stringify(body);
  }

  let res: Response;
  try {
    res = await fetch(buildApiUrl(path), {
      method,
      headers: reqHeaders,
      body: payloadBody,
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError({
      status: 0,
      code: "NETWORK_ERROR",
      message: "Không thể kết nối tới máy chủ VietLaw API. Vui lòng kiểm tra kết nối mạng.",
    });
  }

  const isAuthEndpoint = path.startsWith("/api/v1/auth/");
  if (res.status === 401 && auth && !isAuthEndpoint && !isRetry) {
    const latestTokens = readStoredTokens();
    if (latestTokens?.accessToken && latestTokens.accessToken !== usedAccessToken) {
      return fetchWithAuthRaw(path, options, true);
    }
    const refreshed = await refreshSessionSingleFlight();
    if (refreshed) {
      return fetchWithAuthRaw(path, options, true);
    }
  }

  return res;
}

export async function apiRequest<TResponse>(
  path: string,
  options: RequestOptions = {}
): Promise<TResponse> {
  const res = await fetchWithAuthRaw(path, options);
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  if (res.status === 204) {
    return undefined as TResponse;
  }
  return (await res.json()) as TResponse;
}
