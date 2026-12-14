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
PR_PAYLOAD = {"number": 1347, "base": {"sha": "base123"}, "head": {"sha": "head456"}}


def _renamed_diff() -> str:
    return (FIXTURES / "renamed.diff").read_text(encoding="utf-8")


def test_pr_url_parsing_rejects_invalid() -> None:
    with pytest.raises(ValueError):
        parse_pr_url("https://github.com/octocat/demo/issues/9")
    ref = parse_pr_url("https://github.com/octocat/demo/pull/1347/")
    assert ref == PullRequestRef(owner="octocat", repo="demo", number=1347)


async def test_pr_uses_pinned_commit_pair() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        if "/compare/" in request.url.path:
            return httpx.Response(200, text=_renamed_diff())
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        snapshot = await GitHubClient(client, api_base=API_BASE).fetch_pr(REF)

    assert snapshot.repository_id == "octocat/demo"
    assert snapshot.number == 1347
    assert snapshot.base_sha == "base123"
    assert snapshot.head_sha == "head456"
    compare_paths = [request.url.path for request in requests if "/compare/" in request.url.path]
    assert compare_paths == ["/repos/octocat/demo/compare/base123...head456"]
    diff_requests = [request for request in requests if "/compare/" in request.url.path]
    assert diff_requests[0].headers["Accept"] == "application/vnd.github.diff"
    assert snapshot.changed_files[0].path == "src/new_name.py"


async def test_expected_head_mismatch_rejects_before_fetching_diff() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        return httpx.Response(200, text=_renamed_diff())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RevisionConflict, match="head999"):
            await GitHubClient(client, api_base=API_BASE).fetch_pr(REF, expected_head="head999")

    assert all("/compare/" not in request.url.path for request in requests)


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


async def test_fetch_file_reads_pinned_commit() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/repos/octocat/demo/contents/src/app.py":
            return httpx.Response(200, text="print('hi')\n")
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        content = await GitHubClient(client, api_base=API_BASE).fetch_file(
            "octocat/demo", "src/app.py", commit="head456"
        )

    assert content == "print('hi')\n"
    request = requests[0]
    assert request.url.params["ref"] == "head456"
    assert request.headers["Accept"] == "application/vnd.github.raw"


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


async def test_fetch_file_encodes_special_paths() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, text="x = 1\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await GitHubClient(client, api_base=API_BASE).fetch_file(
            "octocat/demo", "src/c#dir/a?b.py", commit="head456"
        )

    raw_path = captured[0].url.raw_path.decode()
    assert raw_path == "/repos/octocat/demo/contents/src/c%23dir/a%3Fb.py?ref=head456"


_SNAPSHOT_DIFF = (
    "diff --git a/added.py b/added.py\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/added.py\n"
    "@@ -0,0 +1 @@\n"
    "+X = 1\n"
    "diff --git a/removed.py b/removed.py\n"
    "deleted file mode 100644\n"
    "--- a/removed.py\n"
    "+++ /dev/null\n"
    "@@ -1 +0,0 @@\n"
    "-X = 1\n"
    "diff --git a/img.png b/img.png\n"
    "Binary files a/img.png and b/img.png differ\n"
    "diff --git a/kept.py b/kept.py\n"
    "--- a/kept.py\n"
    "+++ b/kept.py\n"
    "@@ -1 +1 @@\n"
    "-A\n"
    "+B\n"
)


async def test_snapshot_from_pr_skips_deleted_and_binary() -> None:
    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        if "/compare/" in request.url.path:
            return httpx.Response(200, text=_SNAPSHOT_DIFF)
        fetched.append(request.url.path)
        if request.url.path.endswith("added.py"):
            return httpx.Response(200, text="X = 1\n")
        if request.url.path.endswith("kept.py"):
            return httpx.Response(200, text="B\n")
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        github = GitHubClient(http, api_base=API_BASE)
        pr = await github.fetch_pr(REF)
        snapshot = await snapshot_from_pr(github, pr)

    assert [file.path for file in snapshot.source_files] == ["added.py", "kept.py"]
    assert snapshot.version == "head456"
    assert not any("removed.py" in path or "img.png" in path for path in fetched)


async def test_snapshot_from_pr_fetches_concurrently() -> None:
    import asyncio
    import time

    diff = "".join(
        f"diff --git a/f{i}.py b/f{i}.py\n--- a/f{i}.py\n+++ b/f{i}.py\n@@ -1 +1 @@\n-a\n+b\n"
        for i in range(3)
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(200, json=PR_PAYLOAD)
        if "/compare/" in request.url.path:
            return httpx.Response(200, text=diff)
        await asyncio.sleep(0.2)
        return httpx.Response(200, text="x\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        github = GitHubClient(http, api_base=API_BASE)
        pr = await github.fetch_pr(REF)
        start = time.monotonic()
        snapshot = await snapshot_from_pr(github, pr)
        elapsed = time.monotonic() - start

    assert len(snapshot.source_files) == 3
    assert elapsed < 0.5
