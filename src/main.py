from fastapi import FastAPI

from src.router import router as api_router

app = FastAPI(title="Temp Email")
app.include_router(api_router)
