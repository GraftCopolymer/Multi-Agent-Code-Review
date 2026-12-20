import { useParams } from "react-router-dom";
import { Navigate, type RouteObject } from "react-router-dom";
import { NotFoundPage, RouterErrorPage } from "./FallbackPages";
import { AppShell } from "./AppShell";
import { RequireAuth, SessionProvider } from "./auth";
import { JoinPage } from "../features/auth/JoinPage";
import { LoginPage } from "../features/auth/LoginPage";
import { HomePage } from "../features/home/HomePage";
import { ProjectListPage } from "../features/projects/ProjectListPage";
import { NewReviewForm } from "../features/projects/NewReviewForm";
import { ProjectPage, ProjectTasksTab } from "../features/projects/ProjectPage";
import { SettingsPage } from "../features/projects/settings/SettingsPage";
import { QuickReviewPage } from "../features/quick/QuickReviewPage";
import { ExecutionPage } from "../features/reviews/ExecutionPage";
import { ResultPage } from "../features/reviews/ResultPage";
import { TasksPage } from "../features/tasks/TasksPage";

function ProjectReviewRoute() {
  const { id } = useParams();
  return <NewReviewForm projectId={id ?? ""} />;
}

function AuthenticatedApp() {
  return (
    <SessionProvider>
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    </SessionProvider>
  );
}

export function buildRoutes(): RouteObject[] {
  return [
    { path: "/login", element: <LoginPage /> },
    { path: "/join", element: <JoinPage /> },
    {
      path: "/",
      element: <AuthenticatedApp />,
      errorElement: <RouterErrorPage />,
      children: [
        { index: true, element: <Navigate to="/home" replace /> },
        { path: "home", element: <HomePage /> },
        { path: "projects", element: <ProjectListPage /> },
        {
          path: "projects/:id",
          element: <ProjectPage />,
          children: [
            { index: true, element: <Navigate to="tasks" replace /> },
            { path: "tasks", element: <ProjectTasksTab /> },
            { path: "new", element: <ProjectReviewRoute /> },
            { path: "settings/*", element: <SettingsPage /> },
          ],
        },
        { path: "tasks", element: <TasksPage /> },
        { path: "reviews/:id/execution", element: <ExecutionPage /> },
        { path: "reviews/:id", element: <ResultPage /> },
        { path: "quick-reviews", element: <QuickReviewPage /> },
      ],
    },
    { path: "*", element: <NotFoundPage /> },
  ];
}
