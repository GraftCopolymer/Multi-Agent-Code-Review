"""仓库引用、访问凭证与 Fernet 加密：凭证只在保存时加密、验证时解密使用。"""

from typing import Protocol

from cryptography.fernet import Fernet
from pydantic import BaseModel, ConfigDict


class RepositoryRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    owner: str
    repo: str


class RepoCredential(BaseModel):
    model_config = ConfigDict(frozen=True)

    token: str = ""


class RepositoryLink(BaseModel):
    model_config = ConfigDict(frozen=True)

    owner: str
    repo: str
    default_branch: str


class RepositoryVerifier(Protocol):
    async def verify(
        self, ref: RepositoryRef, credentials: RepoCredential
    ) -> RepositoryLink: ...


class RepositoryAccessError(Exception):
    pass


class RepositoryNotFoundError(RepositoryAccessError):
    def __init__(self) -> None:
        super().__init__("仓库不存在或不可访问")


class RepositoryCredentialError(RepositoryAccessError):
    def __init__(self) -> None:
        super().__init__("仓库凭证无效")


class RepositoryConfigError(RepositoryAccessError):
    def __init__(self) -> None:
        super().__init__("未配置仓库凭证加密密钥（REPO_CREDENTIAL_KEY）")


def encrypt_credential(credential: RepoCredential, key: str) -> str:
    if not key:
        raise RepositoryConfigError()
    fernet = Fernet(key.encode())
    return fernet.encrypt(credential.model_dump_json().encode()).decode()


def decrypt_credential(encrypted: str, key: str) -> RepoCredential:
    if not key:
        raise RepositoryConfigError()
    fernet = Fernet(key.encode())
    payload = fernet.decrypt(encrypted.encode())
    return RepoCredential.model_validate_json(payload)
