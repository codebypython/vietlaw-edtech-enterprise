import * as Dialog from "@radix-ui/react-dialog";
import {
  BookMarked,
  FlaskConical,
  GraduationCap,
  LogOut,
  Menu,
  MessageSquareText,
  Moon,
  Scale,
  Settings2,
  Sun,
  X,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import type { UserRole } from "../../api/endpoints";
import { useAuth } from "../../contexts/AuthContext";
import { useTheme } from "../../contexts/ThemeContext";
import { StatuteDrawer } from "../StatuteDrawer";
import { Button, StatusPill } from "../ui/Primitives";

interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  roles?: UserRole[];
}

function roleBadgeTone(role: UserRole): "accent" | "success" | "warning" {
  if (role === "ADMIN") {
    return "warning";
  }
  if (role === "LECTURER") {
    return "success";
  }
  return "accent";
}

export function AppShell() {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const navItems: NavItem[] = [
    {
      to: "/chat",
      label: "Không gian Học tập",
      icon: <MessageSquareText className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />,
    },
    {
      to: "/corpus",
      label: "Kho Luật 2026",
      icon: <Scale className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />,
    },
    {
      to: "/curriculum",
      label: "Giáo trình Đại cương",
      icon: <GraduationCap className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />,
    },
    {
      to: "/verifiers",
      label: "Phòng Thí nghiệm Symbolic",
      icon: <FlaskConical className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />,
    },
    {
      to: "/admin",
      label: "Quản trị Học liệu",
      icon: <Settings2 className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />,
      roles: ["LECTURER", "ADMIN"],
    },
  ];

  const visibleNavItems = navItems.filter(
    (item) => !item.roles || (user && item.roles.includes(user.role))
  );

  const handleLogout = async () => {
    setMobileMenuOpen(false);
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-primary">
      <header className="sticky top-0 z-30 border-b border-hairline bg-rail">
        <div className="mx-auto flex min-h-[56px] max-w-[1600px] items-center justify-between gap-3 px-4">
          <div className="flex min-w-0 items-center gap-3">
            <div className="md:hidden">
              <Button
                variant="secondary"
                size="icon"
                aria-label="Mở trình đơn điều hướng"
                onClick={() => setMobileMenuOpen(true)}
              >
                <Menu className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </div>

            <NavLink
              to="/chat"
              className="flex min-w-0 items-center gap-2 rounded-sm py-1 pr-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-sm border border-accent-border bg-accent-subtle text-accent">
                <BookMarked className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              </div>
              <div className="min-w-0">
                <span className="block truncate text-sm font-semibold tracking-tight text-primary">
                  VietLaw EdTech
                </span>
                <span className="hidden truncate text-xs text-muted lg:block">
                  Pháp điển 2025-2026 &amp; Neuro-Symbolic v3
                </span>
              </div>
            </NavLink>

            <nav aria-label="Điều hướng phân hệ chính" className="hidden items-center gap-1 md:flex">
              {visibleNavItems.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `inline-flex min-h-[36px] items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      isActive
                        ? "border border-accent-border bg-accent-subtle text-accent"
                        : "border border-transparent text-secondary hover:bg-subtle hover:text-primary"
                    }`
                  }
                >
                  {item.icon}
                  <span>{item.label}</span>
                </NavLink>
              ))}
            </nav>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {user && (
              <div className="hidden items-center gap-2 rounded-md border border-hairline bg-surface px-2.5 py-1 sm:flex">
                <span className="max-w-[140px] truncate text-xs font-medium text-primary">
                  {user.full_name}
                </span>
                <StatusPill tone={roleBadgeTone(user.role)}>{user.role}</StatusPill>
              </div>
            )}

            <Button
              variant="secondary"
              size="sm"
              onClick={toggleTheme}
              aria-label={
                theme === "light"
                  ? "Chuyển sang giao diện tối Nordic Frost"
                  : "Chuyển sang giao diện sáng Academic Editorial"
              }
              data-testid="theme-toggle-btn"
            >
              {theme === "light" ? (
                <>
                  <Moon className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                  <span className="hidden lg:inline">Giao diện Tối</span>
                </>
              ) : (
                <>
                  <Sun className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                  <span className="hidden lg:inline">Giao diện Sáng</span>
                </>
              )}
            </Button>

            <Button
              variant="secondary"
              size="sm"
              onClick={() => void handleLogout()}
              aria-label="Đăng xuất khỏi hệ thống"
              data-testid="logout-btn"
            >
              <LogOut className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              <span className="hidden sm:inline">Đăng xuất</span>
            </Button>
          </div>
        </div>
      </header>

      <Dialog.Root open={mobileMenuOpen} onOpenChange={setMobileMenuOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="overlay-backdrop fixed inset-0 z-40 md:hidden" />
          <Dialog.Content className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col border-r border-hairline bg-surface p-4 shadow-xl focus:outline-none md:hidden">
            <div className="flex items-center justify-between border-b border-hairline pb-3">
              <div>
                <Dialog.Title className="text-sm font-semibold text-primary">
                  Điều hướng Hệ thống
                </Dialog.Title>
                <Dialog.Description className="text-xs text-muted">
                  VietLaw EdTech Enterprise
                </Dialog.Description>
              </div>
              <Dialog.Close asChild>
                <Button variant="ghost" size="icon" aria-label="Đóng trình đơn di động">
                  <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </Dialog.Close>
            </div>

            {user && (
              <div className="mt-3 rounded-md border border-hairline bg-rail p-3">
                <p className="truncate text-xs font-semibold text-primary">{user.full_name}</p>
                <p className="truncate text-xs text-muted">{user.email}</p>
                <div className="mt-2">
                  <StatusPill tone={roleBadgeTone(user.role)}>{user.role}</StatusPill>
                </div>
              </div>
            )}

            <nav aria-label="Điều hướng di động" className="mt-4 flex flex-1 flex-col gap-1">
              {visibleNavItems.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  onClick={() => setMobileMenuOpen(false)}
                  className={({ isActive }) =>
                    `inline-flex min-h-[40px] items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium ${
                      isActive
                        ? "border border-accent-border bg-accent-subtle text-accent"
                        : "text-secondary hover:bg-subtle hover:text-primary"
                    }`
                  }
                >
                  {item.icon}
                  <span>{item.label}</span>
                </NavLink>
              ))}
            </nav>

            <div className="border-t border-hairline pt-3">
              <Button
                variant="secondary"
                size="md"
                className="w-full"
                onClick={() => void handleLogout()}
              >
                <LogOut className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                <span>Đăng xuất</span>
              </Button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <main id="main-content" className="min-w-0 flex-1">
        <Outlet />
      </main>

      <StatuteDrawer />
    </div>
  );
}
