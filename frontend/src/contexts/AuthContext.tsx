import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiClientError } from "../api/client";
import {
  authApi,
  type LoginRequest,
  type RegisterRequest,
  type TokenPairResponse,
  type UserResponse,
} from "../api/endpoints";
import {
  clearStoredTokens,
  readStoredTokens,
  subscribeAuthCleared,
  writeStoredTokens,
} from "../lib/authStorage";

interface AuthContextValue {
  user: UserResponse | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (payload: LoginRequest) => Promise<UserResponse>;
  register: (payload: RegisterRequest) => Promise<UserResponse>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(() => Boolean(readStoredTokens()));

  const applyTokenPair = useCallback((pair: TokenPairResponse): UserResponse => {
    writeStoredTokens({
      accessToken: pair.access_token,
      refreshToken: pair.refresh_token,
    });
    setUser(pair.user);
    return pair.user;
  }, []);

  const refreshProfile = useCallback(async () => {
    const tokens = readStoredTokens();
    if (!tokens) {
      setUser(null);
      setIsLoading(false);
      return;
    }
    try {
      const profile = await authApi.getMe();
      setUser(profile);
    } catch (err) {
      if (
        err instanceof ApiClientError &&
        (err.status === 401 || err.status === 403)
      ) {
        clearStoredTokens(false);
      }
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshProfile();
  }, [refreshProfile]);

  useEffect(() => {
    return subscribeAuthCleared(() => {
      setUser(null);
      setIsLoading(false);
    });
  }, []);

  const login = useCallback(
    async (payload: LoginRequest): Promise<UserResponse> => {
      const pair = await authApi.login(payload);
      return applyTokenPair(pair);
    },
    [applyTokenPair]
  );

  const register = useCallback(
    async (payload: RegisterRequest): Promise<UserResponse> => {
      const pair = await authApi.register(payload);
      return applyTokenPair(pair);
    },
    [applyTokenPair]
  );

  const logout = useCallback(async () => {
    const tokens = readStoredTokens();
    clearStoredTokens(false);
    setUser(null);
    if (tokens?.refreshToken) {
      try {
        await authApi.logout(tokens.refreshToken);
      } catch {
        // Ignore network or already-revoked token errors on logout
      }
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      isAuthenticated: Boolean(user),
      login,
      register,
      logout,
      refreshProfile,
    }),
    [user, isLoading, login, register, logout, refreshProfile]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
