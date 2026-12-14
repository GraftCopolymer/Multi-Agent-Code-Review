from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict
from tree_sitter import Node
from tree_sitter_language_pack import get_parser

from code_review.ingestion.diff import ChangedFile, LineAnchor
from code_review.ingestion.repository import RepositoryCheckout

_SCOPE_NODES_BY_LANGUAGE: dict[str, frozenset[str]] = {
    "python": frozenset({"function_definition", "class_definition", "decorated_definition"}),
    "java": frozenset(
        {
            "method_declaration",
            "constructor_declaration",
            "class_declaration",
            "interface_declaration",
            "enum_declaration",
            "record_declaration",
        }
    ),
    "go": frozenset({"function_declaration", "method_declaration"}),
    "rust": frozenset({"function_item", "impl_item", "trait_item"}),
    "c": frozenset({"function_definition"}),
    "cpp": frozenset({"function_definition", "class_specifier", "struct_specifier"}),
    "csharp": frozenset(
        {
            "method_declaration",
            "constructor_declaration",
            "class_declaration",
            "interface_declaration",
            "struct_declaration",
            "record_declaration",
        }
    ),
    "ruby": frozenset({"method", "singleton_method", "class", "module"}),
    "php": frozenset(
        {"function_definition", "method_declaration", "class_declaration", "interface_declaration"}
    ),
}

_JAVASCRIPT_SCOPES = frozenset(
    {
        "function_declaration",
        "function",
        "generator_function",
        "generator_function_declaration",
        "arrow_function",
        "method_definition",
        "class_declaration",
        "class",
    }
)
_TYPESCRIPT_SCOPES = _JAVASCRIPT_SCOPES | {
    "function_signature",
    "method_signature",
    "abstract_class_declaration",
    "interface_declaration",
}
_SCOPE_NODES_BY_LANGUAGE["javascript"] = _JAVASCRIPT_SCOPES
_SCOPE_NODES_BY_LANGUAGE["typescript"] = _TYPESCRIPT_SCOPES
_SCOPE_NODES_BY_LANGUAGE["tsx"] = _TYPESCRIPT_SCOPES

_LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
}


class SourceFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    content: str


class SourceSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: str
    version: str
    raw_input: str
    anchors: tuple[LineAnchor, ...] = ()
    changed_files: tuple[ChangedFile, ...] = ()
    source_files: tuple[SourceFile, ...] = ()
    repository: RepositoryCheckout | None = None
    merge_base_sha: str | None = None
    declared_changed_files: int | None = None


class ContextBlock(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    start_line: int
    end_line: int
    content: str
    origin: Literal["file", "tree_sitter"]


class ReviewContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_input: str
    anchors: tuple[LineAnchor, ...]
    file_blocks: tuple[ContextBlock, ...] = ()
    related_blocks: tuple[ContextBlock, ...] = ()


def _language_for(path: str) -> str | None:
    return _LANGUAGE_BY_SUFFIX.get(Path(path).suffix.lower())


def _covers(node: Node, line: int) -> bool:
    return node.start_point.row + 1 <= line <= node.end_point.row + 1


def _enclosing_blocks(file: SourceFile, anchor_lines: set[int]) -> list[ContextBlock]:
    language = _language_for(file.path)
    if language is None:
        return []
    scope_nodes = _SCOPE_NODES_BY_LANGUAGE.get(language)
    if scope_nodes is None:
        return []
    parser = get_parser(cast("Any", language))
    source = file.content.encode("utf-8")
    tree = parser.parse(source)
    candidates: list[Node] = []
    stack: list[Node] = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.is_named and node.type in scope_nodes:
            candidates.append(node)
        stack.extend(child for child in node.children if child.is_named)
    blocks: dict[tuple[int, int], ContextBlock] = {}
    for line in sorted(anchor_lines):
        covering = [node for node in candidates if _covers(node, line)]
        if not covering:
            continue
        node = min(covering, key=lambda n: (n.end_point.row - n.start_point.row, n.start_point.row))
        key = (node.start_point.row + 1, node.end_point.row + 1)
        if key in blocks:
            continue
        blocks[key] = ContextBlock(
            path=file.path,
            start_line=key[0],
            end_line=key[1],
            content=source[node.start_byte : node.end_byte].decode("utf-8"),
            origin="tree_sitter",
        )
    return [blocks[key] for key in sorted(blocks)]


def _file_block(file: SourceFile) -> ContextBlock:
    return ContextBlock(
        path=file.path,
        start_line=1,
        end_line=len(file.content.splitlines()),
        content=file.content,
        origin="file",
    )


def build_context(
    snapshot: SourceSnapshot,
    *,
    use_tree_sitter: bool,
    max_context_bytes: int,
    context_level: Literal["diff", "files", "repository"] = "files",
) -> ReviewContext:
    if context_level == "diff":
        return ReviewContext(raw_input=snapshot.raw_input, anchors=snapshot.anchors)
    remaining = max_context_bytes
    file_blocks: list[ContextBlock] = []
    related_blocks: list[ContextBlock] = []
    for file in sorted(snapshot.source_files, key=lambda item: item.path):
        content_bytes = len(file.content.encode("utf-8"))
        if content_bytes <= remaining:
            file_blocks.append(_file_block(file))
            remaining -= content_bytes
            continue
        if not use_tree_sitter:
            continue
        anchor_lines = {
            anchor.line
            for anchor in snapshot.anchors
            if anchor.path == file.path and anchor.side == "new"
        }
        if not anchor_lines:
            # 纯删除 hunk 没有 new 侧锚点，用 hunk 在新文件中的起始行定位包围作用域
            hunks = next(
                (changed.hunks for changed in snapshot.changed_files if changed.path == file.path),
                (),
            )
            anchor_lines = {hunk.new_start for hunk in hunks if hunk.new_start > 0}
        if not anchor_lines:
            continue
        for block in _enclosing_blocks(file, anchor_lines):
            block_bytes = len(block.content.encode("utf-8"))
            if block_bytes > remaining:
                continue
            related_blocks.append(block)
            remaining -= block_bytes
    return ReviewContext(
        raw_input=snapshot.raw_input,
        anchors=snapshot.anchors,
        file_blocks=tuple(file_blocks),
        related_blocks=tuple(related_blocks),
    )
