import json
import unittest
from fractions import Fraction
from unittest.mock import Mock, create_autospec, patch

import httpx
from google import genai
from google.genai import errors, types

from app.api import routes
from app.main import app
from app.prompts.formulation import FORMULATION_EXAMPLES
from app.schemas.formulation import FormulationResponse
from app.services import formulation_service
from app.services.formulation_rate_limiter import FormulationRateLimiter


def sdk_response(payload=None, finish_reason=types.FinishReason.STOP, prompt_feedback=None):
    content = types.Content(
        role="model",
        parts=[types.Part(text=json.dumps(payload))],
    )
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason=finish_reason)],
        prompt_feedback=prompt_feedback,
    )


def success_payload(
    variables, direction, objective, constraints, warnings=None
):
    return {
        "status": "success",
        "variables": variables,
        "direction": direction,
        "objective": objective,
        "constraints": constraints,
        "warnings": warnings or [],
        "message": None,
    }


def problem_payload(formulation, method="big_m", mode="step_by_step"):
    model = FormulationResponse.model_validate(formulation)
    return {
        "objective": model.objective,
        "constraints": [constraint.model_dump() for constraint in model.constraints],
        "direction": model.direction,
        "method": method,
        "mode": mode,
    }


class FormulationIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = create_autospec(genai.Client, instance=True)
        self.client.models = Mock(spec_set=["generate_content"])
        self.client.close = Mock()
        self.client_constructor = Mock(return_value=self.client)
        self.limiter = FormulationRateLimiter(100, 1000)
        self.limiter_patch = patch.object(routes, "formulation_rate_limiter", self.limiter)
        self.limiter_patch.start()
        self.key_patch = patch.object(formulation_service, "GEMINI_API_KEY", "integration-test-key")
        self.model_patch = patch.object(formulation_service, "GEMINI_MODEL", "integration-test-model")
        self.key_patch.start()
        self.model_patch.start()
        self.addCleanup(self.model_patch.stop)
        self.addCleanup(self.key_patch.stop)
        self.addCleanup(self.limiter_patch.stop)

    def tearDown(self):
        self.client.models.generate_content.reset_mock()
        self.client.close.reset_mock()
        self.client_constructor.reset_mock()

    async def request(self, method, path, **kwargs):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.request(method, path, **kwargs)

    async def formulate(self, payload, text):
        self.client.models.generate_content.reset_mock()
        self.client.close.reset_mock()
        self.client_constructor.reset_mock()
        self.client.models.generate_content.return_value = sdk_response(payload)
        with patch.object(genai, "Client", self.client_constructor):
            return await self.request("POST", "/api/formulate", json={"text": text})

    async def solve(self, formulation, method, mode="step_by_step"):
        return await self.request(
            "POST", "/api/solve", json=problem_payload(formulation, method, mode)
        )

    async def test_six_mathematical_cases_formulate_and_solve_end_to_end(self):
        cases = (
            (
                "maximization",
                success_payload(
                    ["mochilas", "carteras"], "max", ["45", "30"],
                    [
                        {"coefficients": ["2", "1"], "sense": "<=", "rhs": "80"},
                        {"coefficients": ["1", "2"], "sense": "<=", "rhs": "70"},
                    ],
                ),
                "Una empresa produce mochilas y carteras. Cada mochila genera 45 y cada cartera 30 de ganancia. Las mochilas consumen 2 horas de corte y las carteras 1, con 80 horas disponibles. Cada mochila consume 1 unidad de material y cada cartera 2, con 70 unidades disponibles. Maximizar la ganancia.",
                "1950",
                {"x1": "30", "x2": "20"},
            ),
            (
                "minimization with negative rhs",
                FORMULATION_EXAMPLES[1][1],
                FORMULATION_EXAMPLES[1][0],
                "38",
                {"x1": "3", "x2": "5"},
            ),
            (
                "three variables and fractions",
                FORMULATION_EXAMPLES[2][1],
                FORMULATION_EXAMPLES[2][0],
                "85/3",
                {"x1": "10", "x2": "0", "x3": "10"},
            ),
            (
                "infeasible",
                success_payload(
                    ["x1", "x2"], "max", ["3", "2"],
                    [
                        {"coefficients": ["1", "1"], "sense": "<=", "rhs": "4"},
                        {"coefficients": ["1", "1"], "sense": ">=", "rhs": "6"},
                    ],
                ),
                "Maximizar 3x1 + 2x2 sujeto a x1 + x2 <= 4 y x1 + x2 >= 6, con variables no negativas.",
                None,
                None,
            ),
            (
                "unbounded",
                success_payload(
                    ["x1", "x2"], "max", ["1", "1"],
                    [{"coefficients": ["1", "-1"], "sense": ">=", "rhs": "0"}],
                ),
                "Maximizar x1 + x2 sujeto a x1 - x2 >= 0, con variables no negativas.",
                None,
                None,
            ),
            (
                "multiple optima",
                success_payload(
                    ["x1", "x2"], "max", ["2", "2"],
                    [{"coefficients": ["1", "1"], "sense": "<=", "rhs": "10"}],
                ),
                "Maximizar 2x1 + 2x2 sujeto a x1 + x2 <= 10, con variables no negativas.",
                "20",
                None,
            ),
        )

        for name, payload, text, expected_objective, expected_solution in cases:
            with self.subTest(case=name):
                formulated = await self.formulate(payload, text)
                self.assertEqual(formulated.status_code, 200)
                formulated_json = formulated.json()
                self.assertEqual(formulated_json, payload)
                self.assertEqual(
                    self.client.models.generate_content.call_args.kwargs["contents"],
                    text,
                )
                self.assertEqual(self.client_constructor.call_count, 1)
                self.assertEqual(self.client.models.generate_content.call_count, 1)
                self.client.close.assert_called_once()

                for method in ("big_m", "revised_simplex"):
                    with self.subTest(method=method):
                        solved = await self.solve(formulated_json, method)
                        self.assertEqual(solved.status_code, 200)
                        body = solved.json()
                        if name in ("infeasible", "unbounded"):
                            self.assertEqual(body["status"], name)
                        else:
                            self.assertEqual(body["status"], "optimal")
                            self.assertEqual(body["objective_value"], expected_objective)
                            if expected_solution is not None:
                                self.assertEqual(body["solution"], expected_solution)
                        if name == "three variables and fractions":
                            self.assertFalse(body["graphical"]["applicable"])
                        if name == "multiple optima":
                            self.assertTrue(body["special_cases"]["has_multiple_optima"])
                            x1 = Fraction(body["solution"]["x1"])
                            x2 = Fraction(body["solution"]["x2"])
                            self.assertGreaterEqual(x1, 0)
                            self.assertGreaterEqual(x2, 0)
                            self.assertLessEqual(x1 + x2, 10)
                            self.assertEqual(2 * x1 + 2 * x2, 20)

    async def test_case_one_graphics_sensitivity_and_both_solver_modes(self):
        payload = success_payload(
            ["mochilas", "carteras"], "max", ["45", "30"],
            [
                {"coefficients": ["2", "1"], "sense": "<=", "rhs": "80"},
                {"coefficients": ["1", "2"], "sense": "<=", "rhs": "70"},
            ],
        )
        text = "Una empresa produce mochilas y carteras. Cada mochila genera 45 y cada cartera 30 de ganancia. Las mochilas consumen 2 horas de corte y las carteras 1, con 80 horas disponibles. Cada mochila consume 1 unidad de material y cada cartera 2, con 70 unidades disponibles. Maximizar la ganancia."
        formulated = await self.formulate(payload, text)
        self.assertEqual(formulated.status_code, 200)
        formulated_json = formulated.json()
        self.assertEqual(
            self.client.models.generate_content.call_args.kwargs["contents"], text
        )
        for method in ("big_m", "revised_simplex"):
            with self.subTest(method=method):
                direct = await self.solve(formulated_json, method, "direct")
                step_by_step = await self.solve(formulated_json, method, "step_by_step")
                self.assertEqual(direct.status_code, 200)
                self.assertEqual(step_by_step.status_code, 200)
                self.assertEqual(direct.json()["objective_value"], "1950")
                self.assertEqual(step_by_step.json()["objective_value"], "1950")
                self.assertEqual(direct.json()["iterations"], [])
                self.assertTrue(step_by_step.json()["iterations"])
                self.assertTrue(direct.json()["graphical"]["applicable"])
                self.assertTrue(direct.json()["sensitivity"]["applicable"])

        compare = await self.request(
            "POST", "/api/compare", json=problem_payload(formulated_json)
        )
        self.assertEqual(compare.status_code, 200)
        self.assertTrue(compare.json()["comparison"]["same_status"])
        self.assertTrue(compare.json()["comparison"]["same_objective_value"])
        self.assertEqual(compare.json()["big_m"]["objective_value"], "1950")
        self.assertEqual(compare.json()["revised_simplex"]["objective_value"], "1950")

        exported = await self.request(
            "POST", "/api/export/pdf", json=problem_payload(formulated_json)
        )
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(exported.headers["content-type"], "application/pdf")
        self.assertTrue(exported.content.startswith(b"%PDF"))

    async def test_non_success_formulation_states_do_not_enter_solver(self):
        states = ("incomplete", "ambiguous", "unsupported")
        texts = {
            "incomplete": FORMULATION_EXAMPLES[4][0],
            "ambiguous": FORMULATION_EXAMPLES[5][0],
            "unsupported": FORMULATION_EXAMPLES[6][0],
        }
        with patch.object(routes, "solve_problem", wraps=routes.solve_problem) as solve_spy, patch.object(
            routes, "compare_methods", wraps=routes.compare_methods
        ) as compare_spy:
            for state in states:
                payload = {
                    "status": state,
                    "variables": [],
                    "direction": None,
                    "objective": [],
                    "constraints": [],
                    "warnings": [],
                    "message": "Se requiere aclaracion.",
                }
                with self.subTest(state=state):
                    response = await self.formulate(payload, texts[state])
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(
                        self.client.models.generate_content.call_args.kwargs["contents"],
                        texts[state],
                    )
                    body = response.json()
                    self.assertEqual(body["status"], state)
                    self.assertTrue(body["message"])
                    self.assertEqual(body["variables"], [])
                    self.assertIsNone(body["direction"])
                    self.assertEqual(body["objective"], [])
                    self.assertEqual(body["constraints"], [])
        solve_spy.assert_not_called()
        compare_spy.assert_not_called()

    async def test_sdk_response_errors_map_to_502_without_retry_or_leak(self):
        invalid_json = types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(parts=[types.Part(text="{bad-json")]),
                    finish_reason=types.FinishReason.STOP,
                )
            ]
        )
        invalid_dimensions = success_payload(
            ["x1", "x2"], "max", ["1"],
            [{"coefficients": ["1", "0"], "sense": "<=", "rhs": "1"}],
        )
        invalid_rational = success_payload(
            ["x1"], "max", ["NaN"],
            [{"coefficients": ["1"], "sense": "<=", "rhs": "1"}],
        )
        truncated = sdk_response(
            success_payload(
                ["x1"], "max", ["1"],
                [{"coefficients": ["1"], "sense": "<=", "rhs": "1"}],
            ),
            finish_reason=types.FinishReason.MAX_TOKENS,
        )
        blocked = sdk_response(
            None,
            prompt_feedback=types.GenerateContentResponsePromptFeedback(
                block_reason=types.BlockedReason.SAFETY
            ),
        )
        responses = (invalid_json, sdk_response(invalid_dimensions), sdk_response(invalid_rational), truncated, blocked)
        for response_object in responses:
            with self.subTest(response=response_object):
                self.client.models.generate_content.reset_mock()
                self.client.close.reset_mock()
                self.client_constructor.reset_mock()
                self.client.models.generate_content.return_value = response_object
                with patch.object(genai, "Client", self.client_constructor):
                    response = await self.request(
                        "POST", "/api/formulate", json={"text": "Problema de prueba."}
                    )
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("integration-test-key", response.text)
                self.assertNotIn("Problema de prueba.", response.text)
                self.assertEqual(self.client_constructor.call_count, 1)
                self.assertEqual(self.client.models.generate_content.call_count, 1)
                self.client.close.assert_called_once()

    async def test_provider_error_is_translated_without_retry(self):
        provider_error = errors.APIError(
            500, {"error": {"message": "fake-key and private prompt text"}}
        )
        self.client.models.generate_content.side_effect = provider_error
        with patch.object(genai, "Client", self.client_constructor):
            response = await self.request(
                "POST", "/api/formulate", json={"text": "Problema privado."}
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("fake-key", response.text)
        self.assertNotIn("Problema privado.", response.text)
        self.assertEqual(self.client.models.generate_content.call_count, 1)
        self.client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
