import { Component, type ErrorInfo, type ReactNode } from "react";
import { ErrorStatePanel } from "./Primitives";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    message: "",
  };

  public static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      message: error.message || "Đã xảy ra lỗi hiển thị ngoài dự kiến.",
    };
  }

  public componentDidCatch(_error: Error, _errorInfo: ErrorInfo): void {
    // Boundary captures render errors safely
  }

  private handleReset = (): void => {
    this.setState({ hasError: false, message: "" });
  };

  public render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div className="mx-auto max-w-xl p-6">
          <ErrorStatePanel
            title="Sự cố hiển thị giao diện"
            message={this.state.message}
            onRetry={this.handleReset}
            retryLabel="Khôi phục màn hình"
          />
        </div>
      );
    }
    return this.props.children;
  }
}
