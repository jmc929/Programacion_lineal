from fractions import Fraction
import re
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictStr,
    field_validator,
    model_validator,
)


MAX_VARIABLES = 50
MAX_FORMULATION_TEXT_LENGTH = 10_000
MAX_RATIONAL_LENGTH = 1_024
MAX_SCIENTIFIC_EXPONENT = 1_000

_FRONTEND_FRACTION_RE = re.compile(r"^[+-]?[0-9]+/[+-]?[0-9]+$", re.ASCII)
_FRONTEND_NUMBER_RE = re.compile(
    r"^[+-]?([0-9]+(\.[0-9]+)?|\.[0-9]+)$",
    re.ASCII,
)
_SCIENTIFIC_EXPONENT_RE = re.compile(r"[eE]([+-]?[0-9_]+)$", re.ASCII)


def _validate_rational_string(value):
    if not isinstance(value, str):
        raise ValueError("El valor racional debe ser una cadena de texto.")

    normalized = value.strip()
    if not normalized:
        raise ValueError("No se permiten cadenas racionales vacías.")
    if len(normalized) > MAX_RATIONAL_LENGTH:
        raise ValueError(
            f"El valor racional no puede superar {MAX_RATIONAL_LENGTH} caracteres."
        )

    if "e" in normalized.lower():
        exponent_match = _SCIENTIFIC_EXPONENT_RE.search(normalized)
        if not exponent_match:
            raise ValueError("El exponente científico no tiene un formato válido.")
        try:
            exponent = int(exponent_match.group(1))
        except ValueError:
            raise ValueError("El exponente científico no tiene un formato válido.") from None
        if abs(exponent) > MAX_SCIENTIFIC_EXPONENT:
            raise ValueError("El exponente científico supera el límite permitido.")

    if normalized.lower() in {"nan", "infinity", "+infinity", "-infinity"}:
        raise ValueError("El valor debe ser un racional finito.")

    candidate = normalized
    frontend_fraction_match = _FRONTEND_FRACTION_RE.fullmatch(candidate)
    if frontend_fraction_match:
        numerator, denominator = candidate.split("/", 1)
        if denominator.startswith(("+", "-")):
            numerator_sign = -1 if numerator.startswith("-") else 1
            denominator_sign = -1 if denominator.startswith("-") else 1
            numerator_digits = numerator.lstrip("+-")
            denominator_digits = denominator.lstrip("+-")
            combined_sign = numerator_sign * denominator_sign
            candidate = (
                ("-" if combined_sign < 0 else "")
                + numerator_digits
                + "/"
                + denominator_digits
            )

    try:
        fraction_value = Fraction(candidate)
    except (ValueError, ZeroDivisionError):
        raise ValueError("El valor debe representar un número o fracción válida.") from None

    if _FRONTEND_FRACTION_RE.fullmatch(candidate) or _FRONTEND_NUMBER_RE.fullmatch(
        candidate
    ):
        result = candidate
    else:
        result = str(fraction_value)

    if len(result) > MAX_RATIONAL_LENGTH:
        raise ValueError(
            f"El valor racional normalizado no puede superar {MAX_RATIONAL_LENGTH} caracteres."
        )
    return result


def _normalize_variable_name(value):
    if not isinstance(value, str):
        raise ValueError("El nombre de variable debe ser una cadena de texto.")

    normalized = value.strip()
    if not normalized:
        raise ValueError("Los nombres de variables no pueden estar vacíos.")
    return normalized


RationalString = Annotated[
    StrictStr,
    BeforeValidator(_validate_rational_string),
]
VariableName = Annotated[
    StrictStr,
    BeforeValidator(_normalize_variable_name),
]


class FormulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: StrictStr = Field(
        min_length=1,
        max_length=MAX_FORMULATION_TEXT_LENGTH,
    )

    @field_validator("text", mode="before")
    @classmethod
    def normalize_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("El texto de formulación debe ser una cadena de texto.")
        return value.strip()


class FormulationConstraint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coefficients: list[RationalString]
    sense: Literal["<=", ">=", "="]
    rhs: RationalString


class FormulationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "incomplete", "ambiguous", "unsupported"]
    variables: list[VariableName]
    direction: Literal["max", "min"] | None
    objective: list[RationalString]
    constraints: list[FormulationConstraint]
    warnings: list[StrictStr]
    message: StrictStr | None

    @model_validator(mode="after")
    def validate_consistency(self):
        if self.status == "success":
            if not self.variables:
                raise ValueError("Una formulación exitosa requiere al menos una variable.")
            if len(self.variables) > MAX_VARIABLES:
                raise ValueError(
                    f"Una formulación no puede tener más de {MAX_VARIABLES} variables."
                )
            if len(set(self.variables)) != len(self.variables):
                raise ValueError("Los nombres de variables no pueden estar duplicados.")
            if self.direction not in ("max", "min"):
                raise ValueError("Una formulación exitosa requiere dirección max o min.")
            if len(self.objective) != len(self.variables):
                raise ValueError(
                    "El objetivo debe tener un coeficiente por cada variable."
                )
            for index, constraint in enumerate(self.constraints, start=1):
                if len(constraint.coefficients) != len(self.variables):
                    raise ValueError(
                        "La restricción {} debe tener un coeficiente por cada variable.".format(
                            index
                        )
                    )
            return self

        if self.message is None or not self.message.strip():
            raise ValueError(
                "Los estados no exitosos requieren un mensaje no vacío."
            )
        if (
            self.variables
            or self.direction is not None
            or self.objective
            or self.constraints
        ):
            raise ValueError(
                "Los estados no exitosos no pueden incluir datos matemáticos."
            )
        return self
