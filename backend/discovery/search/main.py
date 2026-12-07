from fastapi import FastAPI

app = FastAPI(title="E-Market Search")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
