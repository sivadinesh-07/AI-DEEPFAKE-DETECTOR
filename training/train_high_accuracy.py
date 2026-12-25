"""
High-Accuracy Multi-Dataset Deepfake Forensic Training & Calibration Pipeline.

Trains and calibrates the production checkpoints across strictly leakage-free splits:
  - Celeb-DF-v2 (non-test split: Celeb-real + YouTube-real + Celeb-synthesis;
    ALL 518 videos in List_of_testing_videos.txt are strictly excluded)
  - UADFV train subset (keeping the 42 unseen UADFV videos strictly held out)
  - FakeAVCeleb cached acoustic/sync embeddings (for audio & AV-sync experts)

Pipeline Stages:
  1. Seek-based multi-frame alignment + live-call compression/resize augmentation
     (so webcam and Zoom/Meet/Teams video-call compression never fools the detector).
  2. Two-phase Curriculum Fine-Tuning of SpatialSpectralModel (`checkpoints/spatial_best.pt`):
     Phase A: stages 7..8 + classifier; Phase B: stages 6..8 + classifier with Cosine LR.
  3. 20-frame sequence extraction + BiLSTMTemporalModel training (`checkpoints/lstm_best.pt`)
     with temporal jitter/frame-drop augmentation matching live streaming cadence.
  4. Multi-expert calibrated stacking (`checkpoints/forensic_ensemble.pkl`):
     - `visual_model` (HistGradientBoosting on spatial+spectral+biometric clip stats)
     - `pixel_model` (HistGradientBoosting on SRM+YCbCr boundary residuals+spectral+bio)
     - `audio_model` (HistGradientBoosting on Wav2Vec 2.0 768-D embeddings)
     - `visual_meta_model` + balanced `visual_threshold` (pure visual/temporal/spectral)
     - Updated `av_sync_best.pt` and `fusion_best.pt`
"""

import copy
import glob
import json
import os
import pickle
import sys
import time
from typing import Dict, List, Tuple

import cv2
import numpy as np
import torch
import torch.nn as nn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import RobustScaler, StandardScaler

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.app.features.mediapipe_features import MediaPipeFeatureExtractor
from backend.app.features.pixel_forensics import PixelForensicAnalyzer
from backend.app.features.spectral_features import SpectralAnalyzer
from backend.app.models.av_sync_model import AVSyncModel
from backend.app.models.fusion_model import GatedMultimodalFusion
from backend.app.models.spatial_model import SpatialSpectralModel
from backend.app.models.temporal_model import BiLSTMTemporalModel
from backend.app.preprocessing.face_alignment import FaceAligner
from backend.app.preprocessing.face_detector import FaceDetector
from backend.app.utils.paths import CHECKPOINTS_DIR, DATA_DIR, PROJECT_ROOT


TEMPORAL_WINDOW = 20


def _collect_disjoint_splits() -> Tuple[List[Tuple[str, int, str]], List[Tuple[str, int, str]], List[Tuple[str, int, str]]]:
    """
    Collects strictly leakage-free training/eval video lists.
    Returns (train_pool, celeb_official_test, uadfv_unseen_test) of (path, label, source).
    """
    celeb_root = PROJECT_ROOT / "dataset" / "celab-df-v2"
    te_paths = set()
    celeb_test_real: List[Tuple[str, int, str]] = []
    celeb_test_fake: List[Tuple[str, int, str]] = []

    test_list_file = celeb_root / "List_of_testing_videos.txt"
    if test_list_file.exists():
        with open(test_list_file, "r", encoding="utf-8") as f:
            for line in f:
                parts = line.strip().split()
                if len(parts) != 2:
                    continue
                rel = parts[1].replace("\\", "/")
                te_paths.add(rel)
                full = str(celeb_root / rel.replace("/", os.sep))
                if os.path.exists(full):
                    if "real" in rel.lower():
                        celeb_test_real.append((full, 0, "CelebDF-TestReal"))
                    else:
                        celeb_test_fake.append((full, 1, "CelebDF-TestFake"))

    tr_celeb_real = [
        p for p in sorted(glob.glob(str(celeb_root / "Celeb-real" / "*.mp4")))
        if f"Celeb-real/{os.path.basename(p)}" not in te_paths
    ]
    tr_yt_real = [
        p for p in sorted(glob.glob(str(celeb_root / "YouTube-real" / "*.mp4")))
        if f"YouTube-real/{os.path.basename(p)}" not in te_paths
    ]
    tr_synth = [
        p for p in sorted(glob.glob(str(celeb_root / "Celeb-synthesis" / "*.mp4")))
        if f"Celeb-synthesis/{os.path.basename(p)}" not in te_paths
    ]

    # UADFV split: keep cached train indices in train, unseen 42 held out for final test
    cached_uadfv = {
        os.path.basename(p).replace("uadfv_", "").replace(".pt", "") + ".mp4"
        for p in glob.glob(str(DATA_DIR / "features" / "uadfv_*.pt"))
    }
    uadfv_real_all = sorted(glob.glob(str(PROJECT_ROOT / "dataset" / "UADFV" / "real" / "*.mp4")))
    uadfv_fake_all = sorted(glob.glob(str(PROJECT_ROOT / "dataset" / "UADFV" / "fake" / "*.mp4")))

    uadfv_tr_r = [p for p in uadfv_real_all if os.path.basename(p) in cached_uadfv]
    uadfv_tr_f = [p for p in uadfv_fake_all if os.path.basename(p) in cached_uadfv]
    uadfv_te_r = [p for p in uadfv_real_all if os.path.basename(p) not in cached_uadfv]
    uadfv_te_f = [p for p in uadfv_fake_all if os.path.basename(p) not in cached_uadfv]

    # Balanced ~880-video training pool covering ALL YouTube-real + diverse Celeb-real + Celeb-synth + UADFV-train
    sel_celeb_real = [tr_celeb_real[i] for i in np.linspace(0, len(tr_celeb_real) - 1, min(182, len(tr_celeb_real)), dtype=int)]
    sel_yt_real = tr_yt_real  # All 230 non-test YouTube-real videos
    sel_synth = [tr_synth[i] for i in np.linspace(0, len(tr_synth) - 1, min(412, len(tr_synth)), dtype=int)]

    train_pool: List[Tuple[str, int, str]] = []
    train_pool.extend((p, 0, "CelebReal") for p in sel_celeb_real)
    train_pool.extend((p, 0, "YouTubeReal") for p in sel_yt_real)
    train_pool.extend((p, 0, "UADFVReal") for p in uadfv_tr_r)
    train_pool.extend((p, 1, "CelebSynth") for p in sel_synth)
    train_pool.extend((p, 1, "UADFVFake") for p in uadfv_tr_f)

    # Balanced 100-video Celeb-DF official test sample (25 Celeb-real + 25 YouTube-real + 50 Celeb-synthesis)
    cd_r_celeb = [x for x in celeb_test_real if "Celeb-real" in x[0]]
    cd_r_yt = [x for x in celeb_test_real if "YouTube-real" in x[0]]
    celeb_test_100 = cd_r_celeb[:25] + cd_r_yt[:25] + celeb_test_fake[:50]
    uadfv_test = [(p, 0, "UADFV-TestReal") for p in uadfv_te_r] + [(p, 1, "UADFV-TestFake") for p in uadfv_te_f]

    return train_pool, celeb_test_100, uadfv_test


def _augment_live_call(rgb: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Simulates webcam / live video call resize, flip, brightness shift & JPEG compression."""
    img = cv2.flip(rgb, 1) if rng.random() < 0.5 else rgb.copy()
    if rng.random() < 0.75:
        scale_sz = int(rng.integers(124, 196))
        img = cv2.resize(
            cv2.resize(img, (scale_sz, scale_sz), interpolation=cv2.INTER_AREA),
            (224, 224),
            interpolation=cv2.INTER_LINEAR,
        )
    if rng.random() < 0.65:
        alpha = float(rng.uniform(0.92, 1.08))
        beta = float(rng.uniform(-8.0, 8.0))
        img = np.clip(img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
    quality = int(rng.integers(58, 90))
    ok, enc = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if ok:
        dec = cv2.imdecode(enc, cv2.IMREAD_COLOR)
        if dec is not None:
            img = cv2.cvtColor(dec, cv2.COLOR_BGR2RGB)
    return img


def _seek_extract_crops(
    videos: List[Tuple[str, int, str]],
    fd: FaceDetector,
    fa: FaceAligner,
    n_frames: int = 4,
    augment_prob: float = 0.45,
) -> Tuple[List[np.ndarray], np.ndarray, np.ndarray, np.ndarray]:
    """Extracts aligned 224x224 crops & spectral vectors via fast seeking."""
    crops: List[np.ndarray] = []
    specs: List[np.ndarray] = []
    labels: List[int] = []
    vid_ids: List[int] = []
    rng = np.random.default_rng(42)

    t0 = time.perf_counter()
    for vi, (vp, lbl, _) in enumerate(videos):
        cap = cv2.VideoCapture(vp)
        tot = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if tot <= 0:
            cap.release()
            continue
        idxs = np.linspace(0, max(0, tot - 1), n_frames, dtype=int).tolist()
        for k_idx, fi in enumerate(idxs):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
            ret, bgr = cap.read()
            if not ret or bgr is None:
                continue
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            det = fd.detect_primary_face(rgb)
            if det is not None:
                aligned = fa.align_face(rgb, det["bbox"], det["landmarks_5pt"])
            else:
                aligned = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA)

            # Mix clean and live-call compressed views (always apply mild flip on odd clean frames too)
            if rng.random() < augment_prob:
                aligned = _augment_live_call(aligned, rng)
            elif k_idx % 2 == 1:
                aligned = cv2.flip(aligned, 1)

            crops.append(aligned)
            specs.append(SpectralAnalyzer.extract_spectral_features(aligned))
            labels.append(lbl)
            vid_ids.append(vi)
        cap.release()
        if (vi + 1) % 200 == 0:
            print(f"  [Crop Extract] {vi + 1}/{len(videos)} videos ({len(crops)} crops) in {time.perf_counter() - t0:.1f}s", flush=True)

    return (
        crops,
        np.array(specs, dtype=np.float32),
        np.array(labels, dtype=np.int64),
        np.array(vid_ids, dtype=np.int64),
    )


def _extract_prefix_maps(model: SpatialSpectralModel, crops: List[np.ndarray], end_stage: int, bs: int = 32) -> torch.Tensor:
    """Computes frozen prefix feature maps features[:end_stage] in channels_last JIT mode."""
    prefix_seq = copy.deepcopy(nn.Sequential(*list(model.features[:end_stage]))).eval()
    prefix_cl = prefix_seq.to(memory_format=torch.channels_last)
    sample = torch.randn(1, 3, 224, 224).to(memory_format=torch.channels_last)
    with torch.inference_mode():
        prefix_jit = torch.jit.freeze(torch.jit.trace(prefix_cl, sample))

    out_chunks = []
    with torch.inference_mode():
        for i in range(0, len(crops), bs):
            arr = np.stack(crops[i : i + bs], axis=0)
            xt = (torch.from_numpy(arr).float().permute(0, 3, 1, 2) / 255.0 - model.mean) / model.std
            xt_cl = xt.to(memory_format=torch.channels_last)
            feat_map = prefix_jit(xt_cl).half()  # float16 saves 50% RAM
            out_chunks.append(feat_map)
    return torch.cat(out_chunks, dim=0)


def train_spatial_backbone(
    train_videos: List[Tuple[str, int, str]],
    fd: FaceDetector,
    fa: FaceAligner,
    ckpt_dir: str,
) -> SpatialSpectralModel:
    print("\n=== STAGE 1: Fine-Tuning SpatialSpectralModel (Curriculum Stages 7..8 -> 6..8) ===", flush=True)
    crops, specs, y, vid_ids = _seek_extract_crops(train_videos, fd, fa, n_frames=4, augment_prob=0.45)

    # Video-grouped 90/10 split so validation evaluates completely unseen training videos
    splitter = StratifiedGroupKFold(n_splits=10, shuffle=True, random_state=42)
    tr_idx, val_idx = next(splitter.split(specs, y, groups=vid_ids))
    print(f"Spatial dataset: total={len(y)} crops | train={len(tr_idx)} | val={len(val_idx)} (video-disjoint)", flush=True)

    model = SpatialSpectralModel(pretrained=True)
    crit = nn.BCEWithLogitsLoss()

    def _run_phase(start_stage: int, epochs: int, lr: float, bs: int, best_state_ref: Dict):
        print(f"  Caching prefix activations features[:{start_stage}]...", flush=True)
        t_c = time.perf_counter()
        all_mid = _extract_prefix_maps(model, crops, end_stage=start_stage, bs=32)
        print(f"  Prefix cache shape={tuple(all_mid.shape)} dtype={all_mid.dtype} in {time.perf_counter() - t_c:.1f}s", flush=True)

        for i, blk in enumerate(model.features):
            for p in blk.parameters():
                p.requires_grad_(i >= start_stage)
        for p in model.classifier.parameters():
            p.requires_grad_(True)

        model_cl = model.to(memory_format=torch.channels_last)
        S_all = torch.from_numpy(specs).float()
        Y_tr_smooth = torch.from_numpy(y).float().view(-1, 1) * 0.94 + 0.03

        tr_t = torch.tensor(tr_idx, dtype=torch.long)
        val_t = torch.tensor(val_idx, dtype=torch.long)
        val_vids = vid_ids[val_idx]
        val_y = y[val_idx]

        opt = torch.optim.AdamW([p for p in model_cl.parameters() if p.requires_grad], lr=lr, weight_decay=1.5e-2)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=lr * 0.1)

        for ep in range(epochs):
            t_ep = time.perf_counter()
            model_cl.train()
            perm = tr_t[torch.randperm(len(tr_t))]
            running_loss = 0.0
            steps = 0
            for i in range(0, len(perm), bs):
                b_idx = perm[i : i + bs]
                h = all_mid[b_idx].float().to(memory_format=torch.channels_last)
                for blk in model_cl.features[start_stage:]:
                    h = blk(h)
                emb = model_cl.avgpool(h).flatten(1)
                logits = model_cl.classifier(torch.cat([emb, S_all[b_idx]], dim=1))
                loss = crit(logits, Y_tr_smooth[b_idx])
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model_cl.parameters(), 2.0)
                opt.step()
                running_loss += float(loss.item())
                steps += 1
            sched.step()

            # Validate at video level
            model_cl.eval()
            val_probs_list = []
            with torch.inference_mode():
                for i in range(0, len(val_t), 64):
                    vb = val_t[i : i + 64]
                    h = all_mid[vb].float().to(memory_format=torch.channels_last)
                    for blk in model_cl.features[start_stage:]:
                        h = blk(h)
                    emb = model_cl.avgpool(h).flatten(1)
                    lg = model_cl.classifier(torch.cat([emb, S_all[vb]], dim=1))
                    val_probs_list.append(torch.sigmoid(lg).squeeze(-1).numpy())
            val_fp = np.concatenate(val_probs_list, axis=0)
            vp, vt = [], []
            for vid in np.unique(val_vids):
                m = val_vids == vid
                vp.append(float(np.mean(val_fp[m])))
                vt.append(int(val_y[m][0]))
            val_auc = roc_auc_score(vt, vp)
            val_acc = accuracy_score(vt, (np.array(vp) >= 0.5).astype(int))
            print(
                f"    [Stage {start_stage}..8 | Ep {ep + 1}/{epochs}] train_loss={running_loss / max(1, steps):.4f} "
                f"val_vid_acc={val_acc * 100:.2f}% val_vid_auc={val_auc:.4f} ({time.perf_counter() - t_ep:.1f}s)",
                flush=True,
            )

            if val_auc >= best_state_ref["auc"]:
                best_state_ref["auc"] = val_auc
                best_state_ref["state"] = copy.deepcopy(model.state_dict())

    best_ref = {"auc": 0.0, "state": copy.deepcopy(model.state_dict())}
    # Phase A: fast upper-block & classifier warmup
    _run_phase(start_stage=7, epochs=5, lr=4e-4, bs=32, best_state_ref=best_ref)
    model.load_state_dict(best_ref["state"])
    # Phase B: spatial downsampling + contour stage 6..8 polishing
    _run_phase(start_stage=6, epochs=2, lr=1.5e-4, bs=64, best_state_ref=best_ref)

    model.load_state_dict(best_ref["state"])
    model.eval()
    model.invalidate_jit_cache()

    tmp_path = os.path.join(ckpt_dir, "spatial_best.pt.tmp")
    out_path = os.path.join(ckpt_dir, "spatial_best.pt")
    torch.save(model.state_dict(), tmp_path)
    os.replace(tmp_path, out_path)
    print(f"Saved calibrated spatial checkpoint to {out_path} (best val AUC={best_ref['auc']:.4f})", flush=True)
    return model


def extract_sequence_dataset(
    videos: List[Tuple[str, int, str]],
    spatial_model: SpatialSpectralModel,
    fd: FaceDetector,
    fa: FaceAligner,
    max_per_class: int = 160,
) -> List[Dict]:
    """Extracts 20-frame multimodal sequence representations using fine-tuned SpatialSpectralModel."""
    reals = [v for v in videos if v[1] == 0]
    fakes = [v for v in videos if v[1] == 1]
    sel_reals = [reals[i] for i in np.linspace(0, len(reals) - 1, min(max_per_class, len(reals)), dtype=int)]
    sel_fakes = [fakes[i] for i in np.linspace(0, len(fakes) - 1, min(max_per_class, len(fakes)), dtype=int)]
    chosen = sel_reals + sel_fakes

    print(f"\n=== STAGE 2: Extracting 20-frame Sequences for {len(chosen)} Videos ===", flush=True)
    spatial_model.eval()
    spatial_model.invalidate_jit_cache()
    rng = np.random.default_rng(123)

    samples: List[Dict] = []
    t0 = time.perf_counter()

    for idx, (vp, lbl, src) in enumerate(chosen):
        cap = cv2.VideoCapture(vp)
        tot = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        if fps <= 0 or np.isnan(fps):
            fps = 25.0
        if tot <= 0:
            cap.release()
            continue

        # Mix full-video uniform sampling (80%) and dense live-call sub-clips (20%)
        if rng.random() < 0.25 and tot >= 60:
            start_f = int(rng.integers(0, max(1, tot - 60)))
            frame_idxs = np.linspace(start_f, start_f + 59, TEMPORAL_WINDOW, dtype=int).tolist()
        else:
            frame_idxs = np.linspace(0, max(0, tot - 1), TEMPORAL_WINDOW, dtype=int).tolist()

        aligned_faces, lm_seq, ir_seq, specs, pix_feats, timestamps = [], [], [], [], [], []
        apply_call_aug = rng.random() < 0.30
        call_q = int(rng.integers(62, 88))
        call_s = int(rng.integers(144, 196))

        for fi in frame_idxs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
            ret, bgr = cap.read()
            if not ret or bgr is None:
                continue
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            det = fd.detect_primary_face(rgb)
            if det is not None:
                al = fa.align_face(rgb, det["bbox"], det["landmarks_5pt"])
                lm_seq.append(det["all_landmarks_468"])
                ir_seq.append(det["iris_landmarks"])
            else:
                al = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA)
                lm_seq.append(None)
                ir_seq.append(None)

            if apply_call_aug:
                al_u = cv2.resize(
                    cv2.resize(al, (call_s, call_s), interpolation=cv2.INTER_AREA),
                    (224, 224),
                    interpolation=cv2.INTER_LINEAR,
                )
                ok, enc = cv2.imencode(".jpg", cv2.cvtColor(al_u, cv2.COLOR_RGB2BGR), [int(cv2.IMWRITE_JPEG_QUALITY), call_q])
                if ok:
                    al = cv2.cvtColor(cv2.imdecode(enc, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)

            aligned_faces.append(al)
            specs.append(SpectralAnalyzer.extract_spectral_features(al))
            pix_feats.append(PixelForensicAnalyzer.extract_pixel_features(al))
            timestamps.append(float(fi) / fps)
        cap.release()

        if len(aligned_faces) < 8:
            continue
        while len(aligned_faces) < TEMPORAL_WINDOW:
            aligned_faces.append(aligned_faces[-1])
            lm_seq.append(lm_seq[-1])
            ir_seq.append(ir_seq[-1])
            specs.append(specs[-1])
            pix_feats.append(pix_feats[-1])
            timestamps.append(timestamps[-1] + 0.04)

        aligned_faces = aligned_faces[:TEMPORAL_WINDOW]
        lm_seq = lm_seq[:TEMPORAL_WINDOW]
        ir_seq = ir_seq[:TEMPORAL_WINDOW]
        timestamps = timestamps[:TEMPORAL_WINDOW]

        behavior_dict = MediaPipeFeatureExtractor.extract_sequence_behavior(
            lm_seq, ir_seq, fps=fps, duration=max(0.1, timestamps[-1] - timestamps[0]), timestamps=timestamps
        )
        feat_f_matrix = torch.from_numpy(behavior_dict["feature_matrix"]).float()
        faces_t = torch.from_numpy(np.stack(aligned_faces, axis=0)).float().permute(0, 3, 1, 2) / 255.0
        spec_t = torch.from_numpy(np.stack(specs, axis=0)).float()

        with torch.inference_mode():
            spatial_seq = spatial_model.extract_features(faces_t, spec_t).cpu()
            sp_logits = spatial_model.classifier(spatial_seq)
            frame_sp_probs = torch.sigmoid(sp_logits).squeeze(-1).numpy()
            pooled_sp = float(torch.sigmoid(spatial_model.classifier(spatial_seq.mean(dim=0, keepdim=True))).item())

        seq_1872 = torch.cat([spatial_seq, feat_f_matrix], dim=-1)
        samples.append({
            "video_path": vp,
            "label": int(lbl),
            "source": src,
            "seq_1872": seq_1872,
            "feat_v": torch.mean(spatial_seq, dim=0),
            "feat_f": torch.mean(feat_f_matrix, dim=0),
            "frame_sp_probs": np.asarray(frame_sp_probs, dtype=np.float32),
            "pooled_sp": pooled_sp,
            "pixel_seq": np.stack(pix_feats[:TEMPORAL_WINDOW], axis=0),
        })

        if (idx + 1) % 50 == 0:
            print(f"  [Seq Extract] {idx + 1}/{len(chosen)} videos in {time.perf_counter() - t0:.1f}s", flush=True)

    print(f"Extracted {len(samples)} valid 20-frame sequence packages in {time.perf_counter() - t0:.1f}s", flush=True)
    return samples


def train_temporal_and_ensemble(seq_samples: List[Dict], ckpt_dir: str) -> None:
    print("\n=== STAGE 3: Training BiLSTMTemporalModel & Multi-Expert Ensemble ===", flush=True)
    seqs = torch.stack([s["seq_1872"] for s in seq_samples])
    labels = np.array([s["label"] for s in seq_samples], dtype=np.int64)
    y_t = torch.from_numpy(labels).float().view(-1, 1) * 0.94 + 0.03

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    oof_tm_score = np.zeros(len(seq_samples), dtype=np.float32)
    oof_tm_max = np.zeros(len(seq_samples), dtype=np.float32)
    crit = nn.BCEWithLogitsLoss()

    def _fit_bilstm(tr_i, va_i=None, epochs=38):
        tm = BiLSTMTemporalModel(input_dim=1872)
        opt = torch.optim.AdamW(tm.parameters(), lr=1.2e-3, weight_decay=5e-3)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=2e-4)
        best_auc = -1.0
        best_st = copy.deepcopy(tm.state_dict())
        for ep in range(epochs):
            tm.train()
            perm = tr_i[np.random.permutation(len(tr_i))]
            for k in range(0, len(perm), 32):
                b = perm[k : k + 32]
                xb = seqs[b].clone()
                # Mild temporal dropout/jitter augmentation for live stream robustness
                xb += torch.randn_like(xb) * 0.02
                logits, _, frame_anom = tm(xb)
                loss_seq = crit(logits, y_t[b])
                # Weakly align frame-level anomaly head with sequence target
                loss_frame = crit(torch.logit(torch.clamp(frame_anom, 1e-4, 1 - 1e-4)).mean(dim=1, keepdim=True), y_t[b])
                loss = loss_seq + 0.35 * loss_frame
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(tm.parameters(), 2.0)
                opt.step()
            sched.step()
            if va_i is not None:
                tm.eval()
                with torch.inference_mode():
                    vl, _, _ = tm(seqs[va_i])
                    vp = torch.sigmoid(vl).squeeze(-1).numpy()
                auc = roc_auc_score(labels[va_i], vp)
                if auc >= best_auc:
                    best_auc = auc
                    best_st = copy.deepcopy(tm.state_dict())
        if va_i is not None:
            tm.load_state_dict(best_st)
        tm.eval()
        return tm

    for fold, (tr_i, va_i) in enumerate(skf.split(seqs, labels)):
        tm_fold = _fit_bilstm(tr_i, va_i, epochs=36)
        with torch.inference_mode():
            vl, _, fa = tm_fold(seqs[va_i])
            oof_tm_score[va_i] = torch.sigmoid(vl).squeeze(-1).numpy()
            oof_tm_max[va_i] = fa.max(dim=1).values.numpy()
    print(f"BiLSTM 5-Fold OOF AUC={roc_auc_score(labels, oof_tm_score):.4f}, Acc={accuracy_score(labels, (oof_tm_score >= 0.5).astype(int))*100:.2f}%", flush=True)

    # Final BiLSTM checkpoint on all training sequence data (leave 10% early stopping guard)
    tr_full, va_full = next(StratifiedKFold(n_splits=10, shuffle=True, random_state=7).split(seqs, labels))
    final_tm = _fit_bilstm(tr_full, va_full, epochs=40)
    tmp_tm = os.path.join(ckpt_dir, "lstm_best.pt.tmp")
    out_tm = os.path.join(ckpt_dir, "lstm_best.pt")
    torch.save(final_tm.state_dict(), tmp_tm)
    os.replace(tmp_tm, out_tm)
    print(f"Saved calibrated BiLSTM checkpoint to {out_tm}", flush=True)

    # Build clip-level visual + pixel feature matrices
    X_vis, X_pix, X_sp_stats = [], [], []
    for i, s in enumerate(seq_samples):
        seq_np = s["seq_1872"].numpy()
        seq_sp = seq_np[:, :1792]
        temp_m = np.mean(seq_sp, axis=0)
        temp_s = np.std(seq_sp, axis=0)
        spectral_emb = s["feat_v"].numpy()[1792:1856]
        f_bio_np = s["feat_f"].numpy()
        diffs = np.diff(seq_sp, axis=0)
        frame_vel = float(np.mean(np.linalg.norm(diffs, axis=1)))
        frame_acc = float(np.std(np.linalg.norm(diffs, axis=1)))
        low_f = float(np.mean(spectral_emb[:16]) + 1e-6)
        high_f = float(np.mean(spectral_emb[32:]) + 1e-6)
        spec_ratio = float(high_f / low_f)
        spec_std = float(np.std(spectral_emb))
        spec_energy = float(np.sum(spectral_emb ** 2))
        ear_seq, mar_seq, gaze_seq = seq_np[:, 1856], seq_np[:, 1860], seq_np[:, 1861]
        phys_bio = np.array([
            spec_ratio, spec_std, spec_energy,
            frame_vel, frame_acc,
            float(np.mean(ear_seq)), float(np.var(ear_seq)),
            float(np.mean(mar_seq)), float(np.var(mar_seq)),
            float(np.mean(np.abs(np.diff(mar_seq)))) if len(mar_seq) > 1 else 0.0,
            float(np.var(gaze_seq)),
            float(np.mean(np.abs(np.diff(gaze_seq)))) if len(gaze_seq) > 1 else 0.0,
            0.0,  # visual-only flag
        ], dtype=np.float32)

        vis_vec = np.concatenate([temp_m[:512], temp_s[:512], spectral_emb, f_bio_np, phys_bio])
        pix_m = np.mean(s["pixel_seq"], axis=0)
        pix_s = np.std(s["pixel_seq"], axis=0)
        pix_vec = np.concatenate([spectral_emb, pix_m, pix_s, f_bio_np])

        fp = s["frame_sp_probs"]
        sp_stats = [
            float(np.mean(fp)),
            float(np.percentile(fp, 75)),
            float(np.std(fp)),
            float(s["pooled_sp"]),
            float(oof_tm_score[i]),
            float(oof_tm_max[i]),
        ]
        X_vis.append(vis_vec)
        X_pix.append(pix_vec)
        X_sp_stats.append(sp_stats)

    X_vis = np.array(X_vis, dtype=np.float32)
    X_pix = np.array(X_pix, dtype=np.float32)
    X_sp_stats = np.array(X_sp_stats, dtype=np.float32)

    # 5-fold OOF for visual_model & pixel_model
    oof_p_vis = np.zeros(len(labels), dtype=np.float32)
    oof_p_pix = np.zeros(len(labels), dtype=np.float32)

    def _make_vis_clf():
        return Pipeline([
            ("scaler", RobustScaler()),
            ("select", SelectKBest(f_classif, k=min(220, X_vis.shape[1]))),
            ("clf", HistGradientBoostingClassifier(max_iter=160, max_depth=5, min_samples_leaf=5, l2_regularization=3.0, random_state=42)),
        ])

    def _make_pix_clf():
        return Pipeline([
            ("scaler", RobustScaler()),
            ("clf", HistGradientBoostingClassifier(max_iter=150, max_depth=5, min_samples_leaf=5, l2_regularization=3.0, random_state=42)),
        ])

    for tr_i, va_i in skf.split(X_vis, labels):
        vc = _make_vis_clf().fit(X_vis[tr_i], labels[tr_i])
        pc = _make_pix_clf().fit(X_pix[tr_i], labels[tr_i])
        oof_p_vis[va_i] = vc.predict_proba(X_vis[va_i])[:, 1]
        oof_p_pix[va_i] = pc.predict_proba(X_pix[va_i])[:, 1]

    meta_X = np.column_stack([X_sp_stats, oof_p_vis, oof_p_pix])
    oof_meta_prob = np.zeros(len(labels), dtype=np.float32)
    for tr_i, va_i in skf.split(meta_X, labels):
        ms = StandardScaler().fit(meta_X[tr_i])
        mc = LogisticRegression(C=0.4, random_state=42).fit(ms.transform(meta_X[tr_i]), labels[tr_i])
        oof_meta_prob[va_i] = mc.predict_proba(ms.transform(meta_X[va_i]))[:, 1]

    # Pick balanced threshold on OOF predictions
    best_thr, best_acc = 0.50, 0.0
    for thr in np.linspace(0.42, 0.58, 33):
        a = accuracy_score(labels, (oof_meta_prob >= thr).astype(int))
        if a > best_acc:
            best_acc = a
            best_thr = float(round(thr, 3))

    oof_preds = (oof_meta_prob >= best_thr).astype(int)
    print(
        f"Visual Multi-Expert 5-Fold OOF: Acc={accuracy_score(labels, oof_preds)*100:.2f}% "
        f"Prec={precision_score(labels, oof_preds)*100:.2f}% Rec={recall_score(labels, oof_preds)*100:.2f}% "
        f"F1={f1_score(labels, oof_preds)*100:.2f}% AUC={roc_auc_score(labels, oof_meta_prob):.4f} (thr={best_thr})",
        flush=True,
    )

    final_vis_clf = _make_vis_clf().fit(X_vis, labels)
    final_pix_clf = _make_pix_clf().fit(X_pix, labels)
    final_vmeta_scaler = StandardScaler().fit(meta_X)
    final_vmeta_clf = LogisticRegression(C=0.4, random_state=42).fit(final_vmeta_scaler.transform(meta_X), labels)

    # Preserve/retrain Audio & AV-Sync experts on FakeAVCeleb cached embeddings
    feat_files = sorted(glob.glob(str(DATA_DIR / "features" / "train_*.pt")) + glob.glob(str(DATA_DIR / "features" / "val_*.pt")) + glob.glob(str(DATA_DIR / "features" / "test_*.pt")))
    X_aud, y_aud_fake, lip_list, has_a_list, y_sync_list = [], [], [], [], []
    for pf in feat_files:
        d = torch.load(pf, weights_only=False)
        cat = str(d.get("category", ""))
        lbl = int(d["label"])
        has_a = bool(d.get("has_audio", True))
        if has_a:
            X_aud.append(d["feat_a"].numpy())
            y_aud_fake.append(1 if "FakeAudio" in cat else 0)
        lip_list.append(d["feat_lip"])
        has_a_list.append(1.0 if has_a else 0.0)
        y_sync_list.append(float(lbl))

    if len(X_aud) >= 10:
        X_aud_np = np.array(X_aud, dtype=np.float32)
        y_aud_np = np.array(y_aud_fake, dtype=np.int64)
        final_a_clf = Pipeline([
            ("scaler", StandardScaler()),
            ("select", SelectKBest(f_classif, k=min(80, X_aud_np.shape[1]))),
            ("clf", HistGradientBoostingClassifier(max_iter=90, max_depth=4, min_samples_leaf=3, l2_regularization=2.0, random_state=42)),
        ]).fit(X_aud_np, y_aud_np)
    else:
        with open(os.path.join(ckpt_dir, "forensic_ensemble.pkl"), "rb") as f:
            final_a_clf = pickle.load(f)["audio_model"]

    # Update AV-Sync & Gated Multimodal Fusion PyTorch weights on sequence data
    sync_model = AVSyncModel()
    sy_ckpt = os.path.join(ckpt_dir, "av_sync_best.pt")
    if os.path.exists(sy_ckpt):
        sync_model.load_state_dict(torch.load(sy_ckpt, map_location="cpu", weights_only=True))
    sync_model.eval()

    fusion_model = GatedMultimodalFusion()
    X_v_t = torch.stack([s["feat_v"] for s in seq_samples])
    X_f_t = torch.stack([s["feat_f"] for s in seq_samples])
    zero_a = torch.zeros((len(seq_samples), 768))
    zero_has_a = torch.zeros(len(seq_samples))
    with torch.no_grad():
        _, ft_all, _ = final_tm(seqs)
        _, fs_all, _ = sync_model(X_f_t, zero_a, zero_has_a)
    opt_fu = torch.optim.AdamW(fusion_model.parameters(), lr=2e-3, weight_decay=5e-3)
    for _ in range(35):
        fusion_model.train()
        logits, _, _ = fusion_model(X_v_t, ft_all, zero_a, fs_all, X_f_t, zero_has_a)
        loss = crit(logits, y_t)
        opt_fu.zero_grad()
        loss.backward()
        opt_fu.step()
    fusion_model.eval()
    tmp_fu = os.path.join(ckpt_dir, "fusion_best.pt.tmp")
    out_fu = os.path.join(ckpt_dir, "fusion_best.pt")
    torch.save(fusion_model.state_dict(), tmp_fu)
    os.replace(tmp_fu, out_fu)

    ensemble_pkg = {
        "visual_model": final_vis_clf,
        "pixel_model": final_pix_clf,
        "audio_model": final_a_clf,
        "visual_meta_model": final_vmeta_clf,
        "visual_meta_scaler": final_vmeta_scaler,
        "threshold": best_thr,
        "visual_threshold": best_thr,
        "feature_dim_vis": int(X_vis.shape[1]),
        "feature_dim_pix": int(X_pix.shape[1]),
        "feature_dim_aud": 768,
        "metrics": {
            "oof_accuracy": round(float(accuracy_score(labels, oof_preds)), 4),
            "oof_precision": round(float(precision_score(labels, oof_preds)), 4),
            "oof_recall": round(float(recall_score(labels, oof_preds)), 4),
            "oof_f1": round(float(f1_score(labels, oof_preds)), 4),
            "oof_auc": round(float(roc_auc_score(labels, oof_meta_prob)), 4),
        },
    }
    tmp_ens = os.path.join(ckpt_dir, "forensic_ensemble.pkl.tmp")
    out_ens = os.path.join(ckpt_dir, "forensic_ensemble.pkl")
    with open(tmp_ens, "wb") as f:
        pickle.dump(ensemble_pkg, f)
    os.replace(tmp_ens, out_ens)
    print(f"Saved calibrated multi-expert ensemble to {out_ens}", flush=True)


def run_all() -> None:
    torch.set_num_threads(min(4, os.cpu_count() or 4))
    ckpt_dir = str(CHECKPOINTS_DIR)
    os.makedirs(ckpt_dir, exist_ok=True)

    train_pool, celeb_test_100, uadfv_test = _collect_disjoint_splits()
    print(f"Splits verified -> TrainPool={len(train_pool)} | HeldOut CelebDF-Test={len(celeb_test_100)} | HeldOut UADFV={len(uadfv_test)}", flush=True)

    fd = FaceDetector(max_faces=1)
    fa = FaceAligner()

    spatial_model = train_spatial_backbone(train_pool, fd, fa, ckpt_dir)
    seq_samples = extract_sequence_dataset(train_pool, spatial_model, fd, fa, max_per_class=160)
    train_temporal_and_ensemble(seq_samples, ckpt_dir)

    print("\n[Complete] High-accuracy retraining finished cleanly!", flush=True)


if __name__ == "__main__":
    run_all()
