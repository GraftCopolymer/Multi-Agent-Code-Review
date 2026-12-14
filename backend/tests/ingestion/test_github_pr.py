import subprocess
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from code_review.ingestion.diff import LineAnchor, line_anchors, parse_diff
from code_review.ingestion.github import (
    GitHubAuthError,
    GitHubClient,
    GitHubClientError,
    GitHubForbiddenError,
    GitHubMovedError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubResponseError,
    PullRequestRef,
    RevisionConflict,
    parse_pr_url,
    snapshot_from_pr,
)
from code_review.ingestion.repository import prepare_repository


def test_pr_url_accepts_common_variants() -> None:
    expected = PullRequestRef(owner="pallets", repo="flask", number=5918)
    for url in (
        "https://github.com/pallets/flask/pull/5918/files",
        "https://github.com/pallets/flask/pull/5918/commits",
        "https://github.com/pallets/flask/pull/5918?diff=split",
        "https://github.com/pallets/flask/pull/5918#discussion_r1",
        "https://www.github.com/pallets/flask/pull/5918",
        "http://github.com/pallets/flask/pull/5918",
    ):
        assert parse_pr_url(url) == expected, url
    with pytest.raises(ValueError):
        parse_pr_url("https://gitlab.com/pallets/flask/pull/5918")

API_BASE = "https://api.github.test"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
REF = PullRequestRef(owner="octocat", repo="demo", number=1347)
PR_PAYLOAD = {
    "number": 1347,
    "base": {"sha": "base123", "ref": "main"},
    "head": {"sha": "head456"},
    "changed_files": 3,
}
MERGE_BASE_PAYLOAD = {"merge_base_commit": {"sha": "merge789"}}


def _renamed_diff() -> str:
    return (FIXTURES / "renamed.diff").read_text(encoding="utf-8")


def test_pr_url_parsing_rejects_invalid() -> None:
    with pytest.raises(ValueError):
        parse_pr_url("https://github.com/octocat/demo/issues/9")
    ref = parse_pr_url("https://github.com/octocat/demo/pull/1347/")
    assert ref == PullRequestRef(owner="octocat", repo="demo", number=1347)


async def test_pr_fetches_metadata_and_merge_base_without_diff() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        if request.url.path.endswith("/compare/base123...head456"):
            return httpx.Response(200, json=MERGE_BASE_PAYLOAD)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        snapshot = await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)

    assert snapshot.repository_id == "octocat/demo"
    assert snapshot.number == 1347
    assert snapshot.base_ref == "main"
    assert snapshot.base_sha == "base123"
    assert snapshot.head_sha == "head456"
    assert snapshot.merge_base_sha == "merge789"
    assert snapshot.changed_files_count == 3
    compare_paths = [request.url.path for request in requests if "/compare/" in request.url.path]
    assert compare_paths == ["/repos/octocat/demo/compare/base123...head456"]
    # 不再请求 GitHub 渲染的 diff 文本
    assert all(
        request.headers.get("accept") != "application/vnd.github.diff" for request in requests
    )


async def test_expected_head_mismatch_rejects_before_compare() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        return httpx.Response(200, json=MERGE_BASE_PAYLOAD)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RevisionConflict, match="head999"):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF, expected_head="head999")

    assert all("/compare/" not in request.url.path for request in requests)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"number": 1347, "base": {}, "head": {}}, "提交信息"),
        ({"number": 1347, "base": {"sha": "b"}, "head": {"sha": "h"}}, None),
        (
            {
                "number": 1347,
                "base": {"sha": "b", "ref": "main"},
                "head": {"sha": "h"},
                "changed_files": "3",
            },
            "提交标识",
        ),
    ],
)
async def test_malformed_pr_payloads_are_rejected(payload: dict, message: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubResponseError) as excinfo:
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)

    assert message is None or message in str(excinfo.value)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"merge_base_commit": {}}, None),
        ({"merge_base_commit": {"sha": ""}}, None),
        ({}, None),
    ],
)
async def test_malformed_merge_base_payloads_are_rejected(payload: dict, message: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubResponseError):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)


@pytest.mark.parametrize(
    ("status", "expected"),
    [(404, GitHubNotFoundError), (403, GitHubForbiddenError)],
)
async def test_repository_access_errors_are_classified(
    status: int, expected: type[GitHubClientError]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"message": "blocked"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer ms-secret-token"},
    ) as client:
        with pytest.raises(expected) as excinfo:
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)

    assert "ms-secret-token" not in str(excinfo.value)


def test_renamed_file_preserves_old_and_new_anchors() -> None:
    files = parse_diff(_renamed_diff())
    assert len(files) == 1
    file = files[0]
    assert file.path == "src/new_name.py"
    assert file.old_path == "src/old_name.py"
    assert file.is_binary is False
    assert len(file.hunks) == 1

    anchors = line_anchors(files)
    assert LineAnchor(path="src/old_name.py", side="old", line=2) in anchors
    assert LineAnchor(path="src/new_name.py", side="new", line=2) in anchors


async def test_moved_repo_is_classified() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://api.github.test/repositories/1/pulls/1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubMovedError) as excinfo:
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)

    assert "/repos/octocat/demo/pulls/1347" in str(excinfo.value)


@pytest.mark.parametrize(
    ("extra_headers", "expected"),
    [
        ({"x-ratelimit-remaining": "0"}, GitHubRateLimitError),
        ({"retry-after": "30"}, GitHubRateLimitError),
        ({}, GitHubForbiddenError),
    ],
)
async def test_forbidden_status_is_subclassified(
    extra_headers: dict[str, str], expected: type[GitHubClientError]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, headers=extra_headers)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(expected):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)


async def test_rate_limited_429_is_classified() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubRateLimitError):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)


async def test_auth_error_is_classified() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubAuthError):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)


async def test_malformed_json_is_classified() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>oops</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubResponseError):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)


async def test_missing_commit_shas_are_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"number": 1347, "base": {}, "head": {}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GitHubResponseError):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={"GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin"},
    )
    return result.stdout.strip()


def _commit_all(cwd: Path, message: str) -> str:
    _git(cwd, "add", "-A")
    _git(
        cwd,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(cwd, "rev-parse", "HEAD")


def _pr_repo(tmp_path: Path) -> tuple[Path, str, str, str]:
    """构造 PR 场景：main 停在 base，PR 提交新增/修改/删除/二进制各一个文件。"""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    (origin / "kept.py").write_text("VALUE = 1\n", encoding="utf-8")
    (origin / "removed.py").write_text("OLD = 1\n", encoding="utf-8")
    (origin / "img.bin").write_bytes(b"\x00\x01\x02binary")
    base = _commit_all(origin, "base")
    _git(origin, "checkout", "-q", "--detach")
    (origin / "added.py").write_text("NEW = 1\n", encoding="utf-8")
    (origin / "kept.py").write_text("VALUE = 2\n", encoding="utf-8")
    (origin / "removed.py").unlink()
    (origin / "img.bin").write_bytes(b"\x00\xff\xffbinary2")
    head = _commit_all(origin, "pr")
    _git(origin, "update-ref", "refs/pull/1347/head", head)
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    _git(origin, "config", "uploadpack.allowFilter", "true")
    return origin, base, head, "main"


def _metadata_handler(
    origin: Path, base: str, head: str, base_ref: str
) -> Callable[[httpx.Request], httpx.Response]:
    count = 4  # added.py、kept.py、removed.py、img.bin

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(
                200,
                json={
                    "number": 1347,
                    "base": {"sha": base, "ref": base_ref},
                    "head": {"sha": head},
                    "changed_files": count,
                },
            )
        if "/compare/" in request.url.path:
            return httpx.Response(200, json={"merge_base_commit": {"sha": base}})
        return httpx.Response(404)

    return handler


async def test_snapshot_from_pr_reads_local_checkout(tmp_path: Path) -> None:
    origin, base, head, base_ref = _pr_repo(tmp_path)

    async with httpx.AsyncClient(transport=httpx.MockTransport(
        _metadata_handler(origin, base, head, base_ref)
    )) as http:
        pr = await GitHubClient(http, api_base=API_BASE).fetch_pr(REF)
    checkout = await prepare_repository(
        str(origin),
        commit=head,
        fetch_ref="refs/pull/1347/head",
        workspace=tmp_path / "repos",
        base_ref=base_ref,
        merge_base=base,
    )
    snapshot = snapshot_from_pr(pr, checkout)

    assert snapshot.source == "github_pr"
    assert snapshot.version == head
    assert snapshot.merge_base_sha == base
    assert snapshot.declared_changed_files == 4
    assert snapshot.raw_input == checkout.diff
    assert snapshot.repository == checkout
    # 删除与二进制文件跳过，其余读自本地工作树
    assert [file.path for file in snapshot.source_files] == ["added.py", "kept.py"]
    contents = {file.path: file.content for file in snapshot.source_files}
    assert contents["added.py"] == "NEW = 1\n"
    assert contents["kept.py"] == "VALUE = 2\n"
    paths = [changed.path for changed in snapshot.changed_files]
    assert paths == ["added.py", "img.bin", "kept.py", "removed.py"]
    statuses = {changed.path: changed.status for changed in snapshot.changed_files}
    assert statuses == {
        "added.py": "added",
        "img.bin": "modified",
        "kept.py": "modified",
        "removed.py": "deleted",
    }
    assert snapshot.anchors
    assert any(anchor.path == "removed.py" and anchor.side == "old" for anchor in snapshot.anchors)


async def test_snapshot_from_pr_skips_unreadable_files(tmp_path: Path) -> None:
    origin, base, head, base_ref = _pr_repo(tmp_path)

    async with httpx.AsyncClient(transport=httpx.MockTransport(
        _metadata_handler(origin, base, head, base_ref)
    )) as http:
        pr = await GitHubClient(http, api_base=API_BASE).fetch_pr(REF)
    checkout = await prepare_repository(
        str(origin),
        commit=head,
        fetch_ref="refs/pull/1347/head",
        workspace=tmp_path / "repos",
        base_ref=base_ref,
        merge_base=base,
    )
    # 模拟检出不完整：工作树缺少一个变更文件
    (checkout.root / "added.py").unlink()

    snapshot = snapshot_from_pr(pr, checkout)

    assert [file.path for file in snapshot.source_files] == ["kept.py"]


async def test_snapshot_requires_local_diff(tmp_path: Path) -> None:
    origin, base, head, base_ref = _pr_repo(tmp_path)

    async with httpx.AsyncClient(transport=httpx.MockTransport(
        _metadata_handler(origin, base, head, base_ref)
    )) as http:
        pr = await GitHubClient(http, api_base=API_BASE).fetch_pr(REF)
    checkout = await prepare_repository(
        str(origin),
        commit=head,
        fetch_ref=f"refs/pull/{REF.number}/head",
        workspace=tmp_path / "repos",
    )

    with pytest.raises(ValueError, match="diff"):
        snapshot_from_pr(pr, checkout)
