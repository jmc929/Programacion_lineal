from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ..config import FORMULATION_RATE_LIMIT_RPD, FORMULATION_RATE_LIMIT_RPM
from ..schemas import (
    CompareResponse,
    FormulationRequest,
    FormulationResponse,
    ProblemRequest,
    SolveResponse,
)
from ..services import compare_methods, export_solution_pdf, solve_problem
from ..services.formulation_rate_limiter import (
    FormulationRateLimitExceeded,
    FormulationRateLimiter,
)
from ..services.formulation_service import (
    FormulationAuthenticationError,
    FormulationConfigurationError,
    FormulationConnectionError,
    FormulationProviderError,
    FormulationProviderRequestError,
    FormulationRateLimitError,
    FormulationResponseError,
    FormulationTimeoutError,
    FormulationTransportError,
    formulate_problem,
)


router = APIRouter(prefix="/api")
formulation_rate_limiter = FormulationRateLimiter(
    FORMULATION_RATE_LIMIT_RPM, FORMULATION_RATE_LIMIT_RPD
)
_FORMULATION_ERROR_RESPONSE = {
    "description": "Error de formulacion.",
    "content": {
        "application/json": {
            "schema": {
                "type": "object",
                "properties": {"detail": {"type": "string"}},
                "required": ["detail"],
                "additionalProperties": False,
            }
        }
    },
}


def _formulation_error_response(description: str) -> dict:
    return {**_FORMULATION_ERROR_RESPONSE, "description": description}


@router.get("/health", tags=["health"])
def health_check():
    return {"status": "ok"}


@router.post("/solve", response_model=SolveResponse, tags=["solver"])
def solve(request: ProblemRequest) -> SolveResponse:
    return solve_problem(request)


@router.post(
    "/formulate",
    response_model=FormulationResponse,
    tags=["formulation"],
    responses={
        422: {
            "description": "Solicitud de formulacion invalida.",
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {"detail": {"type": "string"}},
                        "required": ["detail"],
                        "additionalProperties": False,
                    },
                    "example": {"detail": "La solicitud de formulacion no es valida."},
                }
            },
        },
        429: {
            **_formulation_error_response("Limite local o cuota del proveedor alcanzada."),
            "headers": {
                "Retry-After": {
                    "description": "Segundos hasta reintentar; se incluye al alcanzar el limite local.",
                    "schema": {"type": "integer", "minimum": 1},
                }
            },
        },
        500: _formulation_error_response("Error interno de formulacion."),
        502: _formulation_error_response("Respuesta invalida del proveedor."),
        503: _formulation_error_response("Proveedor de formulacion no disponible."),
        504: _formulation_error_response("Tiempo de espera agotado del proveedor."),
    },
    summary="Formula un modelo de programación lineal",
    description=(
        "Traduce lenguaje natural a un modelo de programación lineal sin resolverlo. "
        "Devuelve uno de los estados success, incomplete, ambiguous o unsupported."
    ),
)
def formulate(request: FormulationRequest) -> FormulationResponse:
    try:
        formulation_rate_limiter.reserve()
    except FormulationRateLimitExceeded as exception:
        raise HTTPException(
            status_code=429,
            detail="Se alcanzó el límite local de solicitudes de formulación.",
            headers={"Retry-After": str(exception.retry_after)},
        ) from None

    try:
        return formulate_problem(request)
    except FormulationConfigurationError:
        raise HTTPException(503, detail="La formulación no está configurada en el servidor.") from None
    except FormulationAuthenticationError:
        raise HTTPException(503, detail="El proveedor rechazó las credenciales del servidor.") from None
    except FormulationRateLimitError:
        raise HTTPException(429, detail="El proveedor agotó la cuota de formulación.") from None
    except FormulationTimeoutError:
        raise HTTPException(504, detail="El proveedor tardó demasiado en responder.") from None
    except FormulationConnectionError:
        raise HTTPException(503, detail="No fue posible conectar con el proveedor.") from None
    except FormulationTransportError:
        raise HTTPException(503, detail="No fue posible comunicarse con el proveedor.") from None
    except FormulationProviderRequestError:
        raise HTTPException(502, detail="El proveedor rechazó la solicitud de formulación.") from None
    except FormulationProviderError:
        raise HTTPException(503, detail="El proveedor no está disponible temporalmente.") from None
    except FormulationResponseError:
        raise HTTPException(502, detail="El proveedor devolvió una respuesta inválida.") from None
    except Exception:
        raise HTTPException(500, detail="Ocurrió un error interno al formular el problema.") from None


@router.post("/compare", response_model=CompareResponse, tags=["solver"])
def compare(request: ProblemRequest) -> CompareResponse:
    return compare_methods(request)


@router.post("/export/pdf", tags=["export"])
def export_pdf(request: ProblemRequest) -> Response:
    pdf_bytes = export_solution_pdf(request)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="solucion_programacion_lineal.pdf"'
        },
    )
