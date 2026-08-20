import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/layout/AppShell";
import { ProtectedRoute } from "./components/layout/ProtectedRoute";
import { ErrorBoundary } from "./components/ui/ErrorBoundary";
import { AuthProvider } from "./contexts/AuthContext";
import { StatuteDrawerProvider } from "./contexts/StatuteDrawerContext";
import { ThemeProvider } from "./contexts/ThemeContext";
import { AdminGovernancePage } from "./pages/AdminGovernancePage";
import { CorpusExplorerPage } from "./pages/CorpusExplorerPage";
import { CurriculumHubPage } from "./pages/CurriculumHubPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { StudyWorkspacePage } from "./pages/StudyWorkspacePage";
import { SymbolicVerifiersPage } from "./pages/SymbolicVerifiersPage";

export function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <StatuteDrawerProvider>
          <BrowserRouter>
            <ErrorBoundary>
              <Routes>
                <Route path="/login" element={<LoginPage />} />
                <Route path="/register" element={<RegisterPage />} />

                <Route
                  element={
                    <ProtectedRoute>
                      <AppShell />
                    </ProtectedRoute>
                  }
                >
                  <Route path="/" element={<Navigate to="/chat" replace />} />
                  <Route path="/chat" element={<StudyWorkspacePage />} />
                  <Route path="/chat/:sessionId" element={<StudyWorkspacePage />} />
                  <Route path="/corpus" element={<CorpusExplorerPage />} />
                  <Route path="/curriculum" element={<CurriculumHubPage />} />
                  <Route path="/verifiers" element={<SymbolicVerifiersPage />} />
                  <Route
                    path="/admin"
                    element={
                      <ProtectedRoute allowedRoles={["LECTURER", "ADMIN"]}>
                        <AdminGovernancePage />
                      </ProtectedRoute>
                    }
                  />
                </Route>

                <Route path="*" element={<Navigate to="/chat" replace />} />
              </Routes>
            </ErrorBoundary>
          </BrowserRouter>
        </StatuteDrawerProvider>
      </AuthProvider>
    </ThemeProvider>
  );
}
