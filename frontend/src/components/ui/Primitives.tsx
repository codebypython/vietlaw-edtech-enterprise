import * as Select from "@radix-ui/react-select";
import { AlertCircle, Check, ChevronDown, Inbox, RefreshCw } from "lucide-react";
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "icon";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-accent text-accent-contrast hover:bg-accent-hover border border-transparent font-medium shadow-sm",
  secondary:
    "bg-surface text-primary hover:bg-subtle border border-hairline font-medium",
  ghost:
    "bg-transparent text-secondary hover:bg-subtle hover:text-primary border border-transparent font-medium",
  danger:
    "bg-danger text-danger-contrast hover:opacity-90 border border-transparent font-medium",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "min-h-[32px] min-w-[32px] px-3 py-1.5 text-xs rounded-sm gap-1.5",
  md: "min-h-[38px] min-w-[38px] px-4 py-2 text-sm rounded-md gap-2",
  icon: "min-h-[32px] min-w-[32px] h-8 w-8 p-0 text-xs rounded-sm justify-center",
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", className = "", type = "button", ...props },
  ref
) {
  return (
    <button
      ref={ref}
      type={type}
      className={`inline-flex items-center justify-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-canvas disabled:opacity-55 disabled:pointer-events-none ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    />
  );
});

export type BadgeTone = "neutral" | "accent" | "success" | "warning" | "danger";

const BADGE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-subtle text-secondary border-hairline",
  accent: "bg-accent-subtle text-accent border-accent-border",
  success: "bg-success-bg text-success border-success-border",
  warning: "bg-warning-bg text-warning border-warning-border",
  danger: "bg-danger-bg text-danger border-danger-border",
};

export function StatusPill({
  tone = "neutral",
  children,
  className = "",
}: {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-xs font-medium leading-5 ${BADGE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function SkeletonBlock({
  lines = 3,
  label = "Đang tải dữ liệu",
}: {
  lines?: number;
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-label={label}
      className="space-y-3 rounded-md border border-hairline bg-surface p-4"
    >
      <div className="h-4 w-2/5 animate-pulse rounded-sm bg-subtle" />
      {Array.from({ length: lines }).map((_, idx) => (
        <div
          key={idx}
          className={`h-3.5 animate-pulse rounded-sm bg-subtle ${
            idx === lines - 1 ? "w-3/4" : "w-full"
          }`}
        />
      ))}
    </div>
  );
}

export function EmptyStatePanel({
  title,
  description,
  actionLabel,
  onAction,
  icon,
}: {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-md border border-hairline bg-surface px-6 py-10 text-center">
      <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-md border border-hairline bg-rail text-secondary">
        {icon ?? <Inbox className="h-5 w-5" strokeWidth={1.5} aria-hidden="true" />}
      </div>
      <p className="text-sm font-semibold text-primary">{title}</p>
      <p className="mt-1.5 max-w-md text-xs leading-relaxed text-muted">{description}</p>
      {actionLabel && onAction && (
        <div className="mt-4">
          <Button variant="primary" size="sm" onClick={onAction}>
            {actionLabel}
          </Button>
        </div>
      )}
    </div>
  );
}

export function ErrorStatePanel({
  title = "Không thể tải dữ liệu",
  message,
  onRetry,
  retryLabel = "Thử lại",
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <div
      role="alert"
      className="rounded-md border border-danger-border bg-danger-bg p-4 text-left"
    >
      <div className="flex items-start gap-3">
        <AlertCircle
          className="mt-0.5 h-5 w-5 shrink-0 text-danger"
          strokeWidth={1.5}
          aria-hidden="true"
        />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-danger">{title}</p>
          <p className="mt-1 break-words text-xs leading-relaxed text-primary">{message}</p>
          {onRetry && (
            <div className="mt-3">
              <Button variant="secondary" size="sm" onClick={onRetry}>
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                {retryLabel}
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export interface SelectOption {
  value: string;
  label: string;
}

export function RadixSelectField({
  value,
  onValueChange,
  options,
  ariaLabel,
  placeholder = "Chọn...",
  id,
  className = "",
}: {
  value: string;
  onValueChange: (val: string) => void;
  options: SelectOption[];
  ariaLabel: string;
  placeholder?: string;
  id?: string;
  className?: string;
}) {
  return (
    <Select.Root value={value} onValueChange={onValueChange}>
      <Select.Trigger
        id={id}
        aria-label={ariaLabel}
        className={`inline-flex min-h-[36px] min-w-[140px] items-center justify-between gap-2 rounded-md border border-hairline bg-surface px-3 py-1.5 text-xs font-medium text-primary transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-canvas ${className}`}
      >
        <span className="truncate">
          <Select.Value placeholder={placeholder} />
        </span>
        <Select.Icon className="shrink-0 text-muted">
          <ChevronDown className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
        </Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Content
          position="popper"
          sideOffset={4}
          className="z-50 max-h-72 min-w-[180px] overflow-hidden rounded-md border border-hairline bg-surface shadow-lg"
        >
          <Select.Viewport className="p-1">
            {options.map((opt) => (
              <Select.Item
                key={opt.value}
                value={opt.value}
                className="relative flex min-h-[32px] cursor-pointer select-none items-center rounded-sm py-1.5 pl-8 pr-3 text-xs text-primary outline-none data-[highlighted]:bg-accent-subtle data-[highlighted]:text-accent"
              >
                <Select.ItemIndicator className="absolute left-2 inline-flex items-center text-accent">
                  <Check className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                </Select.ItemIndicator>
                <Select.ItemText>{opt.label}</Select.ItemText>
              </Select.Item>
            ))}
          </Select.Viewport>
        </Select.Content>
      </Select.Portal>
    </Select.Root>
  );
}
