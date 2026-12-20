import { Navigate, type RouteObject } from "react-router-dom";
import { RequireAuth } from "./auth";

function Placeholder({ label }: { label: string }) {
  return <div style={{ padding: 24 }}>{label}</div>;
}

export function buildRoutes(): RouteObject[] {
  return [
    {
      path: "/",
      element: (
        <RequireAuth>
          <Placeholder label="应用壳（Task 7）" />
        </RequireAuth>
      ),
      children: [
        { index: true, element: <Navigate to="/home" replace /> },
        { path: "home", element: <Placeholder label="主页（Task 9）" /> },
        { path: "projects", element: <Placeholder label="项目（Task 10）" /> },
        { path: "tasks", element: <Placeholder label="评审任务（Task 9）" /> },
        { path: "quick-reviews", element: <Placeholder label="快速评审（Task 16）" /> },
      ],
    },
  ];
}
