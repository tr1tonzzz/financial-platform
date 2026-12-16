const configured =
  (import.meta as ImportMeta & { env: Record<string, string> }).env
    .VITE_API_BASE_URL || "";
export const apiUrl = (path: string) =>
  `${configured.replace(/\/$/, "")}/api${path}`;

let csrfToken: string | null = null;
let authenticatedUsername: string | null = null;
export const setAuthState = (token: string | null, username: string | null) => {
  csrfToken = token;
  authenticatedUsername = username;
};
export const getAuthenticatedUsername = () => authenticatedUsername;

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request<T>("GET", path, undefined, signal);
}
export async function post<T>(
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<T> {
  return request<T>("POST", path, body, signal);
}

export async function remove<T>(path: string, body: unknown): Promise<T> {
  return request<T>("DELETE", path, body);
}

/** Cùng một cổng đọc JSON/lỗi cho mọi workspace; không đưa lỗi dạng object lên React. */
async function request<T>(
  method: "GET" | "POST" | "DELETE",
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const pdf = body instanceof Blob;
  const response = await fetch(apiUrl(path), {
    method,
    credentials: "include",
    headers: {
      ...(body === undefined
        ? {}
        : { "Content-Type": pdf ? "application/pdf" : "application/json" }),
      ...(csrfToken && method !== "GET" ? { "X-CSRF-Token": csrfToken } : {}),
    },
    body: pdf ? body : JSON.stringify(body),
    signal,
  });
  // HTTP 401 đã kết thúc phiên dù proxy trả HTML hoặc body rỗng thay JSON.
  // Xóa trạng thái trước khi đọc body để UI không tiếp tục giữ phiên đã hết hạn.
  if (
    response.status === 401 &&
    path !== "/auth/login" &&
    path !== "/auth/session"
  ) {
    setAuthState(null, null);
    window.dispatchEvent(new Event("fdp:unauthorized"));
  }
  const result = await response.json().catch(() => {
    throw new ApiError(
      response.status,
      `Phản hồi không đúng định dạng JSON (HTTP ${response.status}).`,
    );
  });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      typeof result?.detail === "string"
        ? result.detail
        : `Không thực hiện được yêu cầu (HTTP ${response.status}).`,
    );
  }
  if (
    path === "/auth/login" ||
    path === "/auth/register" ||
    path === "/auth/session"
  ) {
    setAuthState(result?.csrf_token ?? null, result?.user?.username ?? null);
  } else if (path === "/auth/logout") {
    setAuthState(null, null);
  }
  return result;
}
