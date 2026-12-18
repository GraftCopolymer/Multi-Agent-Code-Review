"""上传文件存储：按项目或个人隔离的运行目录，大小受配置限制。"""

import re
import uuid
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict

_UNSAFE_CHARS = re.compile(r"[^.\w-]+")


class UploadTooLargeError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"上传文件超过大小限制（{limit} 字节）")


class UploadNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("上传文件不存在")


class UploadRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    upload_id: str
    filename: str
    size: int


class UploadStore:
    def __init__(self, root: Path, *, max_bytes: int = 512_000) -> None:
        self._root = root
        self._max_bytes = max_bytes

    def _scope(self, owner_id: UUID, project_id: UUID | None) -> str:
        return f"project-{project_id}" if project_id is not None else f"user-{owner_id}"

    def save(
        self, owner_id: UUID, project_id: UUID | None, filename: str, content: bytes
    ) -> UploadRef:
        if len(content) > self._max_bytes:
            raise UploadTooLargeError(self._max_bytes)
        safe_name = _UNSAFE_CHARS.sub("_", Path(filename).name)[:120] or "upload.txt"
        upload_id = uuid.uuid4().hex
        directory = self._root / self._scope(owner_id, project_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{upload_id}__{safe_name}"
        path.write_bytes(content)
        return UploadRef(upload_id=upload_id, filename=safe_name, size=len(content))

    def read(
        self, owner_id: UUID, project_id: UUID | None, upload_id: str
    ) -> tuple[str, str]:
        """返回（文件名, 文本内容）；仅允许读取本人或本项目作用域内的上传。"""
        directory = self._root / self._scope(owner_id, project_id)
        for path in directory.glob(f"{upload_id}__*") if directory.exists() else []:
            if not path.is_file():
                continue
            filename = path.name.split("__", 1)[1]
            return filename, path.read_text(encoding="utf-8", errors="replace")
        raise UploadNotFoundError()
