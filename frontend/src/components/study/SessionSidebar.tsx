import * as AlertDialog from "@radix-ui/react-alert-dialog";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Lock,
  MessageSquarePlus,
  Pencil,
  Pin,
  PinOff,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import type { SessionSummary } from "../../api/endpoints";
import { formatDateTimeVi } from "../../lib/format";
import {
  Button,
  EmptyStatePanel,
  ErrorStatePanel,
  SkeletonBlock,
  StatusPill,
} from "../ui/Primitives";

export interface SessionSidebarProps {
  sessions: SessionSummary[];
  totalCount?: number;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  activeSessionId: string | null;
  loading: boolean;
  error: string | null;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onSelectSession: (sessionId: string) => void;
  onCreateNewSession: () => void;
  onTogglePin: (session: SessionSummary) => Promise<void>;
  onRenameSession: (sessionId: string, newTitle: string) => Promise<void>;
  onDeleteSession: (sessionId: string) => Promise<void>;
  onRetryLoad: () => void;
}

function modeShortLabel(mode: string): string {
  if (mode === "STUDENT_DRAFT_GRADER") {
    return "Chấm nháp";
  }
  if (mode === "FLEXIBLE_LEGAL_QA") {
    return "Hỏi đáp";
  }
  return "Giải đề";
}

export function SessionSidebar({
  sessions,
  totalCount,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  activeSessionId,
  loading,
  error,
  searchQuery,
  onSearchChange,
  onSelectSession,
  onCreateNewSession,
  onTogglePin,
  onRenameSession,
  onDeleteSession,
  onRetryLoad,
}: SessionSidebarProps) {
  const [renamingSession, setRenamingSession] = useState<SessionSummary | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [renameError, setRenameError] = useState<string | null>(null);
  const [renameBusy, setRenameBusy] = useState(false);

  const [deletingSession, setDeletingSession] = useState<SessionSummary | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [pinError, setPinError] = useState<string | null>(null);

  const openRenameDialog = (sess: SessionSummary) => {
    setRenamingSession(sess);
    setRenameValue(sess.title);
    setRenameError(null);
  };

  const handleRenameSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!renamingSession) {
      return;
    }
    const cleaned = renameValue.trim();
    if (!cleaned) {
      setRenameError("Tiêu đề phiên không được để trống.");
      return;
    }
    setRenameBusy(true);
    setRenameError(null);
    try {
      await onRenameSession(renamingSession.id, cleaned);
      setRenamingSession(null);
    } catch (err) {
      setRenameError(err instanceof Error ? err.message : "Không thể đổi tên phiên.");
    } finally {
      setRenameBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingSession || deleteBusy) {
      return;
    }
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      await onDeleteSession(deletingSession.id);
      setDeletingSession(null);
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : "Không thể xóa phiên học tập."
      );
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleSafeTogglePin = async (sess: SessionSummary) => {
    setPinError(null);
    try {
      await onTogglePin(sess);
    } catch (err) {
      setPinError(
        err instanceof Error ? err.message : "Không thể cập nhật trạng thái ghim phiên."
      );
    }
  };

  return (
    <div className="flex h-full flex-col bg-rail">
      <div className="space-y-3 border-b border-hairline p-3.5">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">
            Phiên Học tập ({totalCount ?? sessions.length})
          </h2>
          <Button
            variant="primary"
            size="sm"
            onClick={onCreateNewSession}
            data-testid="new-session-btn"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Phiên mới</span>
          </Button>
        </div>

        <div className="relative">
          <label htmlFor="session-search-input" className="sr-only">
            Tìm kiếm phiên học tập
          </label>
          <Search
            className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted"
            strokeWidth={1.5}
            aria-hidden="true"
          />
          <input
            id="session-search-input"
            type="search"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Tìm tiêu đề phiên..."
            className="min-h-[36px] w-full rounded-md border border-hairline bg-surface pl-8 pr-3 text-xs text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
          />
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-2.5">
        {pinError && (
          <div className="mb-2 rounded-sm border border-danger-border bg-danger-bg px-2.5 py-1.5 text-xs text-danger">
            {pinError}
          </div>
        )}
        {loading && <SkeletonBlock lines={4} label="Đang tải danh sách phiên học tập" />}

        {!loading && error && (
          <ErrorStatePanel
            title="Không thể tải phiên"
            message={error}
            onRetry={onRetryLoad}
          />
        )}

        {!loading && !error && sessions.length === 0 && (
          <EmptyStatePanel
            title={searchQuery.trim() ? "Không tìm thấy phiên phù hợp" : "Chưa có phiên học tập"}
            description={
              searchQuery.trim()
                ? "Thử từ khóa khác hoặc xóa bộ lọc tìm kiếm."
                : "Bắt đầu đặt câu hỏi giải đề hoặc tạo phiên học tập mới trên PostgreSQL."
            }
            actionLabel={searchQuery.trim() ? "Xóa tìm kiếm" : "Tạo phiên mới"}
            onAction={() => {
              if (searchQuery.trim()) {
                onSearchChange("");
              } else {
                onCreateNewSession();
              }
            }}
          />
        )}

        {!loading && !error && sessions.length > 0 && (
          <ul className="space-y-1.5" aria-label="Danh sách phiên học tập">
            {sessions.map((sess) => {
              const isActive = sess.id === activeSessionId;
              return (
                <li
                  key={sess.id}
                  data-testid={`session-item-${sess.id}`}
                  className={`rounded-md border p-2.5 transition-colors ${
                    isActive
                      ? "border-accent-border bg-accent-subtle"
                      : "border-hairline bg-surface hover:bg-subtle"
                  }`}
                >
                  <div className="flex items-start justify-between gap-1.5">
                    <button
                      type="button"
                      onClick={() => onSelectSession(sess.id)}
                      className="min-w-0 flex-1 rounded-sm text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <div className="flex items-center gap-1.5">
                        {sess.is_pinned && (
                          <Pin
                            className="h-3.5 w-3.5 shrink-0 text-accent"
                            strokeWidth={1.5}
                            aria-label="Đã ghim"
                          />
                        )}
                        {sess.is_title_locked && (
                          <Lock
                            className="h-3 w-3 shrink-0 text-muted"
                            strokeWidth={1.5}
                            aria-label="Tiêu đề đã khóa"
                          />
                        )}
                        <span className="truncate text-xs font-semibold text-primary">
                          {sess.title || "Phiên học tập chưa đặt tên"}
                        </span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                        <StatusPill tone="neutral">{modeShortLabel(sess.study_mode)}</StatusPill>
                        <span className="tabular-mono">{sess.message_count} lượt</span>
                        <span>•</span>
                        <span className="truncate">{formatDateTimeVi(sess.updated_at)}</span>
                      </div>
                    </button>

                    <div className="flex shrink-0 items-center gap-0.5">
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => void handleSafeTogglePin(sess)}
                        aria-label={
                          sess.is_pinned
                            ? `Bỏ ghim phiên ${sess.title}`
                            : `Ghim phiên ${sess.title}`
                        }
                        data-testid={`pin-session-${sess.id}`}
                      >
                        {sess.is_pinned ? (
                          <PinOff className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                        ) : (
                          <Pin className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                        )}
                      </Button>

                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => openRenameDialog(sess)}
                        aria-label={`Đổi tên phiên ${sess.title}`}
                        data-testid={`rename-session-${sess.id}`}
                      >
                        <Pencil className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                      </Button>

                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => {
                          setDeleteError(null);
                          setDeletingSession(sess);
                        }}
                        aria-label={`Xóa phiên ${sess.title}`}
                        data-testid={`delete-session-${sess.id}`}
                      >
                        <Trash2
                          className="h-3.5 w-3.5 text-danger"
                          strokeWidth={1.5}
                          aria-hidden="true"
                        />
                      </Button>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {!loading && !error && hasMore && onLoadMore && (
          <div className="mt-2.5 text-center">
            <Button
              variant="secondary"
              size="sm"
              className="w-full"
              disabled={loadingMore}
              onClick={onLoadMore}
              data-testid="load-more-sessions-btn"
            >
              {loadingMore ? "Đang tải thêm..." : "Tải thêm phiên cũ hơn"}
            </Button>
          </div>
        )}
      </div>

      <Dialog.Root
        open={Boolean(renamingSession)}
        onOpenChange={(open) => !open && setRenamingSession(null)}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="overlay-backdrop fixed inset-0 z-40" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[92vw] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-lg border border-hairline bg-surface p-5 shadow-xl focus:outline-none">
            <div className="flex items-center justify-between gap-2">
              <Dialog.Title className="text-base font-semibold text-primary">
                Đổi tên phiên học tập
              </Dialog.Title>
              <Dialog.Close asChild>
                <Button variant="ghost" size="icon" aria-label="Đóng hộp thoại đổi tên">
                  <X className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                </Button>
              </Dialog.Close>
            </div>
            <Dialog.Description className="mt-1 text-xs text-muted">
              Tiêu đề sau khi đổi thủ công sẽ được khóa tự động (is_title_locked) để không bị ghi
              đè ở các lượt hỏi tiếp theo.
            </Dialog.Description>

            <form onSubmit={(e) => void handleRenameSubmit(e)} className="mt-4 space-y-3">
              <div>
                <label
                  htmlFor="rename-session-input"
                  className="mb-1 block text-xs font-medium text-primary"
                >
                  Tiêu đề phiên mới
                </label>
                <input
                  id="rename-session-input"
                  type="text"
                  maxLength={200}
                  value={renameValue}
                  onChange={(e) => setRenameValue(e.target.value)}
                  className="block min-h-[38px] w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-primary focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent"
                />
              </div>
              {renameError && <p className="text-xs font-medium text-danger">{renameError}</p>}
              <div className="flex justify-end gap-2 pt-2">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setRenamingSession(null)}
                  disabled={renameBusy}
                >
                  Hủy
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  disabled={renameBusy}
                  data-testid="confirm-rename-session-btn"
                >
                  {renameBusy ? "Đang lưu..." : "Lưu tiêu đề"}
                </Button>
              </div>
            </form>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <AlertDialog.Root
        open={Boolean(deletingSession)}
        onOpenChange={(open) => {
          if (!open && !deleteBusy) {
            setDeletingSession(null);
            setDeleteError(null);
          }
        }}
      >
        <AlertDialog.Portal>
          <AlertDialog.Overlay className="overlay-backdrop fixed inset-0 z-40" />
          <AlertDialog.Content className="fixed left-1/2 top-1/2 z-50 w-[92vw] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-lg border border-hairline bg-surface p-5 shadow-xl focus:outline-none">
            <AlertDialog.Title className="text-base font-semibold text-primary">
              Xác nhận xóa phiên học tập
            </AlertDialog.Title>
            <AlertDialog.Description className="mt-1.5 break-words text-xs leading-relaxed text-secondary">
              Bạn sắp xóa vĩnh viễn phiên{" "}
              <strong className="text-primary">{deletingSession?.title}</strong> cùng toàn bộ lượt
              trao đổi lưu trên PostgreSQL. Thao tác này không thể hoàn tác.
            </AlertDialog.Description>
            {deleteError && (
              <p role="alert" className="mt-2.5 text-xs font-medium text-danger">
                {deleteError}
              </p>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <AlertDialog.Cancel asChild>
                <Button variant="secondary" size="sm" disabled={deleteBusy}>
                  Giữ lại
                </Button>
              </AlertDialog.Cancel>
              <AlertDialog.Action asChild>
                <Button
                  variant="danger"
                  size="sm"
                  disabled={deleteBusy}
                  onClick={(e) => {
                    e.preventDefault();
                    void handleConfirmDelete();
                  }}
                  data-testid="confirm-delete-session-btn"
                >
                  {deleteBusy ? "Đang xóa..." : "Xóa vĩnh viễn"}
                </Button>
              </AlertDialog.Action>
            </div>
          </AlertDialog.Content>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </div>
  );
}
