"""项目角色与权限规则：Owner 全权，Admin 限配置与移除 Member，Member 只读与发起评审。"""

from enum import StrEnum


class ProjectRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class ProjectAccessError(Exception):
    def __init__(self, message: str = "无权执行该操作") -> None:
        super().__init__(message)


def can_read(role: ProjectRole | None) -> bool:
    return role is not None


def can_write_config(role: ProjectRole | None) -> bool:
    return role in (ProjectRole.OWNER, ProjectRole.ADMIN)


def can_invite(role: ProjectRole | None) -> bool:
    return role is ProjectRole.OWNER


def can_delete_project(role: ProjectRole | None) -> bool:
    return role is ProjectRole.OWNER


def can_manage_members(actor: ProjectRole | None, target: ProjectRole) -> bool:
    if actor is ProjectRole.OWNER:
        return target is not ProjectRole.OWNER
    if actor is ProjectRole.ADMIN:
        return target is ProjectRole.MEMBER
    return False
