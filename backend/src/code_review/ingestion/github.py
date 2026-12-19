import re

import httpx
import structlog
from pydantic import BaseModel, ConfigDict

from code_review.ingestion.diff import line_anchors, parse_diff
from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import SourceFile, SourceSnapshot
from code_review.projects.credentials import RepositoryRef

logger = structlog.get_logger()

_PR_URL = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/?#\s]+)/([^/?#\s]+)/pull/(\d+)(?:[/?#].*)?$",
    re.IGNORECASE,
)


class PullRequestRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    owner: str
    repo: str
    number: int


class PrSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    repository_id: str
    number: int
    base_ref: str
    base_sha: str
    head_sha: str
    merge_base_sha: str
    changed_files_count: int


class BranchHead(BaseModel):
    model_config = ConfigDict(frozen=True)

    head_sha: str
    parent_sha: str | None = None


class GitHubClientError(RuntimeError):
    pass


class GitHubAuthError(GitHubClientError):
    pass


class GitHubForbiddenError(GitHubClientError):
    pass


class GitHubRateLimitError(GitHubClientError):
    pass


class GitHubMovedError(GitHubClientError):
    pass


class GitHubNotFoundError(GitHubClientError):
    pass


class RevisionConflict(GitHubClientError):
    pass


class GitHubResponseError(GitHubClientError):
    pass


def parse_pr_url(url: str) -> PullRequestRef:
    match = _PR_URL.match(url.strip())
    if match is None:
        raise ValueError(f"无法识别的 GitHub PR 链接: {url}")
    return PullRequestRef(owner=match.group(1), repo=match.group(2), number=int(match.group(3)))


def canonical_pr_url(url: str) -> str:
    """PR 的规范化标识：同一 PR 不论粘贴的链接形式如何都落到同一个键。"""
    ref = parse_pr_url(url)
    return f"https://github.com/{ref.owner.lower()}/{ref.repo.lower()}/pull/{ref.number}"


def _is_rate_limited(response: httpx.Response) -> bool:
    if response.headers.get("retry-after") is not None:
        return True
    remaining = response.headers.get("x-ratelimit-remaining")
    return remaining is not None and str(remaining) == "0"


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    path = response.request.url.path
    if status in (301, 302, 303, 307, 308):
        location = response.headers.get("location", "")
        raise GitHubMovedError(f"GitHub 资源已迁移: {path} -> {location}")
    if status == 404:
        raise GitHubNotFoundError(f"GitHub 资源不存在: {path}")
    if status == 429 or (status == 403 and _is_rate_limited(response)):
        raise GitHubRateLimitError(f"GitHub 请求被限流: {path}")
    if status == 401:
        raise GitHubAuthError(f"GitHub 认证失败: {path}")
    if status == 403:
        raise GitHubForbiddenError(f"GitHub 访问被拒绝: {path}")
    raise GitHubClientError(f"GitHub 请求失败: {status} {path}")


class GitHubClient:
    def __init__(
        self, client: httpx.AsyncClient, *, api_base: str = "https://api.github.com"
    ) -> None:
        self._client = client
        self._api_base = api_base.rstrip("/")

    async def close_http(self) -> None:
        """关闭持有的 HTTP 连接；短生命周期的系统触发客户端用完即关。"""
        await self._client.aclose()

    async def fetch_pr(
        self, ref: PullRequestRef, *, expected_head: str | None = None
    ) -> PrSnapshot:
        """获取 PR 元数据与 merge base；diff 一律由本地检出计算，不请求 GitHub 渲染。"""
        pr_path = f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}"
        response = await self._client.get(f"{self._api_base}{pr_path}")
        _raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubResponseError(f"PR 响应不是有效 JSON: {pr_path}") from exc
        try:
            base = payload["base"]
            head = payload["head"]
            base_sha = base["sha"]
            base_ref = base["ref"]
            head_sha = head["sha"]
            changed_files_count = payload["changed_files"]
        except (KeyError, TypeError) as exc:
            raise GitHubResponseError(f"PR 响应缺少提交信息: {pr_path}") from exc
        if not (
            isinstance(base_sha, str)
            and base_sha
            and isinstance(head_sha, str)
            and head_sha
            and isinstance(base_ref, str)
            and base_ref
            and isinstance(changed_files_count, int)
            and changed_files_count >= 0
        ):
            raise GitHubResponseError(f"PR 响应缺少提交标识: {pr_path}")
        if expected_head is not None and expected_head != head_sha:
            raise RevisionConflict(f"预期评审版本 {expected_head} 与实际 head {head_sha} 不一致")
        merge_base_sha = await self.fetch_merge_base(
            RepositoryRef(owner=ref.owner, repo=ref.repo), base_sha, head_sha
        )
        snapshot = PrSnapshot(
            repository_id=f"{ref.owner}/{ref.repo}",
            number=ref.number,
            base_ref=base_ref,
            base_sha=base_sha,
            head_sha=head_sha,
            merge_base_sha=merge_base_sha,
            changed_files_count=changed_files_count,
        )
        logger.info(
            "pull_request_fetched",
            repository_id=snapshot.repository_id,
            number=snapshot.number,
            base_ref=base_ref,
            base_sha=base_sha,
            head_sha=head_sha,
            merge_base_sha=merge_base_sha,
            changed_files=changed_files_count,
        )
        return snapshot


    async def fetch_merge_base(self, ref: RepositoryRef, base: str, head: str) -> str:
        """两个提交的公共祖先；PR 的 merge base 与分支累积增量的基线共用此接口。"""
        compare_path = f"/repos/{ref.owner}/{ref.repo}/compare/{base}...{head}"
        compare_response = await self._client.get(f"{self._api_base}{compare_path}")
        _raise_for_status(compare_response)
        try:
            compare_payload = compare_response.json()
            merge_base_sha = compare_payload["merge_base_commit"]["sha"]
        except ValueError as exc:
            raise GitHubResponseError(f"compare 响应不是有效 JSON: {compare_path}") from exc
        except (KeyError, TypeError) as exc:
            raise GitHubResponseError(f"compare 响应缺少 merge base: {compare_path}") from exc
        if not (isinstance(merge_base_sha, str) and merge_base_sha):
            raise GitHubResponseError(f"compare 响应缺少 merge base: {compare_path}")
        return merge_base_sha

    async def fetch_branch_head(self, ref: RepositoryRef, branch: str) -> BranchHead:
        """分支当前 head 及其父提交；分支只有一个提交时没有父提交。"""
        commit_path = f"/repos/{ref.owner}/{ref.repo}/commits/{branch}"
        response = await self._client.get(f"{self._api_base}{commit_path}")
        _raise_for_status(response)
        try:
            payload = response.json()
            head_sha = payload["sha"]
            parents = payload["parents"]
        except ValueError as exc:
            raise GitHubResponseError(f"commit 响应不是有效 JSON: {commit_path}") from exc
        except (KeyError, TypeError) as exc:
            raise GitHubResponseError(f"commit 响应缺少提交信息: {commit_path}") from exc
        if not (isinstance(head_sha, str) and head_sha and isinstance(parents, list)):
            raise GitHubResponseError(f"commit 响应缺少提交标识: {commit_path}")
        parent_sha = None
        if parents:
            first = parents[0].get("sha") if isinstance(parents[0], dict) else None
            if not (isinstance(first, str) and first):
                raise GitHubResponseError(f"commit 响应缺少父提交标识: {commit_path}")
            parent_sha = first
        return BranchHead(head_sha=head_sha, parent_sha=parent_sha)


def snapshot_from_diff(
    *,
    source: str,
    version: str,
    checkout: RepositoryCheckout,
    merge_base_sha: str | None,
    declared_changed_files: int | None,
) -> SourceSnapshot:
    """把本地检出的 diff 组装为评审快照；源文件直接读检出工作树。"""
    if checkout.diff is None:
        raise ValueError("检出结果不包含本地 diff，无法组装评审快照")
    changed_files = parse_diff(checkout.diff)
    source_files: list[SourceFile] = []
    for changed in changed_files:
        if changed.is_binary or changed.status == "deleted":
            continue
        try:
            content = (checkout.root / changed.path).read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError as exc:
            logger.warning("source_file_unavailable", path=changed.path, reason=str(exc))
            continue
        source_files.append(SourceFile(path=changed.path, content=content))
    return SourceSnapshot(
        source=source,
        version=version,
        raw_input=checkout.diff,
        anchors=tuple(line_anchors(changed_files)),
        changed_files=tuple(changed_files),
        source_files=tuple(source_files),
        repository=checkout,
        merge_base_sha=merge_base_sha,
        declared_changed_files=declared_changed_files,
    )


def snapshot_from_pr(pr: PrSnapshot, checkout: RepositoryCheckout) -> SourceSnapshot:
    """把 PR 元数据与本地检出的 diff 组装为评审快照。"""
    return snapshot_from_diff(
        source="github_pr",
        version=pr.head_sha,
        checkout=checkout,
        merge_base_sha=pr.merge_base_sha,
        declared_changed_files=pr.changed_files_count,
    )
