# syntax=docker/dockerfile:1

# Stage 1: Build the modern React + Vite frontend
FROM node:22-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Production FastAPI + PyTorch + MediaPipe ML Backend (+ embedded SPA dist)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive \
    HF_HOME=/app/.cache/huggingface \
    TORCH_HOME=/app/.cache/torch \
    MPLCONFIGDIR=/tmp/matplotlib \
    OMP_NUM_THREADS=4 \
    MKL_NUM_THREADS=4

WORKDIR /app

# Install system dependencies for OpenCV, MediaPipe, FFmpeg, and audio processing
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libsndfile1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /app/backend/requirements.txt

# Pre-cache backbone weights so container cold starts stay fast and reliable
RUN python -c "import torchvision.models as m; m.efficientnet_b4(weights=m.EfficientNet_B4_Weights.DEFAULT)" && \
    python -c "from transformers import Wav2Vec2Model, Wav2Vec2Processor; Wav2Vec2Processor.from_pretrained('facebook/wav2vec2-base-960h'); Wav2Vec2Model.from_pretrained('facebook/wav2vec2-base-960h')"

# Copy backend code, configs, trained checkpoints, and built frontend dist
COPY backend /app/backend
COPY configs /app/configs
COPY checkpoints /app/checkpoints
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

RUN mkdir -p /app/data /app/reports /app/backend/uploads /app/backend/results/heatmaps /app/backend/results/frames /app/backend/results/webcam

EXPOSE 8000

# Health check with ample startup period for PyTorch + MediaPipe initialization
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
    CMD curl -f http://localhost:${PORT:-8000}/api/v1/health || exit 1

# Single worker preserves in-memory live session state and forensic job queue
CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
