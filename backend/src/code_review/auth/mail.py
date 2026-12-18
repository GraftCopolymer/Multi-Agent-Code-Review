"""验证码邮件发送：测试注入 fake 实现，部署用 aiosmtplib 连接配置的 SMTP。"""

from email.message import EmailMessage
from typing import Protocol

import aiosmtplib
import structlog

logger = structlog.get_logger()

_PURPOSE_LABELS = {"register": "注册", "reset": "重置密码"}


class MailSender(Protocol):
    async def send_code(self, email: str, code: str, purpose: str) -> None: ...


class SmtpMailSender:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        sender: str,
        use_tls: bool = True,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._sender = sender
        self._use_tls = use_tls

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        label = _PURPOSE_LABELS.get(purpose, purpose)
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = email
        message["Subject"] = f"代码评审系统验证码（{label}）"
        message.set_content(f"你的{label}验证码是 {code}，10 分钟内有效，请勿泄露。")
        await aiosmtplib.send(
            message,
            hostname=self._host,
            port=self._port,
            username=self._username or None,
            password=self._password or None,
            start_tls=self._use_tls,
        )


class LoggingMailSender:
    """SMTP 未配置时的开发替身：验证码只写入日志，不外发。"""

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        logger.warning(
            "mail_code_not_sent_smtp_unconfigured", email=email, purpose=purpose, code=code
        )


def build_mail_sender(
    *, host: str, port: int, username: str, password: str, sender: str
) -> MailSender:
    if not host:
        return LoggingMailSender()
    return SmtpMailSender(
        host=host, port=port, username=username, password=password, sender=sender
    )
