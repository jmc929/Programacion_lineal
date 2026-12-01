from typing import Any

import httpx
from pydantic import ValidationError

from ..config import GEMINI_API_KEY, GEMINI_MODEL
from ..prompts.formulation import build_formulation_system_prompt
from ..schemas.formulation import FormulationRequest, FormulationResponse


REQUEST_TIMEOUT_MS = 30_000
MAX_OUTPUT_TOKENS = 8_192


class FormulationServiceError(Exception):
    """Base exception for formulation service failures."""


class FormulationConfigurationError(FormulationServiceError):
    """The service is not configured with an API key."""


class FormulationAuthenticationError(FormulationServiceError):
    """The provider rejected authentication or authorization."""


class FormulationRateLimitError(FormulationServiceError):
    """The provider quota or rate limit was exceeded."""


class FormulationTransportError(FormulationServiceError):
    """The provider could not be reached or timed out."""


class FormulationTimeoutError(FormulationTransportError):
    """The provider request timed out."""


class FormulationConnectionError(FormulationTransportError):
    """The provider connection failed."""


class FormulationProviderError(FormulationServiceError):
    """The provider returned an internal or unavailable-service error."""


class FormulationProviderRequestError(FormulationProviderError):
    """The provider rejected the request for a non-authentication reason."""


class FormulationResponseError(FormulationServiceError):
    """The model response was empty, blocked, truncated, or invalid."""


def _load_sdk():
    from google import genai
    from google.genai import errors, types

    return genai, errors, types


def _build_generation_config(types: Any):
    return types.GenerateContentConfig(
        system_instruction=build_formulation_system_prompt(),
        response_mime_type="application/json",
        response_json_schema=FormulationResponse.model_json_schema(),
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )


def _map_api_error(exception: Exception):
    code = getattr(exception, "code", None)
    if code in (401, 403):
        return FormulationAuthenticationError(
            "La autenticación o autorización con el proveedor Gemini fue rechazada."
        )
    if code == 429:
        return FormulationRateLimitError(
            "Se alcanzó el límite de cuota o solicitudes del proveedor Gemini."
        )
    if code is not None and 500 <= code <= 599:
        return FormulationProviderError(
            "El proveedor Gemini no está disponible temporalmente."
        )
    if isinstance(code, int) and 400 <= code <= 499:
        return FormulationProviderRequestError(
            "El proveedor Gemini rechazó la solicitud de formulación."
        )
    return FormulationProviderError(
        "El proveedor Gemini devolvió un error no identificado."
    )


def _validate_response(response: Any, types: Any) -> FormulationResponse:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    block_reason = getattr(prompt_feedback, "block_reason", None)
    if block_reason not in (
        None,
        types.BlockedReason.BLOCKED_REASON_UNSPECIFIED,
    ):
        raise FormulationResponseError(
            "La respuesta del modelo fue bloqueada por los filtros de seguridad."
        )

    candidates = getattr(response, "candidates", None)
    if not candidates or candidates[0] is None:
        raise FormulationResponseError(
            "El modelo no devolvió un candidato utilizable."
        )
    candidate = candidates[0]
    if candidate.finish_reason != types.FinishReason.STOP:
        if candidate.finish_reason == types.FinishReason.MAX_TOKENS:
            message = "La respuesta del modelo fue truncada antes de completarse."
        else:
            message = "La respuesta del modelo no terminó con un estado válido."
        raise FormulationResponseError(message)
    if candidate.content is None or not candidate.content.parts:
        raise FormulationResponseError(
            "El modelo no devolvió contenido utilizable."
        )
    if not any(
        isinstance(part.text, str) and part.text.strip()
        for part in candidate.content.parts
    ):
        raise FormulationResponseError(
            "El modelo no devolvió texto utilizable."
        )

    try:
        response_text = response.text
    except Exception:
        response_text = None
    if not isinstance(response_text, str) or not response_text.strip():
        raise FormulationResponseError(
            "El modelo devolvió una respuesta vacía o no utilizable."
        )

    try:
        return FormulationResponse.model_validate_json(response_text)
    except (ValidationError, ValueError):
        raise FormulationResponseError(
            "El modelo devolvió un JSON que no cumple el contrato de formulación."
        ) from None


def _raise_transport_error(exception: Exception):
    if isinstance(exception, httpx.TimeoutException):
        raise FormulationTimeoutError(
            "La solicitud al proveedor Gemini agotó el tiempo de espera."
        ) from None
    if isinstance(
        exception,
        (httpx.ConnectError, httpx.NetworkError, httpx.TransportError),
    ):
        raise FormulationConnectionError(
            "No fue posible conectar con el proveedor Gemini."
        ) from None


def formulate_problem(request: FormulationRequest) -> FormulationResponse:
    """Formulate a linear model without solving it or translating HTTP errors."""
    if not GEMINI_API_KEY.strip():
        raise FormulationConfigurationError(
            "La API de formulación no está configurada."
        )

    client = None
    sdk_errors = None
    try:
        genai, sdk_errors, types = _load_sdk()
        client = genai.Client(
            api_key=GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=REQUEST_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=request.text,
            config=_build_generation_config(types),
        )
        return _validate_response(response, types)
    except FormulationServiceError:
        raise
    except httpx.TimeoutException as exception:
        _raise_transport_error(exception)
    except (httpx.ConnectError, httpx.NetworkError, httpx.TransportError) as exception:
        _raise_transport_error(exception)
    except ImportError:
        raise FormulationProviderError(
            "La dependencia del proveedor Gemini no está disponible."
        ) from None
    except Exception as exception:
        if sdk_errors is not None and isinstance(exception, sdk_errors.APIError):
            raise _map_api_error(exception) from None
        raise FormulationProviderError(
            "Ocurrió un error interno al comunicarse con el proveedor Gemini."
        ) from None
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
