import os
import json
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr


SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USERNAME or "noreply@atoms.local")
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "true").lower() == "true"
EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "smtp").strip().lower()
TENCENTCLOUD_SECRET_ID = os.getenv("TENCENTCLOUD_SECRET_ID", "").strip()
TENCENTCLOUD_SECRET_KEY = os.getenv("TENCENTCLOUD_SECRET_KEY", "").strip()
TENCENT_SES_REGION = os.getenv("TENCENT_SES_REGION", "ap-guangzhou").strip()
TENCENT_SES_FROM = os.getenv("TENCENT_SES_FROM", "").strip()
TENCENT_SES_TEMPLATE_ID = os.getenv("TENCENT_SES_TEMPLATE_ID", "").strip()
TENCENT_SES_REPLY_TO = os.getenv("TENCENT_SES_REPLY_TO", "").strip()


@dataclass(frozen=True)
class EmailSubmission:
    status: str
    message_id: str


class EmailRecipientRejected(Exception):
    def __init__(self, reason: str, code: str = "recipient_rejected") -> None:
        super().__init__(reason)
        self.code = code


class EmailTransportError(Exception):
    def __init__(self, reason: str, code: str = "email_transport_error") -> None:
        super().__init__(reason)
        self.code = code


def email_is_configured() -> bool:
    if EMAIL_PROVIDER == "tencent_ses":
        return bool(
            TENCENTCLOUD_SECRET_ID
            and TENCENTCLOUD_SECRET_KEY
            and TENCENT_SES_FROM
            and TENCENT_SES_TEMPLATE_ID
        )
    if EMAIL_PROVIDER == "smtp":
        return bool(SMTP_HOST and SMTP_FROM)
    return False


def smtp_is_configured() -> bool:
    """Backward-compatible alias used by older tests and deployments."""

    return email_is_configured()


def _message_id(sender: str) -> str:
    return make_msgid(domain=parseaddr(sender)[1].partition("@")[2] or None)


def _send_with_tencent_ses(
    recipient: str,
    code: str,
    delivery_id: str,
) -> EmailSubmission:
    from tencentcloud.common import credential
    from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
    from tencentcloud.ses.v20201002 import models, ses_client

    message_id = _message_id(TENCENT_SES_FROM)
    callback_headers = {"X-Tencentcloudses-Cb-DeliveryId": delivery_id}
    params = {
        "FromEmailAddress": TENCENT_SES_FROM,
        "Destination": [recipient],
        "Subject": f"{code} 是你的 Atoms 验证码",
        "Template": {
            "TemplateID": int(TENCENT_SES_TEMPLATE_ID),
            "TemplateData": json.dumps(
                {"code": code, "expires_minutes": 10},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
        "TriggerType": 1,
        "SmtpMessageId": message_id,
        "SmtpHeaders": json.dumps(callback_headers, separators=(",", ":")),
    }
    if TENCENT_SES_REPLY_TO:
        params["ReplyToAddresses"] = TENCENT_SES_REPLY_TO
    try:
        client = ses_client.SesClient(
            credential.Credential(TENCENTCLOUD_SECRET_ID, TENCENTCLOUD_SECRET_KEY),
            TENCENT_SES_REGION,
        )
        request = models.SendEmailRequest()
        request.from_json_string(json.dumps(params, ensure_ascii=False))
        client.SendEmail(request)
    except TencentCloudSDKException as exc:
        error_code = exc.get_code() or "TencentCloudSES.Error"
        recipient_errors = {
            "FailedOperation.EmailAddrInBlacklist",
            "FailedOperation.IncorrectEmail",
            "FailedOperation.ReceiverHasUnsubscribed",
            "FailedOperation.RejectedByRecipients",
            "InvalidParameterValue.ReceiverEmailInvalid",
        }
        if error_code in recipient_errors:
            raise EmailRecipientRejected("腾讯云 SES 拒绝了该收件地址。", error_code) from exc
        raise EmailTransportError("腾讯云 SES 暂时无法提交邮件。", error_code) from exc
    except (TypeError, ValueError) as exc:
        raise EmailTransportError("腾讯云 SES 配置无效。", "tencent_ses_invalid_config") from exc
    return EmailSubmission(status="accepted", message_id=message_id)


def _send_with_smtp(recipient: str, code: str) -> EmailSubmission:
    message = EmailMessage()
    message["Subject"] = f"{code} 是你的 Atoms 验证码"
    message["From"] = SMTP_FROM
    message["To"] = recipient
    message["Message-ID"] = _message_id(SMTP_FROM)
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
        refused = client.send_message(
            message,
            from_addr=parseaddr(SMTP_FROM)[1] or SMTP_USERNAME,
            to_addrs=[recipient],
        )
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)
    return EmailSubmission(status="accepted", message_id=str(message["Message-ID"]))


def send_verification_email(recipient: str, code: str, delivery_id: str = "") -> EmailSubmission:
    if not email_is_configured():
        return EmailSubmission(status="development", message_id="")
    if EMAIL_PROVIDER == "tencent_ses":
        return _send_with_tencent_ses(recipient, code, delivery_id)
    return _send_with_smtp(recipient, code)
