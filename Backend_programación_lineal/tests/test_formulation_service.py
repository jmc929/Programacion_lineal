import importlib
import json
import traceback
import unittest
from contextlib import ExitStack, contextmanager
from unittest.mock import Mock, create_autospec, patch

import httpx
from google import genai
from google.genai import errors, types

from app.schemas.formulation import FormulationRequest
from app.schemas.formulation import FormulationResponse
from app.prompts.formulation import build_formulation_system_prompt
from app.services import formulation_service


def valid_response_payload(status="success"):
    if status == "success":
        return {
            "status": "success",
            "variables": ["producto_A", "producto_B"],
            "direction": "max",
            "objective": ["1/3", "2"],
            "constraints": [
                {"coefficients": ["1", "0"], "sense": "<=", "rhs": "10"},
                {"coefficients": ["0", "1"], "sense": ">=", "rhs": "-2"},
            ],
            "warnings": [],
            "message": None,
        }
    return {
        "status": status,
        "variables": [],
        "direction": None,
        "objective": [],
        "constraints": [],
        "warnings": [],
        "message": "Se requiere información adicional.",
    }


def sdk_response(
    payload=None,
    finish_reason=types.FinishReason.STOP,
    prompt_feedback=None,
    include_candidate=True,
):
    candidates = []
    if include_candidate:
        candidates.append(
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            text=json.dumps(payload or valid_response_payload())
                        )
                    ],
                ),
                finish_reason=finish_reason,
            )
        )
    return types.GenerateContentResponse(
        candidates=candidates or None,
        prompt_feedback=prompt_feedback,
    )


class FormulationServiceTests(unittest.TestCase):
    def setUp(self):
        self.request = FormulationRequest(
            text="Maximiza A y B con recursos limitados."
        )
        self.client = create_autospec(genai.Client, instance=True)
        self.client.models = Mock(spec_set=["generate_content"])
        self.client.close = Mock()
        self.client_constructor = Mock(return_value=self.client)

    @contextmanager
    def call_service(self, response=None, side_effect=None, api_key="test-key"):
        self.client.models.generate_content.reset_mock()
        self.client.models.generate_content.return_value = None
        self.client.models.generate_content.side_effect = None
        self.client.close.reset_mock()
        self.client.close.return_value = None
        self.client.close.side_effect = None
        self.client_constructor.reset_mock()
        self.client_constructor.return_value = self.client
        if response is not None:
            self.client.models.generate_content.return_value = response
        if side_effect is not None:
            self.client.models.generate_content.side_effect = side_effect
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(formulation_service, "GEMINI_API_KEY", api_key)
            )
            stack.enter_context(
                patch.object(formulation_service, "GEMINI_MODEL", "test-model")
            )
            stack.enter_context(
                patch.object(
                    formulation_service,
                    "_load_sdk",
                    return_value=(genai, errors, types),
                )
            )
            stack.enter_context(patch.object(genai, "Client", self.client_constructor))
            yield self.client

    def test_import_does_not_initialize_client(self):
        with patch.object(genai, "Client") as client_constructor:
            importlib.reload(formulation_service)
            client_constructor.assert_not_called()

    def test_missing_api_key_fails_before_sdk_call(self):
        with patch.object(formulation_service, "GEMINI_API_KEY", ""), patch.object(
            formulation_service, "_load_sdk"
        ) as load_sdk:
            with self.assertRaises(formulation_service.FormulationConfigurationError):
                formulation_service.formulate_problem(self.request)
            load_sdk.assert_not_called()

    def test_request_uses_client_http_options_and_one_attempt(self):
        response = sdk_response()
        with self.call_service(response):
            result = formulation_service.formulate_problem(self.request)

        self.assertEqual(result.status, "success")
        client_options = self.client_constructor.call_args.kwargs["http_options"]
        self.assertEqual(client_options.timeout, 30_000)
        self.assertEqual(client_options.retry_options.attempts, 1)
        call = self.client.models.generate_content.call_args
        self.assertEqual(call.kwargs["model"], "test-model")
        self.assertEqual(call.kwargs["contents"], self.request.text)
        config = call.kwargs["config"]
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertEqual(config.max_output_tokens, 8_192)
        self.assertEqual(
            config.system_instruction,
            build_formulation_system_prompt(),
        )
        self.assertEqual(
            config.response_json_schema,
            FormulationResponse.model_json_schema(),
        )
        self.assertIsNone(config.http_options)
        self.assertEqual(self.client.models.generate_content.call_count, 1)
        self.client.close.assert_called_once()

    def test_success_and_all_non_success_states_are_returned(self):
        for status in ("success", "incomplete", "ambiguous", "unsupported"):
            with self.subTest(status=status):
                response = sdk_response(valid_response_payload(status))
                with self.call_service(response):
                    result = formulation_service.formulate_problem(self.request)
                self.assertEqual(result.status, status)

    def test_min_success_preserves_exact_rationals_and_negative_rhs(self):
        payload = valid_response_payload("success")
        payload["direction"] = "min"
        payload["objective"] = ["1e3", "-7/2"]
        payload["constraints"][0]["rhs"] = "-15"
        response = sdk_response(payload)

        with self.call_service(response):
            result = formulation_service.formulate_problem(self.request)

        self.assertEqual(result.direction, "min")
        self.assertEqual(result.objective, ["1000", "-7/2"])
        self.assertEqual(result.constraints[0].rhs, "-15")

    def test_prompt_block_is_rejected_before_candidates(self):
        feedback = types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        )
        response = sdk_response(prompt_feedback=feedback, include_candidate=False)
        with self.call_service(response):
            with self.assertRaises(formulation_service.FormulationResponseError):
                formulation_service.formulate_problem(self.request)

    def test_non_stop_finish_reasons_are_rejected_even_with_valid_json(self):
        finish_reasons = (
            types.FinishReason.MAX_TOKENS,
            types.FinishReason.SAFETY,
            types.FinishReason.RECITATION,
            types.FinishReason.OTHER,
            None,
        )
        for finish_reason in finish_reasons:
            with self.subTest(finish_reason=finish_reason):
                response = sdk_response(finish_reason=finish_reason)
                with self.call_service(response):
                    with self.assertRaises(
                        formulation_service.FormulationResponseError
                    ):
                        formulation_service.formulate_problem(self.request)
                self.client.close.assert_called_once()
            self.client.close.assert_called_once()

    def test_empty_and_invalid_responses_are_rejected(self):
        responses = (
            types.GenerateContentResponse(candidates=None),
            types.GenerateContentResponse(
                candidates=[
                    types.Candidate(
                        finish_reason=types.FinishReason.STOP,
                        content=types.Content(parts=[]),
                    )
                ]
            ),
            sdk_response({"status": "success"}),
        )
        for response in responses:
            with self.subTest(response=response):
                with self.call_service(response):
                    with self.assertRaises(
                        formulation_service.FormulationResponseError
                    ):
                        formulation_service.formulate_problem(self.request)

    def test_malformed_json_is_rejected_without_retry(self):
        response = types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(
                        parts=[types.Part(text="{not-json}")]
                    ),
                    finish_reason=types.FinishReason.STOP,
                )
            ]
        )
        with self.call_service(response):
            with self.assertRaises(formulation_service.FormulationResponseError):
                formulation_service.formulate_problem(self.request)
        self.assertEqual(self.client.models.generate_content.call_count, 1)
        self.client.close.assert_called_once()

    def test_inconsistent_dimensions_are_rejected_by_pydantic(self):
        cases = []
        objective_mismatch = valid_response_payload()
        objective_mismatch["objective"] = ["1/3"]
        cases.append(objective_mismatch)
        coefficients_mismatch = valid_response_payload()
        coefficients_mismatch["constraints"][0]["coefficients"] = ["1"]
        cases.append(coefficients_mismatch)

        for payload in cases:
            with self.subTest(payload=payload):
                with self.call_service(sdk_response(payload)):
                    with self.assertRaises(formulation_service.FormulationResponseError):
                        formulation_service.formulate_problem(self.request)
                self.client.close.assert_called_once()

    def test_provider_statuses_map_to_safe_domain_errors(self):
        cases = (
            (401, formulation_service.FormulationAuthenticationError),
            (403, formulation_service.FormulationAuthenticationError),
            (429, formulation_service.FormulationRateLimitError),
            (400, formulation_service.FormulationProviderRequestError),
            (500, formulation_service.FormulationProviderError),
        )
        for code, expected_exception in cases:
            with self.subTest(code=code):
                provider_error = errors.APIError(
                    code,
                    {
                        "error": {
                            "message": "https://example.test?key=fake-key "
                            "user prompt secret"
                        }
                    },
                )
                with self.call_service(side_effect=provider_error):
                    with self.assertRaises(expected_exception) as raised:
                        formulation_service.formulate_problem(self.request)
                self.client.close.assert_called_once()
                self.assertNotIn("fake-key", str(raised.exception))
                self.assertNotIn("user prompt secret", str(raised.exception))

    def test_timeout_and_connection_errors_use_specific_transport_subclasses(self):
        timeout = httpx.TimeoutException(
            "timeout fake-key",
            request=httpx.Request("POST", "https://example.test"),
        )
        connection = httpx.ConnectError(
            "connection fake-key",
            request=httpx.Request("POST", "https://example.test"),
        )
        cases = (
            (timeout, formulation_service.FormulationTimeoutError),
            (connection, formulation_service.FormulationConnectionError),
        )
        for exception, expected_exception in cases:
            with self.subTest(exception=exception):
                with self.call_service(side_effect=exception):
                    with self.assertRaises(expected_exception):
                        formulation_service.formulate_problem(self.request)
                self.client.close.assert_called_once()

    def test_traceback_suppresses_external_details_and_close_failure_is_safe(self):
        provider_error = errors.APIError(
            500,
            {"message": "https://example.test?key=fake-key full user prompt"},
        )
        with self.call_service(side_effect=provider_error):
            self.client.close.side_effect = RuntimeError("close fake-key")
            try:
                formulation_service.formulate_problem(self.request)
            except formulation_service.FormulationProviderError as exception:
                formatted = "".join(
                    traceback.format_exception(
                        type(exception),
                        exception,
                        exception.__traceback__,
                    )
                )
            else:
                self.fail("Se esperaba FormulationProviderError")

        self.client.close.assert_called_once()
        self.assertNotIn("fake-key", formatted)
        self.assertNotIn("full user prompt", formatted)
        self.assertNotIn("example.test", formatted)


if __name__ == "__main__":
    unittest.main()
