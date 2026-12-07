from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.commerce.catalog.routes import router as catalog_router

from .database import DatabaseUnavailable

app = FastAPI(title="E-Market API")
app.include_router(catalog_router)


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_request: Request, _error: DatabaseUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Catalog temporarily unavailable"})


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
