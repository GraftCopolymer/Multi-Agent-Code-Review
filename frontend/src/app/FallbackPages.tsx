import { Result } from "antd";
import { isRouteErrorResponse, Link, useRouteError } from "react-router-dom";
import { ApiError } from "../api/client";

export function NotFoundPage() {
  return (
    <Result
      status="404"
      title="页面不存在"
      subTitle="地址可能已失效，或你访问的页面已移动。"
      extra={<Link to="/home">返回主页</Link>}
    />
  );
}

export function ForbiddenPage({ detail }: { detail?: string }) {
  return (
    <Result
      status="403"
      title="无权访问此内容"
      subTitle={detail || "请确认你已加入对应项目，并拥有所需权限。"}
      extra={<Link to="/home">返回主页</Link>}
    />
  );
}

export function RouterErrorPage() {
  const error = useRouteError();
  if (
    (isRouteErrorResponse(error) && error.status === 403) ||
    (error instanceof ApiError && error.status === 403)
  ) {
    return <ForbiddenPage detail={error instanceof Error ? error.message : undefined} />;
  }
  return <NotFoundPage />;
}
