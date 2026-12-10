from datetime import date, datetime, timezone
from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from app.routes import system_daily_check_routes as routes


class SystemDailyCheckRoutesTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            TESTING=True,
            JWT_SECRET_KEY="system-daily-check-routes-test",
        )
        JWTManager(self.app)
        self.app.register_blueprint(
            routes.system_daily_check_bp,
            url_prefix="/api/system-daily-checks",
        )

        self.actor = SimpleNamespace(
            id=20,
            username="SISTEMAS",
            rol="SISTEMAS",
            sucursal_id=10,
        )
        self.session = MagicMock()
        self.db_patch = patch.object(
            routes,
            "db",
            SimpleNamespace(session=self.session),
        )
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)

    def _headers(self):
        with self.app.app_context():
            token = create_access_token(identity=str(self.actor.id))
        return {"Authorization": f"Bearer {token}"}

    def _request(
        self,
        path,
        *,
        method="GET",
        json=None,
        data=None,
        content_type=None,
    ):
        with self.app.test_request_context(
            path,
            method=method,
            headers=self._headers(),
            json=json,
            data=data,
            content_type=content_type,
        ):
            return self.app.full_dispatch_request()

    def test_status_uses_jwt_actor_and_query_branch_context(self):
        expected = {
            "eligible": True,
            "sucursal_id": 11,
            "business_date": "2026-10-09",
            "completed": False,
            "postpone_count": 0,
            "can_postpone": True,
            "should_prompt": True,
            "mandatory": False,
            "next_prompt_at": None,
            "mandatory_from_at": None,
            "completed_at": None,
            "check_id": None,
        }
        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "get_today_status",
                return_value=expected,
            ) as service,
        ):
            response = self._request(
                "/api/system-daily-checks/today/status?sucursal_id=11"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        service.assert_called_once_with(
            self.actor,
            requested_branch_id="11",
        )

    def test_branches_uses_checklist_catalog(self):
        expected = {
            "branches": [
                {
                    "sucursal_id": 100,
                    "sucursal": "CORPORATIVO",
                    "serie": "CORP",
                    "operational_status": "ACTIVA",
                    "is_demo": False,
                }
            ],
            "preferred_branch_id": 100,
        }
        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "list_system_daily_check_branches",
                return_value=expected,
            ) as service,
        ):
            response = self._request(
                "/api/system-daily-checks/branches"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        service.assert_called_once_with(self.actor)

    def test_questions_allow_manager_and_reject_sistemas(self):
        self.actor.rol = "GERENTE"
        self.actor.username = "manager"
        with patch.object(routes.UserORM, "get_by_id", return_value=self.actor):
            response = self._request("/api/system-daily-checks/questions")
        self.assertEqual(response.status_code, 200)
        self.actor.rol = "SISTEMAS"
        with patch.object(routes.UserORM, "get_by_id", return_value=self.actor):
            response = self._request("/api/system-daily-checks/questions")
        self.assertEqual(response.status_code, 403)

    def test_stock_preview_is_read_only_and_restricted(self):
        for role, username, allowed in (
            ("SISTEMAS", "user.systems", True),
            ("ADMINISTRADOR", "ADMICORP", True),
            ("ADMINISTRADOR", "SOPORTE", False),
            ("GERENTE", "manager", False),
            ("ADMINISTRADOR", "other", False),
        ):
            self.actor.rol, self.actor.username = role, username
            with (
                patch.dict("os.environ", {"SYSTEM_DAILY_CHECK_STOCK_PREVIEW_ENABLED": "true"}),
                patch.object(routes.UserORM, "get_by_id", return_value=self.actor),
                patch.object(routes, "submit_today") as submit,
                patch.object(routes, "deliver_stock_alert") as deliver,
            ):
                response = self._request("/api/system-daily-checks/stock-preview")
            self.assertEqual(response.status_code, 200 if allowed else 403)
            if allowed:
                self.assertEqual(len(response.get_json()["questions"]), 14)
            submit.assert_not_called()
            deliver.assert_not_called()
        self.session.commit.assert_not_called()

    def test_stock_preview_disabled_by_default(self):
        self.actor.rol = "SISTEMAS"
        with (
            patch.dict("os.environ", {"SYSTEM_DAILY_CHECK_STOCK_PREVIEW_ENABLED": "false"}),
            patch.object(routes.UserORM, "get_by_id", return_value=self.actor),
        ):
            response = self._request("/api/system-daily-checks/stock-preview")
        self.assertEqual(response.status_code, 403)

    def test_postpone_commits_and_returns_service_status(self):
        expected = {
            "eligible": True,
            "sucursal_id": 10,
            "business_date": "2026-10-09",
            "completed": False,
            "postpone_count": 1,
            "can_postpone": False,
            "should_prompt": False,
            "mandatory": False,
            "next_prompt_at": "2026-10-09T16:05:00+00:00",
            "mandatory_from_at": None,
            "completed_at": None,
            "check_id": None,
        }
        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "postpone_today",
                return_value=expected,
            ) as service,
        ):
            response = self._request(
                "/api/system-daily-checks/today/postpone?sucursal_id=10",
                method="POST",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), expected)
        service.assert_called_once_with(
            self.actor,
            requested_branch_id="10",
        )
        self.session.commit.assert_called_once_with()
        self.session.rollback.assert_not_called()

    def test_postpone_conflict_rolls_back_and_returns_409(self):
        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "postpone_today",
                side_effect=routes.SystemDailyCheckConflictError(
                    "Ya se utilizaron los dos aplazamientos permitidos."
                ),
            ),
        ):
            response = self._request(
                "/api/system-daily-checks/today/postpone",
                method="POST",
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.get_json()["code"],
            "SYSTEM_DAILY_CHECK_CONFLICT",
        )
        self.session.commit.assert_not_called()
        self.session.rollback.assert_called_once_with()

    def test_submit_rejects_server_controlled_fields_before_service(self):
        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(routes, "submit_today") as service,
        ):
            response = self._request(
                "/api/system-daily-checks/today/submit",
                method="POST",
                json={
                    "sucursal_id": 999,
                    "performed_by_user_id": 999,
                    "business_date": "2099-01-01",
                    "answers": [],
                    "general_status": "NORMAL",
                },
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["code"],
            "SYSTEM_DAILY_CHECK_VALIDATION_ERROR",
        )
        self.assertIn(
            "controlados por el servidor",
            response.get_json()["detail"],
        )
        service.assert_not_called()
        self.session.rollback.assert_called_once_with()

    def test_submit_uses_query_branch_context_and_commits(self):
        check = SimpleNamespace(
            id=44,
            stock_alert_status=None,
            sucursal_id=11,
            business_date=date(2026, 10, 9),
            performed_by_user_id=self.actor.id,
            general_status="MINOR_FAILURE",
            submitted_at=datetime(
                2026,
                10,
                9,
                16,
                0,
                tzinfo=timezone.utc,
            ),
        )
        body = {
            "answers": [
                {
                    "question_key": "GASCA_WORKING",
                    "answer": "NO",
                    "issue": {
                        "reported_to_support": True,
                        "description": "Gasca no abre.",
                    },
                }
            ],
            "general_status": "MINOR_FAILURE",
        }

        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "submit_today",
                return_value=check,
            ) as service,
        ):
            response = self._request(
                "/api/system-daily-checks/today/submit?sucursal_id=11",
                method="POST",
                json=body,
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.get_json(),
            {
                "id": 44,
                "sucursal_id": 11,
                "business_date": "2026-10-09",
                "performed_by_user_id": self.actor.id,
                "general_status": "MINOR_FAILURE",
                "submitted_at": "2026-10-09T16:00:00+00:00",
            },
        )
        service.assert_called_once_with(
            self.actor,
            body,
            requested_branch_id="11",
        )
        self.session.commit.assert_called_once_with()
        self.session.rollback.assert_not_called()

    def test_stock_notification_runs_after_commit_and_failure_keeps_submission(self):
        check = SimpleNamespace(
            id=44, stock_alert_status="PENDING", sucursal_id=11,
            business_date=date(2026, 12, 14),
            performed_by_user_id=self.actor.id, general_status="NORMAL",
            submitted_at=datetime(2026, 12, 14, 16, tzinfo=timezone.utc),
        )
        body = {"answers": [], "general_status": "NORMAL",
                "fingerprint_reader_stock": 0, "keyboard_rubber_stock": 1}

        def fail_delivery(saved_check):
            self.assertIs(saved_check, check)
            self.session.commit.assert_called_once_with()
            raise RuntimeError("SMTP test")

        with (
            patch.object(routes.UserORM, "get_by_id", return_value=self.actor),
            patch.object(routes, "submit_today", return_value=check),
            patch.object(routes, "deliver_stock_alert", side_effect=fail_delivery) as deliver,
            patch.object(routes, "cleanup_system_daily_check_attachments") as cleanup,
        ):
            response = self._request(
                "/api/system-daily-checks/today/submit?sucursal_id=11",
                method="POST", json=body,
            )
        self.assertEqual(response.status_code, 201)
        deliver.assert_called_once_with(check)
        cleanup.assert_not_called()
        self.session.rollback.assert_called_once_with()

    def test_submit_multipart_attaches_evidence_to_matching_no(self):
        issue = SimpleNamespace(id=77, attachments=[])
        answer = SimpleNamespace(
            question_key="GASCA_WORKING",
            issue=issue,
        )
        check = SimpleNamespace(
            id=44,
            stock_alert_status=None,
            sucursal_id=11,
            business_date=date(2026, 10, 9),
            performed_by_user_id=self.actor.id,
            general_status="MINOR_FAILURE",
            submitted_at=datetime(
                2026,
                10,
                9,
                16,
                0,
                tzinfo=timezone.utc,
            ),
            answers=[answer],
        )
        body = {
            "answers": [
                {
                    "question_key": "GASCA_WORKING",
                    "answer": "NO",
                    "issue": {
                        "reported_to_support": True,
                        "description": "Gasca no abre.",
                    },
                }
            ],
            "general_status": "MINOR_FAILURE",
        }
        attachment = SimpleNamespace(id=501)

        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "submit_today",
                return_value=check,
            ),
            patch.object(
                routes,
                "create_system_daily_check_issue_attachment",
                return_value=(attachment, "system-daily-checks/issues/77/a.png"),
            ) as create_attachment,
            patch.object(
                routes,
                "cleanup_system_daily_check_attachments",
            ) as cleanup,
        ):
            response = self._request(
                "/api/system-daily-checks/today/submit?sucursal_id=11",
                method="POST",
                data={
                    "payload": json.dumps(body),
                    "evidence__GASCA_WORKING": (
                        BytesIO(b"png"),
                        "gasca.png",
                        "image/png",
                    ),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 201)
        create_attachment.assert_called_once()
        kwargs = create_attachment.call_args.kwargs
        self.assertEqual(kwargs["issue_id"], 77)
        self.assertEqual(kwargs["original_filename"], "gasca.png")
        self.assertEqual(kwargs["declared_mime_type"], "image/png")
        self.assertEqual(kwargs["actor"], self.actor)
        self.assertEqual(issue.attachments, [attachment])
        cleanup.assert_not_called()
        self.session.commit.assert_called_once_with()

    def test_submit_multipart_rejects_evidence_for_yes_and_rolls_back(self):
        answer = SimpleNamespace(
            question_key="GASCA_WORKING",
            issue=None,
        )
        check = SimpleNamespace(
            id=44,
            stock_alert_status=None,
            sucursal_id=11,
            business_date=date(2026, 10, 9),
            performed_by_user_id=self.actor.id,
            general_status="NORMAL",
            submitted_at=datetime(
                2026,
                10,
                9,
                16,
                0,
                tzinfo=timezone.utc,
            ),
            answers=[answer],
        )
        body = {
            "answers": [
                {
                    "question_key": "GASCA_WORKING",
                    "answer": "YES",
                }
            ],
            "general_status": "NORMAL",
        }

        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "submit_today",
                return_value=check,
            ),
            patch.object(
                routes,
                "create_system_daily_check_issue_attachment",
            ) as create_attachment,
            patch.object(
                routes,
                "cleanup_system_daily_check_attachments",
            ) as cleanup,
        ):
            response = self._request(
                "/api/system-daily-checks/today/submit",
                method="POST",
                data={
                    "payload": json.dumps(body),
                    "evidence__GASCA_WORKING": (
                        BytesIO(b"png"),
                        "gasca.png",
                        "image/png",
                    ),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "solo puede adjuntarse a una respuesta NO",
            response.get_json()["detail"],
        )
        create_attachment.assert_not_called()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_called_once_with()
        cleanup.assert_called_once_with([])

    def test_submit_multipart_cleans_written_file_if_next_evidence_fails(self):
        issue = SimpleNamespace(id=77, attachments=[])
        answer = SimpleNamespace(
            question_key="GASCA_WORKING",
            issue=issue,
        )
        check = SimpleNamespace(
            id=44,
            stock_alert_status=None,
            sucursal_id=11,
            business_date=date(2026, 10, 9),
            performed_by_user_id=self.actor.id,
            general_status="MINOR_FAILURE",
            submitted_at=datetime(
                2026,
                10,
                9,
                16,
                0,
                tzinfo=timezone.utc,
            ),
            answers=[answer],
        )
        body = {
            "answers": [
                {
                    "question_key": "GASCA_WORKING",
                    "answer": "NO",
                    "issue": {
                        "reported_to_support": True,
                        "description": "Gasca no abre.",
                    },
                }
            ],
            "general_status": "MINOR_FAILURE",
        }
        first_attachment = SimpleNamespace(id=501)
        failure = routes.SystemDailyCheckValidationError(
            "El segundo archivo es inválido."
        )

        with (
            patch.object(
                routes.UserORM,
                "get_by_id",
                return_value=self.actor,
            ),
            patch.object(
                routes,
                "submit_today",
                return_value=check,
            ),
            patch.object(
                routes,
                "create_system_daily_check_issue_attachment",
                side_effect=[
                    (
                        first_attachment,
                        "system-daily-checks/issues/77/a.png",
                    ),
                    failure,
                ],
            ),
            patch.object(
                routes,
                "cleanup_system_daily_check_attachments",
            ) as cleanup,
        ):
            response = self._request(
                "/api/system-daily-checks/today/submit",
                method="POST",
                data={
                    "payload": json.dumps(body),
                    "evidence__GASCA_WORKING": [
                        (
                            BytesIO(b"one"),
                            "one.png",
                            "image/png",
                        ),
                        (
                            BytesIO(b"two"),
                            "two.png",
                            "image/png",
                        ),
                    ],
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 400)
        self.session.commit.assert_not_called()
        self.session.rollback.assert_called_once_with()
        cleanup.assert_called_once_with(
            ["system-daily-checks/issues/77/a.png"]
        )

    def test_missing_user_is_not_eligible(self):
        with patch.object(
            routes.UserORM,
            "get_by_id",
            return_value=None,
        ):
            response = self._request(
                "/api/system-daily-checks/today/status"
            )

        self.assertEqual(response.status_code, 403)
        self.assertIs(response.get_json()["eligible"], False)


if __name__ == "__main__":
    unittest.main()
