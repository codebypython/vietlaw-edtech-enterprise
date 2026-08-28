import { BookMarked, LogIn, Moon, Sun } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { Button, ErrorStatePanel } from "../components/ui/Primitives";
import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";

export function LoginPage() {
  const { isAuthenticated, isLoading, login } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const fromPath =
    (location.state as { from?: string } | null)?.from &&
    typeof (location.state as { from?: string }).from === "string" &&
    !(location.state as { from: string }).from.startsWith("/login")
      ? (location.state as { from: string }).from
      : "/chat";

  if (!isLoading && isAuthenticated) {
    return <Navigate to={fromPath} replace />;
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setErrorMsg("Vui lòng nhập địa chỉ email hợp lệ.");
      return;
    }
    if (!password.trim() || password.length < 8) {
      setErrorMsg("Mật khẩu phải có tối thiểu 8 ký tự và không chỉ chứa khoảng trắng.");
      return;
    }

    setSubmitting(true);
    try {
      await login({ email: trimmedEmail, password });
      navigate(fromPath, { replace: true });
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : "Không thể đăng nhập. Vui lòng kiểm tra lại thông tin tài khoản."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-primary">
      <header className="border-b border-hairline bg-rail">
        <div className="mx-auto flex min-h-[56px] max-w-5xl items-center justify-between px-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-sm border border-accent-border bg-accent-subtle text-accent">
              <BookMarked className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            </div>
            <span className="text-sm font-semibold text-primary">VietLaw EdTech Enterprise</span>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={toggleTheme}
            aria-label={
              theme === "light"
                ? "Chuyển sang giao diện tối Nordic Frost"
                : "Chuyển sang giao diện sáng Academic Editorial"
            }
            data-testid="auth-theme-toggle"
          >
            {theme === "light" ? (
              <>
                <Moon className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Giao diện Tối</span>
              </>
            ) : (
              <>
                <Sun className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Giao diện Sáng</span>
              </>
            )}
          </Button>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-4 py-10">
        <div className="rounded-lg border border-hairline bg-surface p-6 shadow-sm sm:p-8">
          <div className="space-y-1.5">
            <p className="tabular-mono text-xs font-semibold uppercase tracking-wider text-accent">
              Xác thực Tài khoản RBAC
            </p>
            <h1 className="text-xl font-semibold text-primary">Đăng nhập Không gian Học tập</h1>
            <p className="text-xs leading-relaxed text-muted">
              Hệ thống ôn luyện Pháp luật Đại cương, Giải đề Barem &amp; Kiểm chứng Neuro-Symbolic
              theo pháp luật hiện hành 2025-2026.
            </p>
          </div>

          {errorMsg && (
            <div className="mt-5">
              <ErrorStatePanel title="Đăng nhập chưa thành công" message={errorMsg} />
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} noValidate className="mt-6 space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="login-email" className="block text-xs font-medium text-primary">
                Địa chỉ Email
              </label>
              <input
                id="login-email"
                name="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="student@vietlaw.edu.vn"
                className="block min-h-[40px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="login-password" className="block text-xs font-medium text-primary">
                Mật khẩu
              </label>
              <input
                id="login-password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Nhập tối thiểu 8 ký tự"
                className="block min-h-[40px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <Button
              type="submit"
              variant="primary"
              size="md"
              disabled={submitting}
              className="w-full"
              data-testid="login-submit-btn"
            >
              <LogIn className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              <span>{submitting ? "Đang xác thực..." : "Đăng nhập"}</span>
            </Button>
          </form>

          <div className="mt-6 border-t border-hairline pt-4 text-center text-xs text-muted">
            Chưa có tài khoản sinh viên?{" "}
            <Link
              to="/register"
              className="font-semibold text-accent underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Đăng ký tài khoản mới
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
