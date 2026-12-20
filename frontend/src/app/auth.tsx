import { createContext, useContext, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { apiGet } from "../api/client";
import type { Me } from "../api/types";

interface SessionContextValue {
  user: Me | null;
  loading: boolean;
  refresh: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const token = localStorage.getItem("review.token");
  const query = useQuery({
    queryKey: ["me"],
    queryFn: () => apiGet<Me>("/api/auth/me"),
    enabled: Boolean(token),
  });

  const value: SessionContextValue = {
    user: query.data ?? null,
    loading: Boolean(token) && query.isPending,
    refresh: async () => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
    },
  };

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const session = useContext(SessionContext);
  if (!session) {
    throw new Error("useSession must be used inside SessionProvider");
  }
  return session;
}

export function RequireAuth({ children }: { children?: ReactNode }) {
  const location = useLocation();
  const { user, loading } = useSession();
  const next = encodeURIComponent(`${location.pathname}${location.search}`);

  if (loading) {
    return <div role="status">正在恢复会话…</div>;
  }
  if (!user) {
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return children ? <>{children}</> : <Outlet />;
}
