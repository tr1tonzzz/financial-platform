import { useRef, useState, type FormEvent } from "react";
import { post } from "../api";
import { Eye, EyeOff } from "lucide-react";
import { BrandMark } from "./BrandMark";

type LoginResult = {
  user: { username: string; role: "operator" | "investor" };
  csrf_token: string;
};

type AuthMode = "login" | "register";

export function LoginScreen({
  configured,
  onLogin,
}: {
  configured: boolean;
  onLogin: (user: LoginResult["user"]) => void;
}) {
  const [mode, setMode] = useState<AuthMode>("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const confirmation = useRef<HTMLInputElement>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    setError(null);
    if (mode === "register" && password !== confirmPassword) {
      setError("Mật khẩu nhập lại chưa khớp.");
      confirmation.current?.focus();
      return;
    }
    setSubmitting(true);
    try {
      const path = mode === "login" ? "/auth/login" : "/auth/register";
      const result = await post<LoginResult>(path, { username, password });
      onLogin(result.user);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Không thực hiện được yêu cầu.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-intro" aria-labelledby="intro-title">
        <div className="auth-wordmark">
          <span className="brand-mark">
            <BrandMark />
          </span>
          Financial Data Platform
        </div>
        <div className="auth-intro-copy">
          <h2 id="intro-title">
            Hiểu rõ tài chính
            <br />
            <span>doanh nghiệp.</span>
          </h2>
          <p>
            Từ báo cáo gốc đến dòng tiền và cổ tức. Đọc số liệu, so sánh và theo
            dõi doanh nghiệp trong cùng một nơi.
          </p>
        </div>
        <div className="auth-capabilities">
          <div>
            <strong>Báo cáo & chứng từ</strong>
          </div>
          <div>
            <strong>Phân tích & so sánh</strong>
          </div>
          <div>
            <strong>Cổ tức & theo dõi</strong>
          </div>
        </div>
      </section>
      <div className="auth-form-area">
        <section className="auth-card" aria-labelledby="auth-title">
          <header className="auth-heading">
            <h1 id="auth-title">
              {mode === "login" ? "Đăng nhập" : "Tạo tài khoản"}
            </h1>
            <p>
              {mode === "login"
                ? "Tiếp tục với không gian làm việc của bạn."
                : "Theo dõi và phân tích doanh nghiệp bạn quan tâm."}
            </p>
          </header>

          {configured ? (
            <>
              <div className="auth-tabs" role="group" aria-label="Tài khoản">
                <button
                  type="button"
                  aria-pressed={mode === "login"}
                  disabled={submitting}
                  className={mode === "login" ? "active" : ""}
                  onClick={() => {
                    setMode("login");
                    setError(null);
                  }}
                >
                  Đăng nhập
                </button>
                <button
                  type="button"
                  aria-pressed={mode === "register"}
                  disabled={submitting}
                  className={mode === "register" ? "active" : ""}
                  onClick={() => {
                    setMode("register");
                    setError(null);
                  }}
                >
                  Đăng ký
                </button>
              </div>

              {mode === "register" && (
                <p className="auth-note">Tài khoản mới có quyền nhà đầu tư.</p>
              )}

              <form
                className="auth-form"
                onSubmit={submit}
                aria-busy={submitting}
              >
                <label>
                  Tên đăng nhập
                  <input
                    name="username"
                    autoComplete="username"
                    autoCapitalize="none"
                    spellCheck={false}
                    disabled={submitting}
                    minLength={mode === "register" ? 3 : 1}
                    maxLength={mode === "register" ? 32 : 120}
                    value={username}
                    onChange={(event) => setUsername(event.target.value)}
                    required
                  />
                </label>
                <div className="auth-password">
                  <label htmlFor="auth-password">Mật khẩu</label>
                  <span className="password-field">
                    <input
                      id="auth-password"
                      name="password"
                      disabled={submitting}
                      type={showPassword ? "text" : "password"}
                      autoComplete={
                        mode === "login" ? "current-password" : "new-password"
                      }
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      required
                    />
                    <button
                      type="button"
                      aria-label={
                        showPassword ? "Ẩn mật khẩu" : "Hiện mật khẩu"
                      }
                      aria-pressed={showPassword}
                      onClick={() => setShowPassword((shown) => !shown)}
                    >
                      {showPassword ? (
                        <EyeOff size={18} aria-hidden="true" />
                      ) : (
                        <Eye size={18} aria-hidden="true" />
                      )}
                    </button>
                  </span>
                </div>
                {mode === "register" && (
                  <label>
                    Nhập lại mật khẩu
                    <input
                      ref={confirmation}
                      name="confirmPassword"
                      disabled={submitting}
                      type="password"
                      autoComplete="new-password"
                      value={confirmPassword}
                      aria-invalid={
                        error === "Mật khẩu nhập lại chưa khớp." || undefined
                      }
                      aria-describedby={error ? "auth-error" : undefined}
                      onChange={(event) =>
                        setConfirmPassword(event.target.value)
                      }
                      required
                    />
                  </label>
                )}
                {error && (
                  <div
                    id="auth-error"
                    className="error auth-error"
                    role="alert"
                  >
                    {error}
                  </div>
                )}
                <button
                  className="button primary auth-submit"
                  disabled={submitting}
                >
                  {submitting
                    ? "Đang xử lý…"
                    : mode === "login"
                      ? "Đăng nhập"
                      : "Tạo tài khoản"}
                </button>
              </form>
            </>
          ) : (
            <div className="error" role="alert">
              Chưa cấu hình đăng nhập. Người vận hành cần thiết lập tài khoản và
              khóa phiên FDP_AUTH_SESSION_SECRET trong môi trường chạy.
            </div>
          )}
        </section>
        <span className="auth-footer">
          Financial Data Platform · Phân tích từ dữ liệu nguồn
        </span>
      </div>
    </main>
  );
}
