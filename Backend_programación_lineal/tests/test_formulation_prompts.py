import json
import unittest

from app.prompts.formulation import (
    FORMULATION_EXAMPLES,
    FORMULATION_SYSTEM_PROMPT,
    build_formulation_system_prompt,
)
from app.schemas import FormulationResponse, ProblemRequest


class FormulationPromptTests(unittest.TestCase):
    def test_prompt_and_exactly_seven_non_empty_examples_exist(self):
        self.assertTrue(FORMULATION_SYSTEM_PROMPT.strip())
        self.assertEqual(len(FORMULATION_EXAMPLES), 7)
        for statement, expected in FORMULATION_EXAMPLES:
            with self.subTest(statement=statement):
                self.assertTrue(statement.strip())
                self.assertIsInstance(expected, dict)

    def test_examples_validate_against_public_response_contract(self):
        for index, (_, expected) in enumerate(FORMULATION_EXAMPLES, start=1):
            with self.subTest(example=index):
                response = FormulationResponse.model_validate(expected)
                self.assertIn(
                    response.status,
                    {"success", "incomplete", "ambiguous", "unsupported"},
                )

    def test_all_four_statuses_and_clean_non_success_fields_are_covered(self):
        statuses = {
            expected["status"] for _, expected in FORMULATION_EXAMPLES
        }
        self.assertEqual(
            statuses,
            {"success", "incomplete", "ambiguous", "unsupported"},
        )
        for statement, expected in FORMULATION_EXAMPLES:
            if expected["status"] != "success":
                with self.subTest(statement=statement):
                    self.assertEqual(expected["variables"], [])
                    self.assertIsNone(expected["direction"])
                    self.assertEqual(expected["objective"], [])
                    self.assertEqual(expected["constraints"], [])
                    self.assertTrue(expected["message"].strip())

    def test_discrete_quantity_examples_include_continuous_modeling_warning(self):
        for index in (0, 2, 3):
            with self.subTest(example=index + 1):
                _, expected = FORMULATION_EXAMPLES[index]
                self.assertEqual(expected["status"], "success")
                self.assertTrue(expected["warnings"])
                self.assertIn("continuas no negativas", expected["warnings"][0])

    def test_example_four_has_exact_unit_conversion_constraint(self):
        _, expected = FORMULATION_EXAMPLES[3]
        self.assertEqual(
            expected["constraints"][0],
            {"coefficients": ["1", "2"], "sense": "<=", "rhs": "100"},
        )

    def test_success_examples_map_directly_to_problem_request(self):
        success_examples = [
            expected
            for _, expected in FORMULATION_EXAMPLES
            if expected["status"] == "success"
        ]
        for expected in success_examples:
            with self.subTest(variables=expected["variables"]):
                response = FormulationResponse.model_validate(expected)
                problem_request = ProblemRequest(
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
                self.assertEqual(
                    len(problem_request.objective),
                    len(response.variables),
                )
                self.assertEqual(
                    len(problem_request.constraints),
                    len(response.constraints),
                )

    def test_examples_serialize_as_json_and_prompt_assembles_without_duplication(self):
        serialized = json.dumps(FORMULATION_EXAMPLES, ensure_ascii=False, indent=2)
        parsed = json.loads(serialized)
        prompt = build_formulation_system_prompt()

        self.assertEqual(len(parsed), 7)
        self.assertIn(FORMULATION_SYSTEM_PROMPT, prompt)
        self.assertEqual(prompt.count(serialized), 1)
        for statement, _ in FORMULATION_EXAMPLES:
            with self.subTest(statement=statement):
                self.assertEqual(prompt.count(statement), 1)


if __name__ == "__main__":
    unittest.main()
