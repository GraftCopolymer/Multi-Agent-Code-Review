import asyncio
import re
from urllib.parse import quote

import httpx
import structlog
from pydantic import BaseModel, ConfigDict

from code_review.ingestion.diff import ChangedFile, line_anchors, parse_diff
from code_review.parsing.context import SourceFile, SourceSnapshot

logger = structlog.get_logger()

_PR_URL = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/?#\s]+)/([^/?#\s]+)/pull/(\d+)(?:[/?#].*)?$",
    re.IGNORECASE,
)
_DIFF_MEDIA = "application/vnd.github.diff"
_RAW_MEDIA = "application/vnd.github.raw"
_FETCH_CONCURRENCY = 8


class PullRequestRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    owner: str
    repo: str
    number: int


class PrSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    repository_id: str
    number: int
    base_sha: str
    head_sha: str
    diff: str
    changed_files: tuple[ChangedFile, ...]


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

    async def fetch_pr(
        self, ref: PullRequestRef, *, expected_head: str | None = None
    ) -> PrSnapshot:
        pr_path = f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}"
        response = await self._client.get(f"{self._api_base}{pr_path}")
        _raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubResponseError(f"PR 响应不是有效 JSON: {pr_path}") from exc
        try:
            base_sha = payload["base"]["sha"]
            head_sha = payload["head"]["sha"]
        except (KeyError, TypeError) as exc:
            raise GitHubResponseError(f"PR 响应缺少提交信息: {pr_path}") from exc
        if not (
            isinstance(base_sha, str)
            and base_sha
            and isinstance(head_sha, str)
            and head_sha
        ):
            raise GitHubResponseError(f"PR 响应缺少提交标识: {pr_path}")
        if expected_head is not None and expected_head != head_sha:
            raise RevisionConflict(f"预期评审版本 {expected_head} 与实际 head {head_sha} 不一致")
        compare_path = f"/repos/{ref.owner}/{ref.repo}/compare/{base_sha}...{head_sha}"
        diff_response = await self._client.get(
            f"{self._api_base}{compare_path}", headers={"Accept": _DIFF_MEDIA}
        )
        _raise_for_status(diff_response)
        diff = diff_response.text
        snapshot = PrSnapshot(
            repository_id=f"{ref.owner}/{ref.repo}",
            number=ref.number,
            base_sha=base_sha,
            head_sha=head_sha,
            diff=diff,
            changed_files=tuple(parse_diff(diff)),
        )
        logger.info(
            "pull_request_fetched",
            repository_id=snapshot.repository_id,
            number=snapshot.number,
            base_sha=base_sha,
            head_sha=head_sha,
            changed_files=len(snapshot.changed_files),
        )
        return snapshot

    async def fetch_file(self, repository_id: str, path: str, *, commit: str) -> str:
        encoded = quote(path, safe="/")
        file_path = f"/repos/{repository_id}/contents/{encoded}"
        response = await self._client.get(
            f"{self._api_base}{file_path}",
            params={"ref": commit},
            headers={"Accept": _RAW_MEDIA},
        )
        _raise_for_status(response)
        if "json" in response.headers.get("content-type", "").lower():
            raise GitHubResponseError(f"文件内容响应不是原始文本: {file_path}")
        return response.text


async def snapshot_from_pr(client: GitHubClient, pr: PrSnapshot) -> SourceSnapshot:
    """把已固定的 PR 快照转换为评审快照；源文件内容按 head 提交并发获取。"""
    candidates = [
        changed
        for changed in pr.changed_files
        if not changed.is_binary and changed.status != "deleted"
    ]
    semaphore = asyncio.Semaphore(_FETCH_CONCURRENCY)

    async def fetch(changed: ChangedFile) -> SourceFile | None:
        async with semaphore:
            try:
                content = await client.fetch_file(
                    pr.repository_id, changed.path, commit=pr.head_sha
                )
            except GitHubClientError as exc:
                logger.warning("source_file_unavailable", path=changed.path, reason=str(exc))
                return None
            return SourceFile(path=changed.path, content=content)

    fetched = await asyncio.gather(*(fetch(changed) for changed in candidates))
    return SourceSnapshot(
        source="github_pr",
        version=pr.head_sha,
        raw_input=pr.diff,
        anchors=tuple(line_anchors(pr.changed_files)),
        changed_files=pr.changed_files,
        source_files=tuple(file for file in fetched if file is not None),
    )
