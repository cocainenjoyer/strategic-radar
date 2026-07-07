from fastapi import FastAPI

app = FastAPI(title="Strategic Radar", version="0.1.0")


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": "strategic-radar", "status": "ok"}
