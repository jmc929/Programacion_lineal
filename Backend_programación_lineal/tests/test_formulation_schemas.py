import unittest
from fractions import Fraction

from pydantic import ValidationError

from app.schemas import (
    FormulationConstraint,
    FormulationRequest,
    FormulationResponse,
    ProblemRequest,
)


def success_payload(variable_count=3):
    variables = [f"x{i}" for i in range(1, variable_count + 1)]
    objective = ["0"] * variable_count
    objective[0] = "1/3"
    if variable_count > 1:
        objective[1] = "-2.5"

    first_coefficients = ["0"] * variable_count
    first_coefficients[0] = "1"
    if variable_count > 1:
        first_coefficients[1] = "0"
    if variable_count > 2:
        first_coefficients[2] = "-7/2"

    second_coefficients = ["0"] * variable_count
    second_coefficients[0] = "0.25"
    if variable_count > 1:
        second_coefficients[1] = "2"

    third_coefficients = ["0"] * variable_count
    third_coefficients[0] = "0"
    if variable_count > 1:
        third_coefficients[1] = "1"
    if variable_count > 2:
        third_coefficients[2] = "1/3"

    constraints = [
        {
            "coefficients": first_coefficients,
            "sense": "<=",
            "rhs": "10",
        },
        {
            "coefficients": second_coefficients,
            "sense": ">=",
            "rhs": "-15",
        },
        {
            "coefficients": third_coefficients,
            "sense": "=",
            "rhs": "0",
        },
    ]
    return {
        "status": "success",
        "variables": variables,
        "direction": "max",
        "objective": objective,
        "constraints": constraints,
        "warnings": [],
        "message": None,
    }


class FormulationRequestTests(unittest.TestCase):
    def test_valid_text_is_stripped(self):
        request = FormulationRequest(text="  maximiza x  ")
        self.assertEqual(request.text, "maximiza x")

    def test_empty_long_invalid_type_and_extra_text_are_rejected(self):
        for value in ("", "   ", "a" * 10001, 10, True, None):
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValidationError):
                    FormulationRequest(text=value)
        with self.assertRaises(ValidationError):
            FormulationRequest(text="x", extra="no")


class FormulationResponseTests(unittest.TestCase):
    def test_success_supports_directions_senses_and_exact_strings(self):
        for direction in ("max", "min"):
            with self.subTest(direction=direction):
                payload = success_payload()
                payload["direction"] = direction
                response = FormulationResponse.model_validate(payload)
                self.assertEqual(response.objective[0], "1/3")
                self.assertEqual(response.constraints[0].rhs, "10")

    def test_success_accepts_maximum_variable_limit(self):
        response = FormulationResponse.model_validate(success_payload(50))
        self.assertEqual(len(response.variables), 50)

    def test_success_accepts_one_variable_and_rejects_more_than_limit(self):
        response = FormulationResponse.model_validate(success_payload(1))
        self.assertEqual(response.variables, ["x1"])

        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(success_payload(51))

    def test_success_rejects_empty_variables_and_missing_direction(self):
        payload = success_payload()
        payload["variables"] = []
        payload["objective"] = []
        payload["constraints"] = []
        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(payload)

        payload = success_payload()
        payload["direction"] = None
        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(payload)

    def test_unknown_status_and_missing_required_fields_are_rejected(self):
        payload = success_payload()
        payload["status"] = "partial"
        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(payload)

        for missing_field in (
            "status",
            "variables",
            "direction",
            "objective",
            "constraints",
            "warnings",
            "message",
        ):
            with self.subTest(missing_field=missing_field):
                incomplete = success_payload()
                del incomplete[missing_field]
                with self.assertRaises(ValidationError):
                    FormulationResponse.model_validate(incomplete)

    def test_success_rejects_dimensions_names_and_invalid_literals(self):
        cases = []

        payload = success_payload()
        payload["objective"] = ["1"]
        cases.append(payload)

        payload = success_payload()
        payload["constraints"][0]["coefficients"] = ["1"]
        cases.append(payload)

        for invalid_variables in (
            ["x1", "x1", "x3"],
            ["x1", " ", "x3"],
            ["x1", " x1 ", "x3"],
        ):
            payload = success_payload()
            payload["variables"] = invalid_variables
            cases.append(payload)

        payload = success_payload()
        payload["direction"] = "maximize"
        cases.append(payload)

        payload = success_payload()
        payload["constraints"][0]["sense"] = "<"
        cases.append(payload)

        for invalid_value in ("1/0", "NaN", "abc", ""):
            payload = success_payload()
            payload["objective"][0] = invalid_value
            cases.append(payload)

        for invalid_value in (10, 0.5, True, None):
            payload = success_payload()
            payload["objective"][0] = invalid_value
            cases.append(payload)

        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    FormulationResponse.model_validate(payload)

    def test_rational_formats_are_preserved_or_normalized_exactly(self):
        expected_values = {
            "50": "50",
            "-2.5": "-2.5",
            "0.25": "0.25",
            ".5": ".5",
            "1/3": "1/3",
            "-7/2": "-7/2",
            "1e3": "1000",
            "2.5e-2": "1/40",
            "1_000": "1000",
            "5.": "5",
        }

        for input_value, expected in expected_values.items():
            with self.subTest(input_value=input_value):
                for location in ("objective", "coefficient", "rhs"):
                    payload = success_payload()
                    if location == "objective":
                        payload["objective"][0] = input_value
                        output = FormulationResponse.model_validate(payload).objective[0]
                    elif location == "coefficient":
                        payload["constraints"][0]["coefficients"][0] = input_value
                        output = FormulationResponse.model_validate(payload).constraints[0].coefficients[0]
                    else:
                        payload["constraints"][0]["rhs"] = input_value
                        output = FormulationResponse.model_validate(payload).constraints[0].rhs
                    self.assertEqual(output, expected)
                    self.assertEqual(Fraction(input_value), Fraction(output))

    def test_invalid_rationals_are_rejected_in_all_math_fields(self):
        invalid_values = (
            "1/0",
            "1/-0",
            "1/+0",
            "-5/-0",
            "NaN",
            "Infinity",
            "-Infinity",
            "abc",
            "",
            "1e1001",
            "1e99999999",
            "1e1_001",
            "1e1_000_000",
            "1e-1_000_000",
        )
        for invalid_value in invalid_values:
            with self.subTest(invalid_value=invalid_value):
                for location in ("objective", "coefficient", "rhs"):
                    payload = success_payload()
                    if location == "objective":
                        payload["objective"][0] = invalid_value
                    elif location == "coefficient":
                        payload["constraints"][0]["coefficients"][0] = invalid_value
                    else:
                        payload["constraints"][0]["rhs"] = invalid_value
                    with self.assertRaises(ValidationError):
                        FormulationResponse.model_validate(payload)

    def test_signed_denominators_are_normalized_exactly(self):
        expected_values = {
            "1/-3": "-1/3",
            "-1/-3": "1/3",
            "1/+3": "1/3",
        }
        for input_value, expected in expected_values.items():
            with self.subTest(input_value=input_value):
                payload = success_payload()
                payload["objective"][0] = input_value
                response = FormulationResponse.model_validate(payload)
                self.assertEqual(response.objective[0], expected)
                self.assertEqual(Fraction(response.objective[0]), Fraction(expected))

    def test_unicode_digits_are_ascii_normalized_or_rejected(self):
        for input_value, expected in (("١٢٣", "123"), ("١/٢", "1/2")):
            with self.subTest(input_value=input_value):
                payload = success_payload()
                payload["objective"][0] = input_value
                response = FormulationResponse.model_validate(payload)
                output = response.objective[0]
                self.assertEqual(output, expected)
                self.assertTrue(output.isascii())
                self.assertEqual(Fraction(output), Fraction(expected))

    def test_normalized_outputs_are_idempotent(self):
        valid_values = (
            "50",
            "-2.5",
            ".5",
            "1/3",
            "1/-3",
            "1e3",
            "2.5e-2",
            "1_000",
            "5.",
            "١٢٣",
            "١/٢",
        )
        for input_value in valid_values:
            with self.subTest(input_value=input_value):
                payload = success_payload()
                payload["objective"][0] = input_value
                output = FormulationResponse.model_validate(payload).objective[0]
                payload["objective"][0] = output
                repeated = FormulationResponse.model_validate(payload).objective[0]
                self.assertEqual(repeated, output)

    def test_normalized_length_limit_is_enforced(self):
        payload = success_payload()
        payload["objective"][0] = "1e1024"
        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(payload)

    def test_rational_length_guard_rejects_oversized_input(self):
        payload = success_payload()
        payload["objective"][0] = "1" * 1025
        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(payload)

    def test_extra_fields_are_rejected(self):
        payload = success_payload()
        payload["extra"] = "no"
        with self.assertRaises(ValidationError):
            FormulationResponse.model_validate(payload)
        with self.assertRaises(ValidationError):
            FormulationConstraint(coefficients=["1"], sense="=", rhs="1", extra="no")

    def test_non_success_states_require_clean_empty_math_and_message(self):
        for status in ("incomplete", "ambiguous", "unsupported"):
            with self.subTest(status=status):
                response = FormulationResponse(
                    status=status,
                    variables=[],
                    direction=None,
                    objective=[],
                    constraints=[],
                    warnings=[],
                    message="Se necesita más información.",
                )
                self.assertEqual(response.variables, [])

                for message in (None, "", "   "):
                    with self.assertRaises(ValidationError):
                        FormulationResponse(
                            status=status,
                            variables=[],
                            direction=None,
                            objective=[],
                            constraints=[],
                            warnings=[],
                            message=message,
                        )

                partial = {
                    "status": status,
                    "variables": ["x1"],
                    "direction": "max",
                    "objective": ["1"],
                    "constraints": [],
                    "warnings": [],
                    "message": "Parcial",
                }
                with self.assertRaises(ValidationError):
                    FormulationResponse.model_validate(partial)


class FormulationIntegrationTests(unittest.TestCase):
    def test_success_maps_to_existing_problem_request(self):
        response = FormulationResponse.model_validate(success_payload())
        problem = ProblemRequest(
            direction=response.direction,
            objective=response.objective,
            constraints=[
                {
                    "coefficients": constraint.coefficients,
                    "sense": constraint.sense,
                    "rhs": constraint.rhs,
                }
                for constraint in response.constraints
            ],
        )
        self.assertEqual(problem.direction, "max")
        self.assertEqual(len(problem.objective), len(response.variables))
        self.assertEqual(len(problem.constraints), 3)
        self.assertEqual(Fraction(problem.objective[0]), Fraction("1/3"))
        self.assertEqual(Fraction(problem.constraints[0].rhs), Fraction(10))

    def test_json_schema_is_generated(self):
        schema = FormulationResponse.model_json_schema()
        self.assertEqual(schema["type"], "object")
        self.assertIn("properties", schema)
        self.assertIn("status", schema["properties"])
        self.assertIn("FormulationConstraint", schema["$defs"])
        self.assertEqual(
            set(schema["required"]),
            {
                "status",
                "variables",
                "direction",
                "objective",
                "constraints",
                "warnings",
                "message",
            },
        )


if __name__ == "__main__":
    unittest.main()
