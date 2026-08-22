import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";

export interface StatuteDrawerTarget {
  lawCode: string;
  articleNumber: number;
  clauseNumber?: number | null;
  pointLetter?: string | null;
}

interface StatuteDrawerContextValue {
  target: StatuteDrawerTarget | null;
  openStatute: (next: StatuteDrawerTarget) => void;
  closeStatute: () => void;
}

const StatuteDrawerContext = createContext<StatuteDrawerContextValue | null>(null);

export function StatuteDrawerProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<StatuteDrawerTarget | null>(null);

  const openStatute = useCallback((next: StatuteDrawerTarget) => {
    setTarget({
      lawCode: next.lawCode.trim().toUpperCase(),
      articleNumber: next.articleNumber,
      clauseNumber: next.clauseNumber ?? null,
      pointLetter: next.pointLetter ?? null,
    });
  }, []);

  const closeStatute = useCallback(() => {
    setTarget(null);
  }, []);

  const value = useMemo(
    () => ({ target, openStatute, closeStatute }),
    [target, openStatute, closeStatute]
  );

  return (
    <StatuteDrawerContext.Provider value={value}>
      {children}
    </StatuteDrawerContext.Provider>
  );
}

export function useStatuteDrawer(): StatuteDrawerContextValue {
  const ctx = useContext(StatuteDrawerContext);
  if (!ctx) {
    throw new Error("useStatuteDrawer must be used inside StatuteDrawerProvider");
  }
  return ctx;
}
