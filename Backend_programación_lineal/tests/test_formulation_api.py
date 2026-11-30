import unittest
from unittest.mock import patch

import httpx

from app.main import app
from app.schemas.formulation import FormulationResponse
from app.services.formulation_rate_limiter import FormulationRateLimitExceeded
from app.services.formulation_rate_limiter import FormulationRateLimiter
from app.services.formulation_service import (
    FormulationAuthenticationError,
    FormulationConfigurationError,
    FormulationConnectionError,
    FormulationProviderError,
    FormulationProviderRequestError,
    FormulationRateLimitError,
    FormulationResponseError,
    FormulationTimeoutError,
    FormulationTransportError,
)


def success_payload():
    return {
        "status": "success",
        "variables": ["mochilas", "carteras"],
        "direction": "max",
        "objective": ["45/2", "30"],
        "constraints": [
            {"coefficients": ["2", "1/3"], "sense": "<=", "rhs": "80"},
            {"coefficients": ["1", "2"], "sense": "<=", "rhs": "70"},
        ],
        "warnings": [],
        "message": None,
    }


class FormulationApiTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, method, path, **kwargs):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.request(method, path, **kwargs)

    def setUp(self):
        self.limiter = patch("app.api.routes.formulation_rate_limiter")
        self.limiter_mock = self.limiter.start()
        self.limiter_mock.reserve.reset_mock()
        self.addCleanup(self.limiter.stop)

    async def test_four_states_return_200_without_solving(self):
        states = ("success", "incomplete", "ambiguous", "unsupported")
        for state in states:
            payload = success_payload() if state == "success" else {
                "status": state, "variables": [], "direction": None,
                "objective": [], "constraints": [], "warnings": [],
                "message": "Se requiere información adicional.",
            }
            expected = FormulationResponse.model_validate(payload)
            events = []
            with self.subTest(state=state), patch(
                "app.api.routes.formulate_problem",
                side_effect=lambda request: (events.append("service"), expected)[1],
            ) as service, patch("app.api.routes.solve_problem") as solve_problem, patch(
                "app.api.routes.compare_methods"
            ) as compare_methods:
                self.limiter_mock.reserve.side_effect = lambda: events.append("reserve")
                response = await self.request("POST", "/api/formulate", json={"text": "Formular este problema."})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected.model_dump(mode="json"))
            self.assertEqual(events, ["reserve", "service"])
            service.assert_called_once()
            solve_problem.assert_not_called()
            compare_methods.assert_not_called()

    async def test_openapi_documents_formulation_errors_and_retry_header(self):
        response = await self.request("GET", "/openapi.json")
        self.assertEqual(response.status_code, 200)
        operation = response.json()["paths"]["/api/formulate"]["post"]
        responses = operation["responses"]
        expected_descriptions = {
            "422": "Solicitud de formulacion invalida.",
            "429": "Limite local o cuota del proveedor alcanzada.",
            "500": "Error interno de formulacion.",
            "502": "Respuesta invalida del proveedor.",
            "503": "Proveedor de formulacion no disponible.",
            "504": "Tiempo de espera agotado del proveedor.",
        }
        for code, description in expected_descriptions.items():
            with self.subTest(code=code):
                self.assertEqual(responses[code]["description"], description)
                detail_schema = responses[code]["content"]["application/json"]["schema"]
                self.assertEqual(detail_schema["properties"], {"detail": {"type": "string"}})
                self.assertEqual(detail_schema["required"], ["detail"])
        self.assertIn("Retry-After", responses["429"]["headers"])

    async def test_missing_and_malformed_bodies_do_not_consume_quota(self):
        with patch("app.api.routes.formulate_problem") as service:
            missing = await self.request("POST", "/api/formulate")
            malformed = await self.request(
                "POST", "/api/formulate", content='{"text":', headers={"content-type": "application/json"}
            )
        for response in (missing, malformed):
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json(), {"detail": "La solicitud de formulación no es válida."})
        service.assert_not_called()
        self.limiter_mock.reserve.assert_not_called()

    async def test_invalid_requests_do_not_consume_quota_or_call_service(self):
        invalid = ({}, {"text": ""}, {"text": " "}, {"text": "x" * 10001},
                   {"text": 10}, {"text": True}, {"text": None},
                   {"text": "válido", "extra": 1})
        with patch("app.api.routes.formulate_problem") as service:
            for body in invalid:
                with self.subTest(body=body):
                    response = await self.request("POST", "/api/formulate", json=body)
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn("x" * 100, response.text)
        service.assert_not_called()
        self.limiter_mock.reserve.assert_not_called()

    async def test_local_rate_limit_returns_retry_after(self):
        self.limiter_mock.reserve.side_effect = FormulationRateLimitExceeded(7)
        with patch("app.api.routes.formulate_problem") as service:
            response = await self.request("POST", "/api/formulate", json={"text": "válido"})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["retry-after"], "7")
        service.assert_not_called()

    async def test_service_exception_mapping(self):
        cases = (
            (FormulationConfigurationError, 503), (FormulationAuthenticationError, 503),
            (FormulationRateLimitError, 429), (FormulationTimeoutError, 504),
            (FormulationConnectionError, 503), (FormulationTransportError, 503),
            (FormulationProviderRequestError, 502), (FormulationProviderError, 503),
            (FormulationResponseError, 502), (RuntimeError, 500),
        )
        for error, status in cases:
            with self.subTest(error=error.__name__), patch(
                "app.api.routes.formulate_problem", side_effect=error("secret user text")
            ):
                response = await self.request("POST", "/api/formulate", json={"text": "válido"})
            self.assertEqual(response.status_code, status)
            self.assertNotIn("secret", response.text)

    async def test_health_remains_independent(self):
        response = await self.request("GET", "/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_real_limiter_blocks_only_formulation_and_422_is_free(self):
        real_limiter = FormulationRateLimiter(2, 100)
        expected = FormulationResponse.model_validate(success_payload())
        with patch("app.api.routes.formulation_rate_limiter", real_limiter), patch(
            "app.api.routes.formulate_problem", return_value=expected
        ) as service:
            first = await self.request("POST", "/api/formulate", json={"text": "uno"})
            invalid = await self.request("POST", "/api/formulate", json={"text": ""})
            second = await self.request("POST", "/api/formulate", json={"text": "dos"})
            blocked = await self.request("POST", "/api/formulate", json={"text": "tres"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(blocked.status_code, 429)
        self.assertGreaterEqual(int(blocked.headers["retry-after"]), 1)
        self.assertEqual(service.call_count, 2)

    async def test_other_endpoints_work_when_formulation_quota_is_exhausted(self):
        real_limiter = FormulationRateLimiter(1, 100)
        with patch("app.api.routes.formulation_rate_limiter", real_limiter), patch(
            "app.api.routes.formulate_problem", return_value=FormulationResponse.model_validate(success_payload())
        ):
            self.assertEqual((await self.request("POST", "/api/formulate", json={"text": "uno"})).status_code, 200)
            blocked_formulation = await self.request(
                "POST", "/api/formulate", json={"text": "dos"}
            )
            self.assertEqual(blocked_formulation.status_code, 429)
            self.assertGreaterEqual(int(blocked_formulation.headers["retry-after"]), 1)
            self.assertEqual((await self.request("GET", "/api/health")).status_code, 200)
            solve = await self.request("POST", "/api/solve", json={
                "objective": [3, 2], "constraints": [{"coefficients": [1, 1], "sense": "<=", "rhs": 4}], "direction": "max", "method": "big_m"
            })
            compare = await self.request("POST", "/api/compare", json={
                "objective": [3, 2], "constraints": [{"coefficients": [1, 1], "sense": "<=", "rhs": 4}], "direction": "max"
            })
            export = await self.request("POST", "/api/export/pdf", json={
                "objective": [3, 2], "constraints": [{"coefficients": [1, 1], "sense": "<=", "rhs": 4}], "direction": "max", "method": "big_m"
            })
            invalid_original = await self.request("POST", "/api/solve", json={
                "objective": [1, 2],
                "constraints": [{"coefficients": [1], "sense": "<=", "rhs": 3}],
            })
        self.assertEqual(solve.status_code, 200)
        self.assertEqual(compare.status_code, 200)
        self.assertEqual(export.status_code, 200)
        self.assertEqual(invalid_original.status_code, 422)
        self.assertIsInstance(invalid_original.json()["detail"], list)


if __name__ == "__main__":
    unittest.main()
