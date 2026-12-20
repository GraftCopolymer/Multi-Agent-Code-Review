import { Navigate, Route, type RouteObject } from "react-router-dom";
import { RequireAuth } from "./auth";

function Placeholder({ label }: { label: string }) {
  return <div style={{ padding: 24 }}>{label}</div>;
}

export function buildRoutes(): RouteObject[] {
  return [
    <Route
      key="shell"
      path="/"
      element={
        <RequireAuth>
          <Placeholder label="应用壳（Task 7）" />
        </RequireAuth>
      }
    >
      <Route index element={<Navigate to="/home" replace />} />
      <Route path="home" element={<Placeholder label="主页（Task 9）" />} />
      <Route path="projects" element={<Placeholder label="项目（Task 10）" />} />
      <Route path="tasks" element={<Placeholder label="评审任务（Task 9）" />} />
      <Route path="quick-reviews" element={<Placeholder label="快速评审（Task 16）" />} />
    </Route>,
  ];
}
