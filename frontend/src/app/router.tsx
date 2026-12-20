import { Navigate, type RouteObject } from "react-router-dom";
import { RequireAuth } from "./auth";
import { ProjectPage, ProjectTasksTab } from "../features/projects/ProjectPage";
import { ExecutionPage } from "../features/reviews/ExecutionPage";
import { QuickReviewPage } from "../features/quick/QuickReviewPage";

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
        {
          path: "projects/:id",
          element: <ProjectPage />,
          children: [
            { index: true, element: <Navigate to="tasks" replace /> },
            { path: "tasks", element: <ProjectTasksTab /> },
            { path: "new", element: <Placeholder label="发起评审（Task 12）" /> },
            { path: "settings/*", element: <Placeholder label="设置（Task 17–19）" /> },
          ],
        },
        { path: "tasks", element: <Placeholder label="评审任务（Task 9）" /> },
        { path: "reviews/:id/execution", element: <ExecutionPage /> },
        { path: "quick-reviews", element: <QuickReviewPage /> },
      ],
    },
  ];
}
