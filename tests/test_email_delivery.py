import shutil
import smtplib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import database as database_module
from backend.app import email_service
from backend.app.email_service import EmailRecipientRejected, EmailSubmission
from backend.app.email_validation import InvalidEmailAddress, normalize_email_address


class EmailDeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.test_directory = Path(__file__).parent / ".tmp-email-delivery"
        cls.test_directory.mkdir(exist_ok=True)
        cls.original_database_path = database_module.DATABASE_PATH
        database_module.DATABASE_PATH = cls.test_directory / "email.db"
        from backend.app import main as main_module

        cls.main = main_module
        database_module.initialize_database()
        cls.client = TestClient(main_module.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()
        shutil.rmtree(cls.test_directory, ignore_errors=True)
        database_module.DATABASE_PATH = cls.original_database_path

    def setUp(self) -> None:
        with database_module.database() as connection:
            connection.execute("DELETE FROM email_deliveries")
            connection.execute("DELETE FROM email_verification_codes")

    def test_email_syntax_is_normalized_without_inventing_mailbox_existence(self) -> None:
        self.assertEqual(normalize_email_address(" User.Name+tag@Example.COM "), "user.name+tag@example.com")
        for invalid in ("missing-at.example.com", ".user@example.com", "user..name@example.com", "user@-example.com"):
            with self.subTest(invalid=invalid), self.assertRaises(InvalidEmailAddress):
                normalize_email_address(invalid)

    def test_domain_without_mx_is_rejected_before_code_is_created(self) -> None:
        with (
            patch.object(self.main, "email_is_configured", return_value=True),
            patch.object(self.main, "EMAIL_VALIDATE_MX", True),
            patch.object(self.main, "validate_email_domain", return_value="undeliverable"),
            patch.object(self.main, "send_verification_email") as sender,
        ):
            response = self.client.post("/api/auth/email-code", json={"email": "user@missing.example"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("邮件服务器", response.json()["detail"])
        sender.assert_not_called()
        with database_module.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM email_verification_codes").fetchone()[0], 0)

    def test_production_never_exposes_development_code_when_provider_is_incomplete(self) -> None:
        with (
            patch.object(self.main, "APP_ENV", "production"),
            patch.object(self.main, "email_is_configured", return_value=False),
        ):
            response = self.client.post("/api/auth/email-code", json={"email": "user@example.com"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("dev_code", response.json())
        with database_module.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM email_verification_codes").fetchone()[0], 0)

    def test_synchronous_recipient_rejection_invalidates_code(self) -> None:
        refusal = smtplib.SMTPRecipientsRefused({"nobody@example.com": (550, b"mailbox unavailable")})
        with (
            patch.object(self.main, "email_is_configured", return_value=True),
            patch.object(self.main, "EMAIL_VALIDATE_MX", False),
            patch.object(self.main, "send_verification_email", side_effect=refusal),
        ):
            response = self.client.post("/api/auth/email-code", json={"email": "nobody@example.com"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("拒绝", response.json()["detail"])
        with database_module.database() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM email_verification_codes").fetchone()[0], 0)
            delivery = connection.execute("SELECT status, failure_code FROM email_deliveries").fetchone()
        self.assertEqual(delivery["status"], "rejected")
        self.assertEqual(delivery["failure_code"], "recipient_refused")

    def test_bounce_webhook_updates_status_and_invalidates_code(self) -> None:
        with (
            patch.object(self.main, "email_is_configured", return_value=True),
            patch.object(self.main, "EMAIL_VALIDATE_MX", False),
            patch.object(
                self.main,
                "send_verification_email",
                return_value=EmailSubmission(status="accepted", message_id="<delivery@example.com>"),
            ),
        ):
            requested = self.client.post("/api/auth/email-code", json={"email": "bounce@example.com"})
        self.assertEqual(requested.status_code, 200, requested.text)
        payload = requested.json()
        self.assertEqual(payload["delivery_status"], "accepted")
        self.assertIn("提交发送", payload["message"])

        with patch.object(self.main, "EMAIL_WEBHOOK_SECRET", "test-secret"):
            bounced = self.client.post(
                "/api/internal/email-events",
                headers={"X-Atoms-Email-Webhook-Secret": "test-secret"},
                json={
                    "delivery_id": payload["delivery_id"],
                    "status": "bounced",
                    "code": "5.1.1",
                    "reason": "邮箱不存在或无法接收邮件。",
                },
            )
        self.assertEqual(bounced.status_code, 200, bounced.text)
        status = self.client.get(f"/api/auth/email-code/status/{payload['delivery_id']}")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["status"], "bounced")
        self.assertIn("邮箱不存在", status.json()["message"])
        with database_module.database() as connection:
            code = connection.execute("SELECT used_at FROM email_verification_codes").fetchone()
        self.assertIsNotNone(code["used_at"])

    def test_tencent_ses_hard_bounce_maps_by_custom_delivery_id(self) -> None:
        with (
            patch.object(self.main, "email_is_configured", return_value=True),
            patch.object(self.main, "EMAIL_VALIDATE_MX", False),
            patch.object(
                self.main,
                "send_verification_email",
                return_value=EmailSubmission(status="accepted", message_id="<tencent-event@example.com>"),
            ),
        ):
            requested = self.client.post("/api/auth/email-code", json={"email": "missing@example.com"})
        self.assertEqual(requested.status_code, 200, requested.text)
        delivery_id = requested.json()["delivery_id"]

        with patch.object(self.main, "EMAIL_WEBHOOK_SECRET", "tencent-callback-token"):
            callback = self.client.post(
                "/api/internal/email-events/tencent-ses?token=tencent-callback-token",
                json={
                    "event": "bounce",
                    "email": "missing@example.com",
                    "messageId": "tencent-event@example.com",
                    "reason": "551 5.1.1 recipient is not exist",
                    "bounceType": "hard_bounce",
                    "X-Tencentcloudses-Cb-DeliveryId": delivery_id,
                },
            )
        self.assertEqual(callback.status_code, 200, callback.text)
        self.assertEqual(callback.json()["status"], "bounced")
        status = self.client.get(f"/api/auth/email-code/status/{delivery_id}").json()
        self.assertEqual(status["status"], "bounced")
        self.assertIn("recipient is not exist", status["message"])

    def test_tencent_ses_callback_rejects_wrong_token_and_recipient(self) -> None:
        with (
            patch.object(self.main, "email_is_configured", return_value=True),
            patch.object(self.main, "EMAIL_VALIDATE_MX", False),
            patch.object(
                self.main,
                "send_verification_email",
                return_value=EmailSubmission(status="accepted", message_id="<secure@example.com>"),
            ),
        ):
            requested = self.client.post("/api/auth/email-code", json={"email": "right@example.com"})
        delivery_id = requested.json()["delivery_id"]
        event = {
            "event": "delivered",
            "email": "wrong@example.com",
            "X-Tencentcloudses-Cb-DeliveryId": delivery_id,
        }
        with patch.object(self.main, "EMAIL_WEBHOOK_SECRET", "right-token"):
            denied = self.client.post("/api/internal/email-events/tencent-ses?token=wrong-token", json=event)
            mismatch = self.client.post("/api/internal/email-events/tencent-ses?token=right-token", json=event)
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(mismatch.status_code, 409)

    def test_tencent_ses_sender_uses_template_message_id_and_callback_field(self) -> None:
        with (
            patch.object(email_service, "EMAIL_PROVIDER", "tencent_ses"),
            patch.object(email_service, "TENCENTCLOUD_SECRET_ID", "secret-id"),
            patch.object(email_service, "TENCENTCLOUD_SECRET_KEY", "secret-key"),
            patch.object(email_service, "TENCENT_SES_REGION", "ap-guangzhou"),
            patch.object(email_service, "TENCENT_SES_FROM", "Atoms <noreply@mail.example.com>"),
            patch.object(email_service, "TENCENT_SES_TEMPLATE_ID", "123456"),
            patch("tencentcloud.ses.v20201002.ses_client.SesClient") as client_class,
        ):
            submission = email_service.send_verification_email(
                "user@example.com", "123456", "delivery-token"
            )
        request = client_class.return_value.SendEmail.call_args.args[0]
        payload = json.loads(request.to_json_string())
        self.assertEqual(payload["Destination"], ["user@example.com"])
        self.assertEqual(payload["Template"]["TemplateID"], 123456)
        self.assertEqual(json.loads(payload["Template"]["TemplateData"])["code"], "123456")
        self.assertEqual(payload["TriggerType"], 1)
        self.assertEqual(
            json.loads(payload["SmtpHeaders"])["X-Tencentcloudses-Cb-DeliveryId"],
            "delivery-token",
        )
        self.assertEqual(submission.status, "accepted")
        self.assertEqual(submission.message_id, payload["SmtpMessageId"])

    def test_tencent_ses_recipient_error_becomes_user_visible_rejection(self) -> None:
        from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

        with (
            patch.object(email_service, "EMAIL_PROVIDER", "tencent_ses"),
            patch.object(email_service, "TENCENTCLOUD_SECRET_ID", "secret-id"),
            patch.object(email_service, "TENCENTCLOUD_SECRET_KEY", "secret-key"),
            patch.object(email_service, "TENCENT_SES_FROM", "Atoms <noreply@mail.example.com>"),
            patch.object(email_service, "TENCENT_SES_TEMPLATE_ID", "123456"),
            patch("tencentcloud.ses.v20201002.ses_client.SesClient") as client_class,
        ):
            client_class.return_value.SendEmail.side_effect = TencentCloudSDKException(
                "FailedOperation.RejectedByRecipients", "recipient rejected"
            )
            with self.assertRaises(EmailRecipientRejected):
                email_service.send_verification_email(
                    "missing@example.com", "123456", "delivery-token"
                )


if __name__ == "__main__":
    unittest.main()
