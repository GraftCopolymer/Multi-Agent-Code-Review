import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createBrowserRouter } from "react-router-dom";
import { buildRoutes } from "./app/router";
import { ThemeProvider } from "./theme/ThemeProvider";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 15_000 } },
});

const router = createBrowserRouter([{ path: "/login", element: <PlaceholderLogin /> }, ...wrapped()]);

function wrapped(): ReturnType<typeof buildRoutes> {
  return buildRoutes();
}

function PlaceholderLogin() {
  return <div>登录页（见 features/auth/LoginPage，路由在 Task 6 挂载）</div>;
}

export default function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
