import os
import smtplib
import ssl
from email.message import EmailMessage


SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USERNAME or "noreply@atoms.local")
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "true").lower() == "true"


def smtp_is_configured() -> bool:
    return bool(SMTP_HOST and SMTP_FROM)


def send_verification_email(recipient: str, code: str) -> None:
    if not smtp_is_configured():
        return
    message = EmailMessage()
    message["Subject"] = f"{code} 是你的 Atoms 验证码"
    message["From"] = SMTP_FROM
    message["To"] = recipient
    message.set_content(
        f"你的 Atoms 登录验证码是：{code}\n\n验证码将在 10 分钟后失效，且只能使用一次。"
        "如果不是你本人操作，请忽略此邮件。"
    )
    context = ssl.create_default_context()
    if SMTP_USE_SSL:
        client_factory = lambda: smtplib.SMTP_SSL(
            SMTP_HOST, SMTP_PORT, timeout=15, context=context
        )
    else:
        def client_factory():
            client = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
            client.starttls(context=context)
            return client
    with client_factory() as client:
        if SMTP_USERNAME and SMTP_PASSWORD:
            client.login(SMTP_USERNAME, SMTP_PASSWORD)
        client.send_message(message)
