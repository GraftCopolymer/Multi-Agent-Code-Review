import re

import httpx
import structlog
from pydantic import BaseModel, ConfigDict

from code_review.ingestion.diff import ChangedFile, line_anchors, parse_diff
from code_review.parsing.context import SourceFile, SourceSnapshot

logger = structlog.get_logger()

_PR_URL = re.compile(r"^https?://github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)/?$", re.IGNORECASE)
_DIFF_MEDIA = "application/vnd.github.diff"
_RAW_MEDIA = "application/vnd.github.raw"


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


class GitHubNotFoundError(GitHubClientError):
    pass


class GitHubForbiddenError(GitHubClientError):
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


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code < 400:
        return
    path = response.request.url.path
    if response.status_code == 404:
        raise GitHubNotFoundError(f"GitHub 资源不存在: {path}")
    if response.status_code == 403:
        raise GitHubForbiddenError(f"GitHub 访问被拒绝: {path}")
    raise GitHubClientError(f"GitHub 请求失败: {response.status_code} {path}")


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
        payload = response.json()
        try:
            base_sha = payload["base"]["sha"]
            head_sha = payload["head"]["sha"]
        except (KeyError, TypeError) as exc:
            raise GitHubResponseError(f"PR 响应缺少提交信息: {pr_path}") from exc
        if expected_head is not None and expected_head != head_sha:
            raise RevisionConflict(f"预期评审版本 {expected_head} 与实际 head {head_sha} 不一致")
        compare_path = f"/repos/{ref.owner}/{ref.repo}/compare/{base_sha}...{head_sha}"
        diff_response = await self._client.get(
            f"{self._api_base}{compare_path}", headers={"Accept": _DIFF_MEDIA}
        )
        _raise_for_status(diff_response)
        diff = diff_response.text
        return PrSnapshot(
            repository_id=f"{ref.owner}/{ref.repo}",
            number=ref.number,
            base_sha=base_sha,
            head_sha=head_sha,
            diff=diff,
            changed_files=tuple(parse_diff(diff)),
        )

    async def fetch_file(self, repository_id: str, path: str, *, commit: str) -> str:
        file_path = f"/repos/{repository_id}/contents/{path}"
        response = await self._client.get(
            f"{self._api_base}{file_path}",
            params={"ref": commit},
            headers={"Accept": _RAW_MEDIA},
        )
        _raise_for_status(response)
        if "json" in response.headers.get("content-type", ""):
            raise GitHubResponseError(f"文件内容响应不是原始文本: {file_path}")
        return response.text


async def snapshot_from_pr(client: GitHubClient, pr: PrSnapshot) -> SourceSnapshot:
    """把已固定的 PR 快照转换为评审快照；源文件内容按 head 提交尽力获取。"""
    source_files: list[SourceFile] = []
    for changed in pr.changed_files:
        if changed.is_binary:
            continue
        try:
            content = await client.fetch_file(pr.repository_id, changed.path, commit=pr.head_sha)
        except GitHubClientError as exc:
            logger.warning("source_file_unavailable", path=changed.path, reason=str(exc))
            continue
        source_files.append(SourceFile(path=changed.path, content=content))
    return SourceSnapshot(
        source="github_pr",
        version=pr.head_sha,
        raw_input=pr.diff,
        anchors=tuple(line_anchors(pr.changed_files)),
        changed_files=pr.changed_files,
        source_files=tuple(source_files),
    )
