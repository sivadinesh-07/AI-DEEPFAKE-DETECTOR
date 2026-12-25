# Deployment & Hosting Guide

You can host this platform in **two ways**:

1. **Unified Full-Stack Container (Easiest — 1 Service, 1 HTTPS URL)**  
   The multi-stage [`Dockerfile`](file:///d:/my/Temporal-Spectral/Dockerfile) builds the React + Vite frontend (`frontend/dist`), bundles the Python FastAPI ML backend + trained `checkpoints/`, pre-caches EfficientNet-B4 and Wav2Vec 2.0 weights, and serves everything from a single container. Ideal for **Hugging Face Spaces (Free 16 GB RAM)**, **Render**, **Railway**, or **Docker VPS**.

2. **Split Hosting (Vercel Frontend + Docker Backend)**  
   Host the static React SPA on **Vercel** ([`vercel.json`](file:///d:/my/Temporal-Spectral/vercel.json)) and deploy only the backend container on **Render**, **Railway**, **Hugging Face Spaces**, or a **VPS**, connected via `VITE_API_BASE_URL`.

> [!IMPORTANT]
> **HTTPS Required for Live Video Call & Webcam Access:** Browser `getDisplayMedia()` (Live Video Call capture) and `getUserMedia()` (Camera) APIs only work on `localhost` or **HTTPS** origins. Hugging Face Spaces, Render, Railway, and Vercel all provide HTTPS automatically.

> [!NOTE]
> **Single Worker (`--workers 1`):** Active live call/webcam sessions and the background upload queue are stored in process memory (`WebcamSessionManager` and `ForensicJobQueue`). Keep `--workers 1` so requests always hit the same worker.

---

## Option 1: Hugging Face Spaces (Free 16 GB RAM • Recommended for Full-Stack)

Hugging Face Spaces provides a free `2 vCPU / 16 GB RAM` Docker runtime that comfortably holds PyTorch, EfficientNet-B4, Bi-LSTM, Wav2Vec 2.0, and MediaPipe in memory.

1. Create a free account at [huggingface.co](https://huggingface.co) and open **Spaces &rarr; Create new Space**.
2. Choose **Space SDK: `Docker`** (`Blank` template) and **Hardware: `CPU basic (16 GB RAM • Free)`**.
3. If your Space README uses YAML frontmatter, set `app_port: 7860` (our `Dockerfile` reads `${PORT:-8000}` automatically).
4. Because `checkpoints/spatial_best.pt` (~73 MB) and `checkpoints/lstm_best.pt` (~17 MB) are binary model weights, enable Git LFS before pushing to Hugging Face:
   ```bash
   git lfs install
   git lfs track "checkpoints/*.pt" "checkpoints/*.pkl" "checkpoints/*.task"
   git add .gitattributes checkpoints/
   git commit -m "Track forensic checkpoints with LFS"
   ```
5. Push your repository to your Space remote:
   ```bash
   git remote add space https://huggingface.co/spaces/YOUR_USERNAME/YOUR_SPACE_NAME
   git push space main
   ```
6. Once built, open your Space's **Direct HTTPS URL** (`https://YOUR_USERNAME-YOUR_SPACE_NAME.hf.space`) — both the React dashboard and `/api/v1/health` run at that single URL.

---

## Option 2: Render (1-Click Docker Web Service)

1. Push your repo to GitHub (our [`.dockerignore`](file:///d:/my/Temporal-Spectral/.dockerignore) automatically excludes `dataset/`, `data/features/`, and `node_modules/`).
2. On [render.com](https://render.com), click **New + &rarr; Blueprint** (or **Web Service**) and connect your repository.
3. Render automatically reads [`render.yaml`](file:///d:/my/Temporal-Spectral/render.yaml) and [`Dockerfile`](file:///d:/my/Temporal-Spectral/Dockerfile):
   - **Instance Type**: Select **Standard (2 GB+ RAM)** or higher to avoid PyTorch OOM kills.
   - **Health Check Path**: `/api/v1/health`.
4. After deployment, open `https://<your-service>.onrender.com` — the React app, uploaded video audit, live call capture, and PDF dossiers are live.

---

## Option 3: Railway

1. On [railway.app](https://railway.app), click **New Project &rarr; Deploy from GitHub repo**.
2. Railway uses [`railway.json`](file:///d:/my/Temporal-Spectral/railway.json) and [`Dockerfile`](file:///d:/my/Temporal-Spectral/Dockerfile) with healthcheck `/api/v1/health`.
3. Under **Settings &rarr; Networking**, click **Generate Domain**. Ensure plan memory is at least **2 GB+**.

---

## Option 4: Self-Hosted Cloud VPS with Docker Compose

On any Ubuntu/Debian VPS with Docker Engine + Docker Compose:

```bash
git clone https://github.com/YOUR_USERNAME/Temporal-Spectral.git
cd Temporal-Spectral
docker compose up -d --build
```

Verify startup logs and health:
```bash
docker compose logs -f
curl http://127.0.0.1:8000/api/v1/health
```
Place Nginx or Caddy with Let's Encrypt HTTPS in front of `http://127.0.0.1:8000` (required for remote webcam / live call browser permissions and large video uploads up to `250 MB` via `client_max_body_size 260M;`).

---

## Option 5: Split Vercel Frontend + Remote Docker Backend

If you prefer hosting only the frontend on **Vercel**:

1. Deploy the Docker container using Option 1, 2, 3, or 4.
2. Import this repo into [Vercel](https://vercel.com/dashboard) (Vercel reads [`vercel.json`](file:///d:/my/Temporal-Spectral/vercel.json) and [`.vercelignore`](file:///d:/my/Temporal-Spectral/.vercelignore)).
3. Add environment variable in Vercel **Settings &rarr; Environment Variables**:
   - `VITE_API_BASE_URL` = `https://your-backend-domain.example.com` (no trailing slash)
4. Trigger **Redeploy** on Vercel. Confirm the top-right badge shows **Engine Ready**.
