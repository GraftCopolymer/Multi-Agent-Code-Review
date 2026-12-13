import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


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
    is_binary: bool
    hunks: tuple[Hunk, ...]


def _strip_marker(path: str) -> str | None:
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        return path[2:]
    return path


def _binary_sides(line: str) -> tuple[str | None, str | None]:
    body = line.removeprefix("Binary files ").removesuffix(" differ")
    if " and " not in body:
        return None, None
    old, new = body.split(" and ", 1)
    return _strip_marker(old), _strip_marker(new)


def _parse_hunk(lines: list[str], start: int, header: re.Match[str]) -> tuple[Hunk, int]:
    old_line = int(header.group(1))
    new_line = int(header.group(3))
    entries: list[DiffEntry] = []
    index = start + 1
    while index < len(lines):
        line = lines[index]
        if line.startswith("@@") or line.startswith("diff --git "):
            break
        if line.startswith("+"):
            entries.append(
                DiffEntry(kind="added", old_line=None, new_line=new_line, text=line[1:])
            )
            new_line += 1
        elif line.startswith("-"):
            entries.append(
                DiffEntry(kind="removed", old_line=old_line, new_line=None, text=line[1:])
            )
            old_line += 1
        elif line.startswith(" ") or line == "":
            entries.append(
                DiffEntry(kind="context", old_line=old_line, new_line=new_line, text=line[1:])
            )
            old_line += 1
            new_line += 1
        elif line.startswith("\\"):
            pass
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


def parse_diff(diff: str) -> list[ChangedFile]:
    files: list[ChangedFile] = []
    lines = diff.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.startswith("diff --git "):
            index += 1
            continue
        index += 1
        old_side: str | None = None
        new_side: str | None = None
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
                old_side = _strip_marker(line[4:].strip())
            elif line.startswith("+++ "):
                new_side = _strip_marker(line[4:].strip())
            elif line.startswith("rename from "):
                old_side = line[len("rename from ") :]
            elif line.startswith("rename to "):
                new_side = line[len("rename to ") :]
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
            ChangedFile(path=path, old_path=old_path, is_binary=is_binary, hunks=tuple(hunks))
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
