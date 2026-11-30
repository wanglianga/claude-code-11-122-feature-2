import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import UPLOAD_DIR
from .db import Base, SessionLocal, engine
from .routers import auth, batches, catalog, demo, garments, machine, orders, parts, pickups, qc
from .seed import seed


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="门店洗护管理系统（虚构演示）",
    description="收衣 / 顾客确认 / 机台与排程 / 质检 / 取衣。所有织物、程序与设备规则均为虚构，不构成真实化学处理建议。",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, catalog.router, orders.router, garments.router,
          batches.router, machine.router, qc.router, pickups.router, parts.router,
          demo.router):
    app.include_router(r)

os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/api/health")
def health():
    return {"ok": True}
