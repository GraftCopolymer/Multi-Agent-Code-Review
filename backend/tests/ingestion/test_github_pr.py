from pathlib import Path

import httpx
import pytest

from code_review.ingestion.diff import LineAnchor, line_anchors, parse_diff
from code_review.ingestion.github import (
    GitHubClient,
    GitHubClientError,
    GitHubForbiddenError,
    GitHubNotFoundError,
    PullRequestRef,
    RevisionConflict,
    parse_pr_url,
)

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
