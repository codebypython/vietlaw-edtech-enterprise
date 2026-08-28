import { BookMarked, Moon, Sun, UserPlus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { Button, ErrorStatePanel } from "../components/ui/Primitives";
import { useAuth } from "../contexts/AuthContext";
import { useTheme } from "../contexts/ThemeContext";

export function RegisterPage() {
  const { isAuthenticated, isLoading, register } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (!isLoading && isAuthenticated) {
    return <Navigate to="/chat" replace />;
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();

    if (trimmedName.length < 2) {
      setErrorMsg("Họ và tên phải có tối thiểu 2 ký tự.");
      return;
    }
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
      await register({
        full_name: trimmedName,
        email: trimmedEmail,
        password,
      });
      navigate("/chat", { replace: true });
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : "Không thể đăng ký tài khoản. Vui lòng kiểm tra lại thông tin."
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
              Khởi tạo Hồ sơ Sinh viên
            </p>
            <h1 className="text-xl font-semibold text-primary">Đăng ký Tài khoản Học viên</h1>
            <p className="text-xs leading-relaxed text-muted">
              Tài khoản sinh viên lưu trữ toàn bộ phiên học tập và bài chấm nháp an toàn trên
              PostgreSQL.
            </p>
          </div>

          {errorMsg && (
            <div className="mt-5">
              <ErrorStatePanel title="Đăng ký chưa thành công" message={errorMsg} />
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} noValidate className="mt-6 space-y-4">
            <div className="space-y-1.5">
              <label htmlFor="register-fullname" className="block text-xs font-medium text-primary">
                Họ và tên
              </label>
              <input
                id="register-fullname"
                name="full_name"
                type="text"
                autoComplete="name"
                required
                minLength={2}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Nguyễn Văn An"
                className="block min-h-[40px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="register-email" className="block text-xs font-medium text-primary">
                Địa chỉ Email
              </label>
              <input
                id="register-email"
                name="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="sinhvien@dut.udn.vn"
                className="block min-h-[40px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="register-password" className="block text-xs font-medium text-primary">
                Mật khẩu
              </label>
              <input
                id="register-password"
                name="password"
                type="password"
                autoComplete="new-password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Tối thiểu 8 ký tự"
                className="block min-h-[40px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
              />
            </div>

            <Button
              type="submit"
              variant="primary"
              size="md"
              disabled={submitting}
              className="w-full"
              data-testid="register-submit-btn"
            >
              <UserPlus className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              <span>{submitting ? "Đang tạo tài khoản..." : "Tạo tài khoản Sinh viên"}</span>
            </Button>
          </form>

          <div className="mt-6 border-t border-hairline pt-4 text-center text-xs text-muted">
            Đã có tài khoản?{" "}
            <Link
              to="/login"
              className="font-semibold text-accent underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Đăng nhập ngay
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
