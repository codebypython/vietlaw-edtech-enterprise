import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import type { UserRole } from "../../api/endpoints";
import { useAuth } from "../../contexts/AuthContext";
import { Button, SkeletonBlock, StatusPill } from "../ui/Primitives";

export function ProtectedRoute({
  children,
  allowedRoles,
}: {
  children: ReactNode;
  allowedRoles?: UserRole[];
}) {
  const { user, isLoading, isAuthenticated } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  if (isLoading) {
    return (
      <main className="mx-auto max-w-3xl p-6">
        <h1 className="sr-only">Đang xác thực phiên làm việc VietLaw</h1>
        <SkeletonBlock lines={5} label="Đang xác thực tài khoản người dùng" />
      </main>
    );
  }

  if (!isAuthenticated || !user) {
    const redirectFrom = `${location.pathname}${location.search}`;
    return <Navigate to="/login" replace state={{ from: redirectFrom }} />;
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-12">
        <div
          data-testid="rbac-access-denied"
          role="region"
          aria-labelledby="rbac-denied-heading"
          className="rounded-lg border border-danger-border bg-surface p-6 shadow-sm"
        >
          <div className="flex items-start gap-4">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-danger-border bg-danger-bg text-danger">
              <ShieldAlert className="h-5 w-5" strokeWidth={1.5} aria-hidden="true" />
            </div>
            <div className="min-w-0 flex-1 space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <StatusPill tone="danger">403 TỪ CHỐI QUYỀN TRUY CẬP</StatusPill>
                <StatusPill tone="neutral">Vai trò hiện tại: {user.role}</StatusPill>
              </div>
              <h1 id="rbac-denied-heading" className="text-lg font-semibold text-primary">
                Khu vực Quản trị Học liệu &amp; Hệ thống yêu cầu quyền Giảng viên hoặc Quản trị viên
              </h1>
              <p className="text-sm leading-relaxed text-secondary">
                Tài khoản sinh viên (<span className="tabular-mono">{user.email}</span>) chỉ được
                phép truy cập Không gian Học tập, Kho Luật, Giáo trình và Phòng Thí nghiệm Symbolic.
              </p>
              <div className="pt-2">
                <Button variant="primary" size="md" onClick={() => navigate("/chat")}>
                  Quay về Không gian Học tập
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
