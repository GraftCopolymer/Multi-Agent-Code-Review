import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from code_review.ingestion.repository import RepositoryCheckout
from code_review.review.contracts import ToolPolicy
from code_review.review.tooling import JsonTool

_MAX_FILE_BYTES = 1_000_000
_PREVIEW_CHARS = 200

__all__ = [
    "FileSlice",
    "ReadLinesInput",
    "ReadLinesTool",
    "RepositoryTools",
    "SearchTextInput",
    "SearchTextTool",
    "SymbolTextInput",
    "LocateSymbolTool",
    "ToolPolicy",
    "ToolHit",
    "repository_tools",
]


class ToolHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    line: int
    preview: str


class FileSlice(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    start_line: int
    lines: tuple[str, ...]
    truncated: bool


class SearchTextInput(BaseModel):
    query: str = Field(min_length=1)
    glob: str | None = None


class SymbolTextInput(BaseModel):
    name: str = Field(min_length=1)


class ReadLinesInput(BaseModel):
    path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


def _resolve(checkout: RepositoryCheckout, relative: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute():
        raise ValueError(f"路径必须是仓库内的相对路径: {relative}")
    root = checkout.root.resolve()
    resolved = (root / candidate).resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"路径越出仓库范围: {relative}")
    git_dir = root / ".git"
    if resolved == git_dir or git_dir in resolved.parents:
        raise ValueError("不能访问 .git 目录")
    return resolved


def _text_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.is_symlink():
            continue  # 符号链接可能指向检出目录之外
        if path.stat().st_size > _MAX_FILE_BYTES:
            continue
        if b"\x00" in path.read_bytes():
            continue
        files.append(path)
    return files


_DEFAULT_POLICY = ToolPolicy()


class RepositoryTools:
    """限定在单次评审检出版本内的只读浏览工具：文本搜索、符号定位、按行读取。"""

    def __init__(
        self, checkout: RepositoryCheckout, *, policy: ToolPolicy = _DEFAULT_POLICY
    ) -> None:
        self.checkout = checkout
        self.policy = policy

    async def search_text(self, query: str, *, glob: str | None = None) -> list[ToolHit]:
        pattern = re.compile(re.escape(query), re.IGNORECASE)
        root = self.checkout.root
        hits: list[ToolHit] = []
        for path in _text_files(root):
            relative = path.relative_to(root).as_posix()
            if glob is not None and not Path(relative).match(glob):
                continue
            for number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
            ):
                if pattern.search(line):
                    hits.append(
                        ToolHit(
                            path=relative,
                            line=number,
                            preview=line.strip()[:_PREVIEW_CHARS],
                        )
                    )
                    if len(hits) >= self.policy.max_results:
                        return hits
        return hits

    async def locate_symbol(self, name: str) -> list[ToolHit]:
        pattern = re.compile(rf"\b{re.escape(name)}\b")
        root = self.checkout.root
        hits: list[ToolHit] = []
        for path in _text_files(root):
            relative = path.relative_to(root).as_posix()
            for number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
            ):
                if pattern.search(line):
                    hits.append(
                        ToolHit(
                            path=relative,
                            line=number,
                            preview=line.strip()[:_PREVIEW_CHARS],
                        )
                    )
                    if len(hits) >= self.policy.max_results:
                        return hits
        return hits

    async def read_lines(self, path: str, start: int, end: int) -> FileSlice:
        resolved = _resolve(self.checkout, path)
        all_lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
        start_line = max(start, 1)
        end_line = min(end, len(all_lines))
        selected: list[str] = []
        used = 0
        truncated = False
        for number in range(start_line, end_line + 1):
            line = all_lines[number - 1]
            size = len(line.encode("utf-8")) + 1
            if used + size > self.policy.max_bytes:
                truncated = True
                break
            selected.append(line)
            used += size
        return FileSlice(
            path=path,
            start_line=start_line,
            lines=tuple(selected),
            truncated=truncated or end_line < end,
        )


class SearchTextTool(JsonTool[SearchTextInput]):
    name = "search_text"
    description = (
        "在本次评审检出的仓库版本中做大小写不敏感的文本搜索，"
        "返回命中的文件、行号与行内容摘要。可用 glob 限定文件名（如 *.py）。"
    )
    input_model = SearchTextInput

    def __init__(self, tools: RepositoryTools) -> None:
        self._tools = tools

    async def invoke(self, payload: SearchTextInput) -> dict[str, Any]:
        hits = await self._tools.search_text(payload.query, glob=payload.glob)
        return {"hits": [hit.model_dump() for hit in hits]}


class LocateSymbolTool(JsonTool[SymbolTextInput]):
    name = "locate_symbol"
    description = "按词边界定位符号在仓库中的出现位置（定义与引用），返回文件、行号与摘要。"
    input_model = SymbolTextInput

    def __init__(self, tools: RepositoryTools) -> None:
        self._tools = tools

    async def invoke(self, payload: SymbolTextInput) -> dict[str, Any]:
        hits = await self._tools.locate_symbol(payload.name)
        return {"hits": [hit.model_dump() for hit in hits]}


class ReadLinesTool(JsonTool[ReadLinesInput]):
    name = "read_lines"
    description = "按行号区间读取仓库中指定文件的内容，返回带行号起点的行列表。"
    input_model = ReadLinesInput

    def __init__(self, tools: RepositoryTools) -> None:
        self._tools = tools

    async def invoke(self, payload: ReadLinesInput) -> dict[str, Any]:
        slice = await self._tools.read_lines(payload.path, payload.start_line, payload.end_line)
        return {"slice": slice.model_dump()}

    def _truncated(self, result: dict[str, Any]) -> bool:
        slice = result.get("slice", {})
        return bool(slice.get("truncated", False)) if isinstance(slice, dict) else False


def repository_tools(
    checkout: RepositoryCheckout,
) -> tuple[SearchTextTool, LocateSymbolTool, ReadLinesTool]:
    """把检出版本的浏览能力包装为三个工具实例，供 ToolRegistry 登记。"""
    tools = RepositoryTools(checkout)
    return (SearchTextTool(tools), LocateSymbolTool(tools), ReadLinesTool(tools))
