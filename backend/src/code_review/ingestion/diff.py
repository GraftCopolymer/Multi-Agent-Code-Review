import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_GIT_QUOTED_PAIR = re.compile(r'^diff --git "(a/.*?)" "(b/.*)"$')

_FileStatus = Literal["added", "modified", "deleted", "renamed"]

_ESCAPES = {
    '"': b'"',
    "\\": b"\\",
    "t": b"\t",
    "n": b"\n",
    "r": b"\r",
    "a": b"\a",
    "b": b"\b",
    "f": b"\f",
    "v": b"\v",
}


class LineAnchor(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    side: Literal["old", "new"]
    line: int


class DiffEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["added", "removed", "context"]
    old_line: int | None
    new_line: int | None
    text: str


class Hunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    old_start: int
    old_length: int
    new_start: int
    new_length: int
    entries: tuple[DiffEntry, ...]


class ChangedFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    old_path: str | None
    status: _FileStatus
    is_binary: bool
    hunks: tuple[Hunk, ...]


def _decode_quoted_path(body: str) -> str:
    """解码 git 引号路径内的八进制字节转义与常见转义序列。"""
    out = bytearray()
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt in "01234567":
                digits = ""
                while (
                    len(digits) < 3
                    and index + 1 + len(digits) < len(body)
                    and body[index + 1 + len(digits)] in "01234567"
                ):
                    digits += body[index + 1 + len(digits)]
                out.append(int(digits, 8))
                index += 1 + len(digits)
                continue
            if nxt in _ESCAPES:
                out.extend(_ESCAPES[nxt])
                index += 2
                continue
        out.extend(char.encode("utf-8"))
        index += 1
    return out.decode("utf-8", errors="replace")


def _strip_path_marker(raw: str) -> str | None:
    path = raw.strip()
    if len(path) >= 2 and path.startswith('"') and path.endswith('"'):
        path = _decode_quoted_path(path[1:-1])
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        return path[2:]
    return path


def _header_path(raw: str) -> str | None:
    # --- / +++ 行可能带 "\t<时间戳>" 后缀
    return _strip_path_marker(raw.split("\t", 1)[0])


def _binary_sides(line: str) -> tuple[str | None, str | None]:
    body = line.removeprefix("Binary files ").removesuffix(" differ")
    if " and " not in body:
        return None, None
    old, new = body.split(" and ", 1)
    return _strip_path_marker(old), _strip_path_marker(new)


def _git_header_paths(line: str) -> tuple[str | None, str | None]:
    body = line[len("diff --git ") :]
    if body.startswith('"'):
        match = _GIT_QUOTED_PAIR.match(line)
        if match is None:
            return None, None
        return _strip_path_marker(match.group(1)), _strip_path_marker(match.group(2))
    marker = body.find(" b/")
    if marker == -1:
        return None, None
    return _strip_path_marker(body[:marker]), _strip_path_marker(body[marker + 1 :])


def _parse_hunk(lines: list[str], start: int, header: re.Match[str]) -> tuple[Hunk, int]:
    old_line = int(header.group(1))
    new_line = int(header.group(3))
    old_remaining = int(header.group(2) or 1)
    new_remaining = int(header.group(4) or 1)
    entries: list[DiffEntry] = []
    index = start + 1
    while index < len(lines) and (old_remaining > 0 or new_remaining > 0):
        line = lines[index]
        if line.startswith("\\"):
            index += 1
            continue
        marker = line[:1]
        if marker == "+" and new_remaining > 0:
            entries.append(
                DiffEntry(kind="added", old_line=None, new_line=new_line, text=line[1:])
            )
            new_line += 1
            new_remaining -= 1
        elif marker == "-" and old_remaining > 0:
            entries.append(
                DiffEntry(kind="removed", old_line=old_line, new_line=None, text=line[1:])
            )
            old_line += 1
            old_remaining -= 1
        elif marker == " " or line == "":
            entries.append(
                DiffEntry(kind="context", old_line=old_line, new_line=new_line, text=line[1:])
            )
            old_line += 1
            new_line += 1
            old_remaining -= 1
            new_remaining -= 1
        else:
            break
        index += 1
    hunk = Hunk(
        old_start=int(header.group(1)),
        old_length=int(header.group(2) or 1),
        new_start=int(header.group(3)),
        new_length=int(header.group(4) or 1),
        entries=tuple(entries),
    )
    return hunk, index


def _status(old_side: str | None, new_side: str | None, path: str) -> _FileStatus:
    if old_side is None:
        return "added"
    if new_side is None:
        return "deleted"
    if old_side != path:
        return "renamed"
    return "modified"


def parse_diff(diff: str) -> list[ChangedFile]:
    lines = [line[:-1] if line.endswith("\r") else line for line in diff.split("\n")]
    files: list[ChangedFile] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.startswith("diff --git "):
            index += 1
            continue
        old_side, new_side = _git_header_paths(line)
        index += 1
        is_binary = False
        hunks: list[Hunk] = []
        while index < len(lines) and not lines[index].startswith("diff --git "):
            line = lines[index]
            if line.startswith("@@ "):
                header = _HUNK_HEADER.match(line)
                if header is not None:
                    hunk, index = _parse_hunk(lines, index, header)
                    hunks.append(hunk)
                    continue
            elif line.startswith("--- "):
                old_side = _header_path(line[4:])
            elif line.startswith("+++ "):
                new_side = _header_path(line[4:])
            elif line.startswith("rename from "):
                old_side = line[len("rename from ") :]
            elif line.startswith("rename to "):
                new_side = line[len("rename to ") :]
            elif line.startswith("copy from "):
                old_side = line[len("copy from ") :]
            elif line.startswith("copy to "):
                new_side = line[len("copy to ") :]
            elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                is_binary = True
                if line.startswith("Binary files "):
                    old_side, new_side = _binary_sides(line)
            index += 1
        path = new_side if new_side is not None else old_side
        if path is None:
            continue
        renamed = old_side is not None and new_side is not None and old_side != path
        old_path = old_side if renamed else None
        files.append(
            ChangedFile(
                path=path,
                old_path=old_path,
                status=_status(old_side, new_side, path),
                is_binary=is_binary,
                hunks=tuple(hunks),
            )
        )
    return files


def line_anchors(files: list[ChangedFile] | tuple[ChangedFile, ...]) -> list[LineAnchor]:
    anchors: list[LineAnchor] = []
    for file in files:
        for hunk in file.hunks:
            for entry in hunk.entries:
                if entry.kind == "removed":
                    assert entry.old_line is not None
                    anchors.append(
                        LineAnchor(path=file.old_path or file.path, side="old", line=entry.old_line)
                    )
                elif entry.kind == "added":
                    assert entry.new_line is not None
                    anchors.append(LineAnchor(path=file.path, side="new", line=entry.new_line))
    return anchors


def _split_blocks(diff: str) -> list[list[str]]:
    """按 diff --git 边界切成文件块，每块保留行（含换行符已剥离）。"""
    lines = diff.split("\n")
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in lines:
        if line.startswith("diff --git "):
            if current is not None:
                blocks.append(current)
            current = [line]
        elif current is not None:
            current.append(line)
    if current is not None:
        blocks.append(current)
    return blocks


def _block_header_and_hunks(block: list[str]) -> tuple[list[str], list[list[str]]]:
    header: list[str] = []
    hunks: list[list[str]] = []
    current_hunk: list[str] | None = None
    for line in block:
        if line.startswith("@@ "):
            current_hunk = [line]
            hunks.append(current_hunk)
        elif current_hunk is not None:
            current_hunk.append(line)
        else:
            header.append(line)
    return header, hunks


def _compress_hunk(hunk: list[str], context_lines: int) -> list[str] | None:
    """丢弃纯上下文行，保留变更行及其 ±context_lines 邻域，重算 hunk 头。"""
    header = _HUNK_HEADER.match(hunk[0])
    if header is None:
        return None
    old_line = int(header.group(1))
    new_line = int(header.group(3))
    entries: list[tuple[int | None, int | None, str]] = []
    for line in hunk[1:]:
        if line.startswith("\\"):
            entries.append((None, None, line))
            continue
        marker = line[:1]
        if marker == "+":
            entries.append((None, new_line, line))
            new_line += 1
        elif marker == "-":
            entries.append((old_line, None, line))
            old_line += 1
        else:
            entries.append((old_line, new_line, line))
            old_line += 1
            new_line += 1
    # 变更行恰缺一侧行号；上下文行两侧都有
    keep = {index for index, (old, new, _) in enumerate(entries) if old is None or new is None}
    if not keep:
        return None
    for index in sorted(keep):
        for neighbor in range(index - context_lines, index + context_lines + 1):
            if 0 <= neighbor < len(entries):
                old, new, _ = entries[neighbor]
                if old is not None and new is not None:
                    keep.add(neighbor)
    kept = sorted(keep)
    # \ No newline 标记跟随其前一行保留
    for index in list(kept):
        nxt = index + 1
        if nxt < len(entries) and entries[nxt][2].startswith("\\"):
            keep.add(nxt)
    kept = sorted(keep)
    kept_entries = [entries[index] for index in kept]
    old_start = next((old for old, _, _ in kept_entries if old is not None), int(header.group(1)))
    new_start = next((new for _, new, _ in kept_entries if new is not None), int(header.group(3)))
    old_len = sum(1 for old, _, _ in kept_entries if old is not None)
    new_len = sum(1 for _, new, _ in kept_entries if new is not None)
    out = [f"@@ -{old_start},{old_len} +{new_start},{new_len} @@"]
    out.extend(text for _, _, text in kept_entries)
    return out


def truncate_diff(diff: str, *, max_bytes: int, context_lines: int = 3) -> tuple[str, bool]:
    """超预算时按 hunk 粒度取舍：丢弃纯上下文行、保留变更行与 ±N 行邻域，预算耗尽后整段丢弃。

    非 diff 文本（无 diff --git 块）退化为尾部字节截断。返回（文本, 是否截断）。
    """
    if len(diff.encode()) <= max_bytes:
        return diff, False
    blocks = _split_blocks(diff)
    if not blocks:
        return diff.encode()[:max_bytes].decode(errors="ignore"), True
    out: list[str] = []
    used = 0
    truncated = False
    for block in blocks:
        header, hunks = _block_header_and_hunks(block)
        header_bytes = sum(len((line + "\n").encode()) for line in header)
        if used + header_bytes > max_bytes:
            truncated = True
            break
        out.extend(header)
        used += header_bytes
        for hunk in hunks:
            compressed = _compress_hunk(hunk, context_lines)
            if compressed is None:
                continue
            size = sum(len((line + "\n").encode()) for line in compressed)
            if used + size > max_bytes:
                truncated = True
                break
            out.extend(compressed)
            used += size
    text = "\n".join(out)
    if out and not text.endswith("\n"):
        text += "\n"
    return text, truncated
