"""
FastAPI Main Application Entrypoint for Neural Facial Media Forensics.
"""

import os
import sys
from pathlib import Path
from contextlib import asynccontextmanager

# Ensure repository root is on sys.path regardless of execution directory
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.utils.paths import RESULTS_DIR, UPLOADS_DIR, ensure_directories
from backend.app.database.database import init_db
from backend.app.api.routes_analysis import router as analysis_router
from backend.app.api.routes_reports import router as reports_router
from backend.app.api.routes_history import router as history_router
from backend.app.api.routes_webcam import router as webcam_router
from backend.app.services.job_queue import ForensicJobQueue
from backend.app.services.webcam_service import WebcamSessionManager

# Ensure required runtime folders exist
ensure_directories()

# Ensure DB tables exist
init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    print("[Startup] Database initialized.")
    jq = ForensicJobQueue()
    print("[Startup] Preloading ML pipeline into memory...")
    jq.get_pipeline()
    print("[Startup] Forensic Pipeline loaded and ready for inference!")
    jq.recover_orphaned_jobs()
    yield
    WebcamSessionManager().shutdown_all()
    print("[Shutdown] Media Forensics server shutting down.")


app = FastAPI(
    title="Neural Facial Media Forensics API",
    description="Multimodal Deepfake Detection and Synthetic Media Verification Backend",
    version="1.0.0",
    lifespan=lifespan,
)

# Enable CORS for React frontend (supports localhost, Vercel deployments, and custom domains)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static file directories for Grad-CAM heatmaps, extracted frames, and video files
app.mount("/results", StaticFiles(directory=str(RESULTS_DIR)), name="results")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

# Include Routers
app.include_router(analysis_router)
app.include_router(reports_router)
app.include_router(history_router)
app.include_router(webcam_router)


@app.get("/api/v1/health")
async def health_check():
    return {
        "status": "online",
        "service": "Neural Facial Media Forensics Backend",
        "version": "1.0.0",
    }


# Optional unified SPA hosting when frontend/dist is bundled alongside backend (e.g. Docker / HF Spaces / Render)
FRONTEND_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST_DIR.exists() and (FRONTEND_DIST_DIR / "index.html").exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend_assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_fallback(full_path: str):
        # Never swallow missing API/static backend paths
        if full_path.startswith(("api/", "results/", "uploads/")):
            raise HTTPException(status_code=404, detail="Endpoint not found.")
        dist_root = FRONTEND_DIST_DIR.resolve()
        candidate = (dist_root / full_path).resolve()
        if full_path and candidate.is_file() and os.path.commonpath([str(dist_root), str(candidate)]) == str(dist_root):
            return FileResponse(str(candidate))
        return FileResponse(str(dist_root / "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.app.main:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
    )
