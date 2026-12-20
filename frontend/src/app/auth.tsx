import { Navigate, useLocation } from "react-router-dom";

/** 未登录（无令牌）→ 登录页并保留来源地址；令牌有效性由首个 API 调用兜底。 */
export function RequireAuth({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const token = localStorage.getItem("review.token");
  if (!token) {
    const next = encodeURIComponent(
      `${location.pathname}${location.search}`,
    );
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return <>{children}</>;
}
