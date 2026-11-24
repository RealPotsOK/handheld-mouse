"""Loopback-only inference worker, reached through an SSH tunnel."""

from contextlib import asynccontextmanager

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request

from .config import Settings
from .state import StateStore
from .tracker import TrackingPipeline

pipeline = TrackingPipeline(Settings(), StateStore())


@asynccontextmanager
async def lifespan(_app):
    if not pipeline._load_models():
        raise RuntimeError("Unable to load inference models")
    try:
        yield
    finally:
        pipeline._close_models()


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health():
    return {"ok": True, "backend": pipeline.backend}


@app.post("/infer")
async def infer(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 4_000_000:
            raise HTTPException(413, "Frame too large")
    frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise HTTPException(400, "Invalid JPEG frame")
    return pipeline._process_frame(frame, 0.0)
