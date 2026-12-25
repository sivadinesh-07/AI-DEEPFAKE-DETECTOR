"""
FastAPI Routes for Real-Time Webcam / Live Video Call Deepfake Detection & Multi-Face Tracking.
"""

import asyncio
from typing import Optional
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel

from backend.app.services.inference_service import TEMPORAL_WINDOW_SIZE
from backend.app.services.webcam_service import (
    DuplicateSessionError,
    SessionInactiveError,
    SessionNotFoundError,
    WebcamSessionManager,
)

router = APIRouter(prefix="/api/v1/webcam", tags=["Webcam"])


class StartSessionRequest(BaseModel):
    force_replace: bool = False
    max_faces: int = 6
    latency_mode: str = "low_latency"
    source_type: str = "webcam"


@router.post("/sessions")
async def start_webcam_session(body: Optional[StartSessionRequest] = None):
    req = body or StartSessionRequest()
    manager = WebcamSessionManager()
    try:
        session = manager.create_session(
            force_replace=req.force_replace,
            max_faces=req.max_faces,
            latency_mode=req.latency_mode,
            source_type=req.source_type,
        )
    except DuplicateSessionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    return {
        "session_id": session.session_id,
        "state": session.state,
        "temporal_window": TEMPORAL_WINDOW_SIZE,
        "max_faces": session.max_faces,
        "latency_mode": session.latency_mode,
        "source_type": session.source_type,
        "temporary_ids_note": (
            "Track IDs are temporary session-local labels and may change after prolonged occlusion or scene cuts."
        ),
    }


async def _handle_frame_bytes(
    session_id: str,
    frame_idx: int,
    timestamp_ms: float,
    jpeg_bytes: bytes,
):
    manager = WebcamSessionManager()
    try:
        session = manager.get_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not jpeg_bytes:
        raise HTTPException(status_code=400, detail="Empty frame payload.")

    try:
        return await asyncio.to_thread(
            session.submit_frame,
            frame_idx=frame_idx,
            timestamp_ms=timestamp_ms,
            jpeg_bytes=jpeg_bytes,
        )
    except SessionInactiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Webcam frame processing failed: {exc}")


@router.post("/sessions/{session_id}/frame")
async def process_webcam_frame(
    session_id: str,
    frame: UploadFile = File(...),
    frame_idx: int = Form(...),
    timestamp_ms: float = Form(...),
):
    jpeg_bytes = await frame.read()
    return await _handle_frame_bytes(session_id, frame_idx, timestamp_ms, jpeg_bytes)


@router.post("/sessions/{session_id}/frame-bin")
async def process_webcam_frame_binary(
    session_id: str,
    request: Request,
    frame_idx: int = Query(...),
    timestamp_ms: float = Query(...),
):
    """Low-overhead binary JPEG frame ingestion without multipart form parsing."""
    jpeg_bytes = await request.body()
    return await _handle_frame_bytes(session_id, frame_idx, timestamp_ms, jpeg_bytes)


@router.get("/sessions/{session_id}")
async def get_webcam_session(session_id: str):
    manager = WebcamSessionManager()
    try:
        session = manager.get_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return session.get_state()


@router.post("/sessions/{session_id}/stop")
async def stop_webcam_session(session_id: str):
    manager = WebcamSessionManager()
    try:
        return manager.stop_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/sessions/{session_id}")
async def delete_webcam_session(session_id: str):
    manager = WebcamSessionManager()
    try:
        manager.delete_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"message": f"Webcam session {session_id} deleted."}
