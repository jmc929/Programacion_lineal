import os
from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import router


app = FastAPI(
    title="Programación lineal",
    description=(
        "API para resolver problemas de programación lineal con Big M "
        "y simplex revisado usando fracciones exactas."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.exception_handler(RequestValidationError)
async def formulation_validation_error_handler(request, exc):
    if request.url.path == "/api/formulate":
        return JSONResponse(
            status_code=422,
            content={"detail": "La solicitud de formulación no es válida."},
        )
    return await request_validation_exception_handler(request, exc)

# Servir el frontend estático compilado en producción (un solo contenedor)
static_dir = os.path.abspath(
    os.getenv("STATIC_DIR", os.path.join(os.path.dirname(__file__), "..", "static"))
)

if os.path.exists(static_dir):
    assets_dir = os.path.join(static_dir, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):
        file_path = os.path.join(static_dir, full_path)
        if full_path and os.path.isfile(file_path):
            return FileResponse(file_path)
        index_file = os.path.join(static_dir, "index.html")
        if os.path.exists(index_file):
            return FileResponse(index_file)
        return FileResponse(index_file)

