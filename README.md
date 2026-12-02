# SimplexFlow — Formulación y Optimización Lineal

SimplexFlow es una aplicación web para formular, resolver y analizar problemas de programación lineal. Permite describir un problema en lenguaje natural, convertirlo en un modelo matemático editable y resolverlo con implementaciones propias de Gran M y Simplex Revisado, usando aritmética racional exacta.

La formulación automática usa la API de Google Gemini desde el backend. La IA estructura el modelo; no lo resuelve ni inicia el solucionador.

## Stack

- Backend: FastAPI, Pydantic v2 y `google-genai` (Google Gemini API).
- Frontend: React 18 con Vite 5 y JavaScript.
- Modelo de formulación predeterminado: `gemini-3.5-flash-lite`.
- Optimización: Gran M (Tableau) y Simplex Revisado (Dos Fases), sin librerías externas de optimización.
- Despliegue: Docker Compose con frontend compilado y backend FastAPI en un contenedor.

## Funcionalidades

- Formulación en lenguaje natural con estados `success`, `incomplete`, `ambiguous` y `unsupported`.
- Edición manual del modelo generado: maximización/minimización, variables no negativas, restricciones `<=`, `>=` y `=`, y coeficientes racionales.
- Solución directa o paso a paso, comparación de métodos, método gráfico 2D y análisis de sensibilidad.
- Detección de problemas infactibles, no acotados, degenerados y con múltiples óptimos.
- Importación y exportación de problemas JSON/CSV y exportación del paso a paso a PDF.

## Requisitos

- Docker Desktop o Docker Engine con Docker Compose.
- Para desarrollo local: Python 3.11 o superior, Node.js 20 o superior y npm.

## Aplicación desplegada

- Aplicación: (https://simplexflow.onrender.com/)
- Documentación de la API: (https://simplexflow.onrender.com/docs)

## Configuración y variables de entorno

Las variables se leen exclusivamente en el backend. Los valores predeterminados reales son:

| Variable | Predeterminado | Uso |
| --- | --- | --- |
| `GEMINI_API_KEY` | `""` | Credencial del backend para Google Gemini. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Modelo usado para formular. |
| `FORMULATION_RATE_LIMIT_RPM` | `12` | Máximo global de formulaciones por minuto en memoria. |
| `FORMULATION_RATE_LIMIT_RPD` | `450` | Máximo global de formulaciones por día en memoria. |

Para habilitar la formulación:

1. Crea una clave en [Google AI Studio](https://aistudio.google.com/apikey).
2. Copia `.env.example` como `.env`.
3. Escribe la clave únicamente en `GEMINI_API_KEY` dentro de `.env` y no la compartas ni la subas al repositorio.

`GEMINI_API_KEY` nunca se envía al navegador ni se configura en React. Si queda vacía, `/api/formulate` responde con un error controlado de configuración (`503`), pero el solucionador tradicional —Gran M, Simplex Revisado, método gráfico, sensibilidad y PDF— continúa funcionando normalmente.

## Ejecución con Docker Compose

Desde la raíz del repositorio:

```bash
docker compose up --build
```

URLs disponibles:

- Aplicación: `http://localhost:8000`
- Swagger: `http://localhost:8000/docs`
- Salud: `http://localhost:8000/api/health`

Para detener el servicio:

```bash
docker compose down
```

## Desarrollo local

Backend, en una terminal:

```powershell
Set-Location "Backend_programación_lineal"
py -3 -m pip install -r requirements.txt
py -3 -m uvicorn app.main:app --reload --port 8000
```

Frontend, en otra terminal:

```powershell
Set-Location "Frontend_programación_lineal"
npm install
npm run dev
```

Abre `http://localhost:5173`. Vite redirige `/api` al backend en `http://127.0.0.1:8000`.

## API de formulación

### `POST /api/formulate`

Traduce un enunciado a un modelo de programación lineal sin resolverlo.

Solicitud:

```json
{
  "text": "Maximizar la ganancia de mochilas y carteras. Cada mochila deja 45/2 y cada cartera 30; hay restricciones de material y tiempo."
}
```

Respuesta `200` (`FormulationResponse`):

```json
{
  "status": "success",
  "variables": ["mochilas", "carteras"],
  "direction": "max",
  "objective": ["45/2", "30"],
  "constraints": [
    {"coefficients": ["2", "1/3"], "sense": "<=", "rhs": "80"}
  ],
  "warnings": [],
  "message": null
}
```

Todos los coeficientes y RHS son strings racionales. En `success`, `variables`, `direction`, `objective` y `constraints` describen el modelo completo. En los demás estados, las listas matemáticas están vacías, `direction` es `null` y `message` explica qué debe corregirse:

- `success`: el modelo está completo y es compatible con programación lineal continua.
- `incomplete`: falta información indispensable, como ganancias, disponibilidad o coeficientes.
- `ambiguous`: existen interpretaciones matemáticas razonables que cambiarían el modelo.
- `unsupported`: el enunciado exige algo fuera del alcance, por ejemplo variables enteras/binarias, variables libres o negativas, no linealidad o más de 50 variables.

Errores HTTP relevantes:

| Código | Significado |
| --- | --- |
| `422` | Solicitud inválida: falta `text`, está vacío, supera 10.000 caracteres o contiene campos extra. |
| `429` | Límite local o cuota del proveedor alcanzada; puede incluir `Retry-After`. |
| `500` | Error interno de formulación. |
| `502` | Respuesta o solicitud inválida frente al proveedor. |
| `503` | Proveedor no disponible, credenciales ausentes o error de conexión. |
| `504` | Tiempo de espera agotado del proveedor. |

### Flujo de uso

1. Introducir el enunciado.
2. Pulsar **Formular problema**.
3. Revisar y editar variables, coeficientes, signos, sentidos y restricciones.
4. Elegir método y modo.
5. Pulsar **Resolver Modelo**.

La formulación exitosa reemplaza el modelo matemático del formulario, pero no cambia automáticamente el método o el modo, no resuelve el problema y no elimina el texto introducido.

## Pruebas y build

Pruebas del backend en Docker, después de construir la imagen:

```bash
docker compose build
docker run --rm programacion_lineal-linear-solver python -m unittest discover -s tests -q
```

Pruebas ligeras del cliente y adaptación de datos:

```powershell
Set-Location "Frontend_programación_lineal"
node --test test/formulation.test.js
npm run build
```

La construcción Docker también ejecuta `npm install` y `npm run build` dentro de la etapa `frontend-builder`.

## Limitaciones, seguridad y privacidad

- La IA solo estructura el modelo matemático; no calcula óptimos, sensibilidad ni soluciones.
- Una respuesta que cumple el esquema JSON puede contener errores semánticos. El usuario debe revisar coeficientes, signos, sentidos y restricciones antes de resolver.
- Solo se admiten problemas de programación lineal continua con variables no negativas. Se rechazan modelos enteros, binarios, variables libres/negativas y expresiones no lineales.
- Los enunciados se envían a un proveedor externo, Google Gemini. No introduzcas datos personales, sensibles o confidenciales.
- `GEMINI_API_KEY` reside exclusivamente en el backend y no debe aparecer en el cliente React.
- El rate limiting es global, en memoria y por proceso/worker; no es distribuido ni está separado por usuario. Las cuotas reales de Google AI Studio son independientes y pueden variar.

## Otros endpoints

| Método | Ruta | Descripción |
| --- | --- | --- |
| `GET` | `/api/health` | Comprueba el estado del backend. |
| `POST` | `/api/solve` | Resuelve con `big_m` o `revised_simplex`, en modo `direct` o `step_by_step`. |
| `POST` | `/api/compare` | Compara Gran M y Simplex Revisado. |
| `POST` | `/api/export/pdf` | Genera el reporte PDF paso a paso. |

## Documentación adicional

- [Manual de Usuario](docs/Manual_de_Usuario.md)
