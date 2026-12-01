/**
 * Servicio API para comunicarse con el Backend FastAPI
 */

const API_BASE_URL = '/api';

export class ApiRequestError extends Error {
  constructor(message, { status = null, retryAfter = null, code = 'api_error', cause } = {}) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.retryAfter = retryAfter;
    this.code = code;
    if (cause) this.cause = cause;
  }
}

function extractApiError(errorData, fallback) {
  if (Array.isArray(errorData?.detail) && errorData.detail.length > 0) {
    const first = errorData.detail[0];
    const msg = first.msg?.replace(/^Value error,\s*/i, '') || fallback;
    return msg;
  }
  if (typeof errorData?.detail === 'string') {
    return errorData.detail;
  }
  return fallback;
}

export async function checkHealth() {
  const response = await fetch(`${API_BASE_URL}/health`);
  if (!response.ok) {
    throw new Error('Error al conectar con el servidor.');
  }
  return response.json();
}

export async function solveLinearProblem(payload) {
  const response = await fetch(`${API_BASE_URL}/solve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(
      extractApiError(errorData, 'Error al procesar el problema en el servidor.')
    );
  }

  return response.json();
}

function retryAfterFrom(response) {
  return response.headers.get('Retry-After');
}

async function readJsonOrNull(response) {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export async function formulateProblem(text, { signal } = {}) {
  if (typeof text !== 'string') {
    throw new ApiRequestError('El enunciado debe ser una cadena de texto.', { code: 'invalid_input' });
  }
  const trimmed = text.trim();
  if (!trimmed) {
    throw new ApiRequestError('Escribe un enunciado para formular el problema.', { code: 'invalid_input' });
  }
  if (text.length > 10000) {
    throw new ApiRequestError('El enunciado no puede superar 10.000 caracteres.', { code: 'invalid_input' });
  }

  let response;
  try {
    response = await fetch(`${API_BASE_URL}/formulate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
      signal,
    });
  } catch (error) {
    if (error?.name === 'AbortError') {
      throw new ApiRequestError('La formulación fue cancelada.', { code: 'aborted', cause: error });
    }
    throw new ApiRequestError('No se pudo conectar con el servicio de formulación.', {
      code: 'network_error',
      cause: error,
    });
  }

  const data = await readJsonOrNull(response);
  if (!response.ok) {
    const detail = extractApiError(data, 'No se pudo formular el problema en el servidor.');
    throw new ApiRequestError(detail, {
      status: response.status,
      retryAfter: retryAfterFrom(response),
      code: 'http_error',
    });
  }
  if (!data || typeof data !== 'object') {
    throw new ApiRequestError('El servidor devolvió una respuesta JSON inválida.', {
      status: response.status,
      code: 'invalid_json',
    });
  }
  return data;
}

export function formulationToFormState(formulation) {
  if (!formulation || formulation.status !== 'success') return null;
  const denseToTerms = (coefficients) => {
    const terms = coefficients.map((coefficient, varIndex) => ({
      varIndex,
      coefficient: String(coefficient).trim(),
    })).filter(({ coefficient }) => !['0', '+0', '-0'].includes(coefficient));
    return terms.length ? terms : [{ varIndex: 0, coefficient: '0' }];
  };
  return {
    variableCount: formulation.variables.length,
    direction: formulation.direction,
    objectiveTerms: denseToTerms(formulation.objective),
    constraints: formulation.constraints.map((constraint) => ({
      terms: denseToTerms(constraint.coefficients),
      sense: constraint.sense,
      rhs: String(constraint.rhs).trim(),
    })),
  };
}

export async function compareLinearMethods(payload) {
  const response = await fetch(`${API_BASE_URL}/compare`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(
      extractApiError(errorData, 'Error al comparar los métodos en el servidor.')
    );
  }

  return response.json();
}

export async function exportSolutionPdf(payload) {
  const response = await fetch(`${API_BASE_URL}/export/pdf`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(
      extractApiError(errorData, 'Error al generar el archivo PDF en el servidor.')
    );
  }

  const blob = await response.blob();
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `solucion_pl_${payload.method || 'big_m'}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}
