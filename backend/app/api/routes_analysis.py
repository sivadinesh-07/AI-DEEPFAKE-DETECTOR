"""
FastAPI Analysis Routes: Upload, Status, Result, Timeline, Heatmaps.
"""

import os
import uuid
import shutil
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session
from backend.app.database.database import get_db
from backend.app.database.models import AnalysisRecord
from backend.app.services.job_queue import ForensicJobQueue

router = APIRouter(prefix="/api/v1/analysis", tags=["Analysis"])


def _normalize_suspicious_frames(frames: list, prediction: str | None) -> tuple[list, list]:
    """Ensures FAKE analyses and FAKE tracks always surface their top suspicious keyframes."""
    frame_list = [dict(f) for f in (frames or [])]
    flagged = [f for f in frame_list if f.get("is_suspicious")]
    if flagged:
        return frame_list, flagged

    if prediction == "FAKE" and frame_list:
        top_indices = sorted(
            range(len(frame_list)),
            key=lambda i: (1 if frame_list[i].get("heatmap_url") else 0, float(frame_list[i].get("anomaly_score") or 0.0)),
            reverse=True,
        )[:3]
        top_set = set(top_indices)
        for i in top_set:
            frame_list[i]["is_suspicious"] = True
            frame_list[i]["status"] = "Suspicious"
        return frame_list, [frame_list[i] for i in sorted(top_set)]

    return frame_list, []

from backend.app.utils.paths import RESULTS_DIR, UPLOADS_DIR
UPLOAD_DIR = str(UPLOADS_DIR)
os.makedirs(UPLOAD_DIR, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
MAX_FILE_SIZE_BYTES = 250 * 1024 * 1024  # 250 MB


@router.post("/single-frame")
async def analyze_single_frame_route(file: UploadFile = File(...)):
    import cv2
    import numpy as np

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported image format '{ext}'.")

    raw = await file.read()
    if not raw or len(raw) > 25 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image must be non-empty and under 25MB.")

    bgr = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None or bgr.size == 0:
        raise HTTPException(status_code=400, detail="Could not decode image file.")

    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    frame_id = uuid.uuid4().hex[:8].upper()
    pipeline = ForensicJobQueue().get_pipeline()
    return pipeline.analyze_single_frame(rgb, frame_id=frame_id, output_dir=str(RESULTS_DIR))

@router.post("/upload")
async def upload_video(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    # Validate extension
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported format '{ext}'. Supported: {ALLOWED_EXTENSIONS}")

    # Generate Analysis ID
    short_uuid = uuid.uuid4().hex[:6].upper()
    analysis_id = f"ANL-2026-{short_uuid}"

    # Save to uploads folder
    safe_filename = f"{analysis_id}_{os.path.basename(file.filename)}"
    dest_path = os.path.join(UPLOAD_DIR, safe_filename)

    file_size = 0
    with open(dest_path, "wb") as buffer:
        while content := await file.read(1024 * 1024):  # 1MB chunks
            file_size += len(content)
            if file_size > MAX_FILE_SIZE_BYTES:
                buffer.close()
                os.remove(dest_path)
                raise HTTPException(status_code=413, detail="File too large. Maximum allowed size is 250MB.")
            buffer.write(content)

    # Create DB Record
    record = AnalysisRecord(
        id=analysis_id,
        filename=file.filename,
        file_path=dest_path,
        file_size_bytes=file_size,
        status="queued",
        stage="uploading",
        progress=0
    )
    db.add(record)
    db.commit()

    # Enqueue background job
    job_queue = ForensicJobQueue()
    job_queue.enqueue_analysis(analysis_id, dest_path, file.filename)

    return {
        "analysis_id": analysis_id,
        "status": "queued",
        "filename": file.filename,
        "file_size": file_size,
        "message": "Video uploaded successfully. Analysis job enqueued."
    }

@router.get("/{analysis_id}")
async def get_analysis_status(analysis_id: str, db: Session = Depends(get_db)):
    record = db.query(AnalysisRecord).filter(AnalysisRecord.id == analysis_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Analysis not found.")

    return {
        "analysis_id": record.id,
        "status": record.status,
        "stage": record.stage,
        "progress": record.progress,
        "error_message": record.error_message,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "completed_at": record.completed_at.isoformat() if record.completed_at else None
    }

@router.get("/{analysis_id}/result")
async def get_analysis_result(analysis_id: str, db: Session = Depends(get_db)):
    record = db.query(AnalysisRecord).filter(AnalysisRecord.id == analysis_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Analysis not found.")

    if record.status != "completed":
        return {
            "analysis_id": record.id,
            "status": record.status,
            "stage": record.stage,
            "progress": record.progress,
            "message": "Analysis is still processing. Please check status endpoint."
        }

    top_frames, top_suspicious = _normalize_suspicious_frames(record.frames_json or [], record.prediction)
    normalized_tracks = []
    for tr in (record.tracks_json or []):
        tr_copy = dict(tr)
        tr_frames, tr_susp = _normalize_suspicious_frames(tr_copy.get("all_frames") or [], tr_copy.get("prediction"))
        tr_copy["all_frames"] = tr_frames
        tr_copy["suspicious_frames"] = tr_copy.get("suspicious_frames") or tr_susp
        normalized_tracks.append(tr_copy)

    return {
        "analysis_id": record.id,
        "status": record.status,
        "filename": record.filename,
        "prediction": record.prediction,
        "confidence": record.confidence,
        "processing_time": record.processing_time,
        "metadata": {
            "resolution": record.resolution,
            "duration": record.duration_seconds,
            "fps": record.fps
        },
        "spatial": {
            "score": record.spatial_score
        },
        "temporal": {
            "score": record.temporal_score
        },
        "audio": {
            "score": record.audio_score
        },
        "sync": {
            "score": record.sync_score,
            "status": record.sync_status
        },
        "facial_behavior": {
            "blink": record.blink_anomaly,
            "gaze": record.gaze_anomaly,
            "lip": record.lip_anomaly,
            "mean_ear": record.mean_ear,
            "mean_mar": record.mean_mar
        },
        "timeline": record.timeline_json or [],
        "heatmaps": record.heatmaps_json or [],
        "all_frames": top_frames,
        "suspicious_frames": top_suspicious,
        "tracks": normalized_tracks,
        "multi_face": record.multi_face_json,
        "scene_cuts": record.scene_cuts_json or [],
        "report_url": f"/api/v1/analysis/{record.id}/report"
    }

@router.get("/{analysis_id}/timeline")
async def get_analysis_timeline(analysis_id: str, db: Session = Depends(get_db)):
    record = db.query(AnalysisRecord).filter(AnalysisRecord.id == analysis_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return record.timeline_json or []

@router.get("/{analysis_id}/heatmaps")
async def get_analysis_heatmaps(analysis_id: str, db: Session = Depends(get_db)):
    record = db.query(AnalysisRecord).filter(AnalysisRecord.id == analysis_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return record.heatmaps_json or []

@router.post("/{analysis_id}/retry")
async def retry_analysis(analysis_id: str, db: Session = Depends(get_db)):
    record = db.query(AnalysisRecord).filter(AnalysisRecord.id == analysis_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    if not record.file_path or not os.path.exists(record.file_path):
        raise HTTPException(status_code=400, detail="Source video file no longer exists on disk.")

    record.status = "queued"
    record.stage = "queued"
    record.progress = 0
    record.error_message = None
    db.commit()

    job_queue = ForensicJobQueue()
    job_queue.enqueue_analysis(record.id, record.file_path, record.filename)

    return {"message": f"Analysis {analysis_id} re-enqueued for processing.", "status": "queued"}
