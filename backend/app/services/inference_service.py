"""
End-to-End Forensic Inference Service.
Coordinates the multimodal media forensics pipeline across:
  1. Uploaded videos (multi-face detection, ByteTrack-compatible tracking, scene-cut isolation,
     per-track spatial/spectral/temporal/biometric scoring, video-level audio/AV-sync, Grad-CAM).
  2. Shared live-streaming frame feature extraction & sliding-window sequence scoring
     reused by the real-time webcam forensic pipeline.
"""

import os
import time
import pickle
import threading
import cv2
import numpy as np
import torch
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.app.preprocessing.video_processor import VideoProcessor
from backend.app.preprocessing.frame_sampler import FrameSampler
from backend.app.preprocessing.face_detector import FaceDetector
from backend.app.preprocessing.face_alignment import FaceAligner
from backend.app.preprocessing.face_tracker import ByteTrackFaceTracker, FaceTrack, SceneCutDetector
from backend.app.preprocessing.audio_processor import AudioProcessor
from backend.app.features.mediapipe_features import MediaPipeFeatureExtractor
from backend.app.features.pixel_forensics import PixelForensicAnalyzer
from backend.app.features.spectral_features import SpectralAnalyzer
from backend.app.models.spatial_model import SpatialSpectralModel
from backend.app.models.temporal_model import BiLSTMTemporalModel
from backend.app.models.audio_model import AudioWav2VecModel
from backend.app.models.av_sync_model import AVSyncModel
from backend.app.models.fusion_model import GatedMultimodalFusion
from backend.app.explainability.gradcam import GradCAM
from backend.app.utils.paths import CHECKPOINTS_DIR, RESULTS_DIR


TEMPORAL_WINDOW_SIZE = 20


class ForensicInferencePipeline:
    def __init__(self, checkpoint_dir: str = str(CHECKPOINTS_DIR)):
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        if self.device.type == "cpu":
            # Avoid OpenMP oversubscription on multi-core CPUs during live EfficientNet inference
            cpu_count = os.cpu_count() or 4
            torch.set_num_threads(min(4, cpu_count))
        self.checkpoint_dir = checkpoint_dir
        self._inference_lock = threading.RLock()

        # Preprocessors
        self.vp = VideoProcessor(target_frames=TEMPORAL_WINDOW_SIZE)
        self.fd = FaceDetector(max_faces=6)
        self.fa = FaceAligner()
        self.ap = AudioProcessor()

        # Models
        self.spatial_model = SpatialSpectralModel(pretrained=True).to(self.device)
        self.temporal_model = BiLSTMTemporalModel(input_dim=1872).to(self.device)
        self.audio_model = AudioWav2VecModel(pretrained=True).to(self.device)
        self.sync_model = AVSyncModel().to(self.device)
        self.fusion_model = GatedMultimodalFusion().to(self.device)
        self.ensemble = None

        # Load weights if checkpoints exist
        self._load_checkpoints()

        # Set evaluation mode
        self.spatial_model.eval()
        self.temporal_model.eval()
        self.audio_model.eval()
        self.sync_model.eval()
        self.fusion_model.eval()

        # Grad-CAM instance
        self.gradcam = GradCAM(self.spatial_model)

    def _load_checkpoints(self):
        ens_ckpt = os.path.join(self.checkpoint_dir, "forensic_ensemble.pkl")
        if os.path.exists(ens_ckpt):
            try:
                with open(ens_ckpt, "rb") as f:
                    self.ensemble = pickle.load(f)
                print(f"[Info] Loaded calibrated forensic ensemble from {ens_ckpt}")
            except Exception as e:
                print(f"[Warning] Failed loading forensic_ensemble.pkl: {e}")

        sp_ckpt = os.path.join(self.checkpoint_dir, "spatial_best.pt")
        if os.path.exists(sp_ckpt):
            try:
                self.spatial_model.load_state_dict(torch.load(sp_ckpt, map_location=self.device, weights_only=True))
            except Exception as e:
                print(f"[Warning] Failed loading spatial_best.pt: {e}")

        tm_ckpt = os.path.join(self.checkpoint_dir, "lstm_best.pt")
        if os.path.exists(tm_ckpt):
            try:
                self.temporal_model.load_state_dict(torch.load(tm_ckpt, map_location=self.device, weights_only=True))
            except Exception as e:
                print(f"[Warning] Failed loading lstm_best.pt: {e}")

        sy_ckpt = os.path.join(self.checkpoint_dir, "av_sync_best.pt")
        if os.path.exists(sy_ckpt):
            try:
                self.sync_model.load_state_dict(torch.load(sy_ckpt, map_location=self.device, weights_only=True))
            except Exception as e:
                print(f"[Warning] Failed loading av_sync_best.pt: {e}")

        fu_ckpt = os.path.join(self.checkpoint_dir, "fusion_best.pt")
        if os.path.exists(fu_ckpt):
            try:
                self.fusion_model.load_state_dict(torch.load(fu_ckpt, map_location=self.device, weights_only=True))
            except Exception as e:
                print(f"[Warning] Failed loading fusion_best.pt: {e}")

    def reload_checkpoints(self):
        """Reloads trained model weights from checkpoints directory."""
        with self._inference_lock:
            self._load_checkpoints()
            self.spatial_model.invalidate_jit_cache()
            self.spatial_model.eval()
            self.temporal_model.eval()
            self.audio_model.eval()
            self.sync_model.eval()
            self.fusion_model.eval()

    def extract_face_batch_features(
        self,
        aligned_faces: List[np.ndarray],
        landmark_seq: List[Optional[np.ndarray]],
        iris_seq: List[Optional[np.ndarray]],
    ) -> Dict[str, Any]:
        """
        Shared per-frame extraction for a batch of aligned 224x224 RGB crops.
        Returns spatial-spectral embeddings (N, 1856), per-frame spatial probabilities (N,),
        16-dim behavioral vectors (N, 16), and tensors for optional Grad-CAM.
        """
        if not aligned_faces:
            raise ValueError("aligned_faces must not be empty.")

        spectral_list = [SpectralAnalyzer.extract_spectral_features(face) for face in aligned_faces]
        pixel_list = [PixelForensicAnalyzer.extract_pixel_features(face) for face in aligned_faces]
        behavior_list = [
            MediaPipeFeatureExtractor.extract_frame_behavior(lms, iris)
            for lms, iris in zip(landmark_seq, iris_seq)
        ]

        faces_arr = np.stack(aligned_faces, axis=0)
        spec_arr = np.stack(spectral_list, axis=0)
        pixel_arr = np.stack(pixel_list, axis=0)
        beh_arr = np.stack(behavior_list, axis=0)

        faces_t = torch.from_numpy(faces_arr).float().permute(0, 3, 1, 2).to(self.device) / 255.0
        spec_t = torch.from_numpy(spec_arr).float().to(self.device)
        feat_f_matrix = torch.from_numpy(beh_arr).float().to(self.device)

        with self._inference_lock, torch.inference_mode():
            spatial_seq = self.spatial_model.extract_features(faces_t, spec_t)  # (N, 1856)
            frame_spatial_logits = self.spatial_model.classifier(spatial_seq)
            frame_spatial_probs = torch.sigmoid(frame_spatial_logits).squeeze(-1).detach().cpu().numpy()
            if frame_spatial_probs.ndim == 0:
                frame_spatial_probs = np.array([float(frame_spatial_probs)], dtype=np.float32)

        return {
            "spatial_seq": spatial_seq,
            "frame_spatial_probs": frame_spatial_probs,
            "feat_f_matrix": feat_f_matrix,
            "faces_t": faces_t,
            "spec_t": spec_t,
            "spectral_arr": spec_arr,
            "pixel_arr": pixel_arr,
        }

    def score_sequence(
        self,
        spatial_seq: torch.Tensor,
        feat_f_matrix: torch.Tensor,
        landmark_seq: List[Optional[np.ndarray]],
        iris_seq: List[Optional[np.ndarray]],
        timestamps: List[float],
        fps: float,
        duration: Optional[float] = None,
        frame_spatial_probs: Optional[np.ndarray] = None,
        audio_emb: Optional[torch.Tensor] = None,
        has_audio: bool = False,
        audio_duration: float = 0.0,
        pixel_arr: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        """
        Shared sequence scoring logic across uploaded video tracks and live webcam windows.
        Expects spatial_seq (T, 1856) and feat_f_matrix (T, 16) from a single face track.
        """
        if len(timestamps) < TEMPORAL_WINDOW_SIZE:
            raise ValueError(
                f"Temporal model requires at least {TEMPORAL_WINDOW_SIZE} valid frames; got {len(timestamps)}."
            )

        seq_duration = duration
        if seq_duration is None or seq_duration <= 0:
            seq_duration = max(0.1, float(timestamps[-1] - timestamps[0])) if len(timestamps) > 1 else 0.1

        behavior_dict = MediaPipeFeatureExtractor.extract_sequence_behavior(
            landmark_seq, iris_seq, fps=fps, duration=seq_duration, timestamps=timestamps
        )

        spatial_seq = spatial_seq.to(self.device)
        feat_f_matrix = feat_f_matrix.to(self.device)
        feat_v = torch.mean(spatial_seq, dim=0, keepdim=True)
        feat_f = torch.mean(feat_f_matrix, dim=0, keepdim=True)
        temp_seq = torch.cat([spatial_seq, feat_f_matrix], dim=-1).unsqueeze(0)  # (1, T, 1872)

        has_audio_flag = bool(has_audio and audio_emb is not None)
        has_audio_t = torch.tensor([1 if has_audio_flag else 0], device=self.device)
        if audio_emb is None:
            feat_a = torch.zeros((1, 768), device=self.device)
        else:
            feat_a = audio_emb.view(1, 768).to(self.device)

        with self._inference_lock, torch.inference_mode():
            sp_logits = self.spatial_model.classifier(feat_v)
            spatial_score = float(torch.sigmoid(sp_logits).squeeze().item())

            if frame_spatial_probs is None:
                frame_spatial_logits = self.spatial_model.classifier(spatial_seq)
                frame_spatial_probs = torch.sigmoid(frame_spatial_logits).squeeze(-1).cpu().numpy()

            temp_logits, feat_t, tm_frame_anom = self.temporal_model(temp_seq)
            temporal_score = float(torch.sigmoid(temp_logits).squeeze().item())

            audio_logits = self.audio_model.classifier(feat_a)
            audio_score = float(torch.sigmoid(audio_logits).squeeze().item()) if has_audio_flag else 0.08

            sync_logits, feat_s, sync_score_t = self.sync_model(feat_f, feat_a, has_audio_t)
            sync_score = float(sync_score_t.squeeze().item())
            sync_status = self.sync_model.compute_sync_status(sync_score)

        # Calibrated multi-stream ensemble feature construction (matches training/train_calibrated_model.py)
        fv_np = feat_v.squeeze(0).detach().cpu().numpy()
        temp_seq_np = temp_seq.squeeze(0).detach().cpu().numpy()  # (T, 1872)
        seq_spatial = temp_seq_np[:, :1792]
        temp_m = np.mean(seq_spatial, axis=0)
        temp_s = np.std(seq_spatial, axis=0)
        spectral_emb = fv_np[1792:1856]
        f_bio_np = temp_seq_np[:, 1856:].mean(axis=0)

        low_f = float(np.mean(spectral_emb[:16]) + 1e-6)
        high_f = float(np.mean(spectral_emb[32:]) + 1e-6)
        spec_ratio = float(high_f / low_f)
        spec_std = float(np.std(spectral_emb))
        spec_energy = float(np.sum(spectral_emb ** 2))

        diffs = np.diff(seq_spatial, axis=0)
        frame_velocity = float(np.mean(np.linalg.norm(diffs, axis=1)))
        frame_accel = float(np.std(np.linalg.norm(diffs, axis=1)))

        ear_seq = temp_seq_np[:, 1856]
        mar_seq = temp_seq_np[:, 1860]
        gaze_seq = temp_seq_np[:, 1861]
        ear_mean = float(np.mean(ear_seq))
        ear_var = float(np.var(ear_seq))
        mar_mean = float(np.mean(mar_seq))
        mar_var = float(np.var(mar_seq))
        mar_velocity = float(np.mean(np.abs(np.diff(mar_seq)))) if len(mar_seq) > 1 else 0.0
        gaze_var = float(np.var(gaze_seq))
        gaze_step = float(np.mean(np.abs(np.diff(gaze_seq)))) if len(gaze_seq) > 1 else 0.0
        has_a_vis_slot = 0.0 if (self.ensemble and "visual_meta_model" in self.ensemble) else (1.0 if has_audio_flag else 0.0)
        has_a_float = 1.0 if has_audio_flag else 0.0

        phys_bio = np.array([
            spec_ratio, spec_std, spec_energy,
            frame_velocity, frame_accel,
            ear_mean, ear_var,
            mar_mean, mar_var, mar_velocity,
            gaze_var, gaze_step,
            has_a_vis_slot,
        ], dtype=np.float32)

        vis_vec = np.concatenate([
            temp_m[:512],
            temp_s[:512],
            spectral_emb,
            f_bio_np,
            phys_bio,
        ])
        aud_vec = feat_a.squeeze(0).detach().cpu().numpy()
        tm_frame_anom_np = tm_frame_anom.squeeze(0).detach().cpu().numpy()

        if self.ensemble is not None:
            p_vis = float(self.ensemble["visual_model"].predict_proba([vis_vec])[0, 1])
            if has_audio_flag and audio_duration >= 0.5:
                p_aud = float(self.ensemble["audio_model"].predict_proba([aud_vec])[0, 1])
                audio_score = p_aud
            else:
                p_aud = 0.0
                audio_score = 0.04

            if "visual_meta_model" in self.ensemble and "visual_meta_scaler" in self.ensemble:
                if pixel_arr is not None and len(pixel_arr) > 0:
                    pix_m = np.mean(pixel_arr, axis=0)
                    pix_s = np.std(pixel_arr, axis=0)
                else:
                    pix_m = np.zeros(PixelForensicAnalyzer.FEATURE_DIM, dtype=np.float32)
                    pix_s = np.zeros(PixelForensicAnalyzer.FEATURE_DIM, dtype=np.float32)

                pix_vec = np.concatenate([spectral_emb, pix_m, pix_s, f_bio_np])
                p_pix = float(self.ensemble["pixel_model"].predict_proba([pix_vec])[0, 1])
                sp_mean = float(np.mean(frame_spatial_probs))
                sp_p75 = float(np.percentile(frame_spatial_probs, 75))
                sp_std = float(np.std(frame_spatial_probs))
                tm_max = float(np.max(tm_frame_anom_np)) if len(tm_frame_anom_np) > 0 else float(temporal_score)

                v_meta = np.array([[
                    sp_mean,
                    sp_p75,
                    sp_std,
                    spatial_score,
                    temporal_score,
                    tm_max,
                    p_vis,
                    p_pix,
                ]], dtype=np.float32)
                v_meta_s = self.ensemble["visual_meta_scaler"].transform(v_meta)
                p_vis_cal = float(self.ensemble["visual_meta_model"].predict_proba(v_meta_s)[0, 1])

                if has_audio_flag and audio_duration >= 0.5:
                    if p_aud >= 0.45:
                        prob_fake = 1.0 - (1.0 - p_vis_cal) * (1.0 - p_aud)
                    else:
                        prob_fake = 0.85 * p_vis_cal + 0.15 * p_aud
                else:
                    prob_fake = p_vis_cal

                threshold = float(self.ensemble.get("visual_threshold", self.ensemble.get("threshold", 0.50)))
                prob_fake = float(np.clip(prob_fake, 0.01, 0.99))
                confidence = prob_fake if prob_fake >= threshold else (1.0 - prob_fake)
                prediction = "FAKE" if prob_fake >= threshold else "REAL"
                spatial_score = float(np.clip(0.55 * sp_mean + 0.45 * p_vis_cal, 0.02, 0.98))
            elif "meta_model" in self.ensemble and "meta_scaler" in self.ensemble:
                meta_feat = np.array([[
                    p_vis,
                    p_aud,
                    spatial_score,
                    temporal_score,
                    sync_score,
                    spec_ratio,
                    has_a_float,
                    max(p_vis, p_aud),
                    p_vis * p_aud,
                    abs(p_vis - p_aud),
                ]])
                meta_feat_s = self.ensemble["meta_scaler"].transform(meta_feat)
                prob_fake = float(self.ensemble["meta_model"].predict_proba(meta_feat_s)[0, 1])
                threshold = float(self.ensemble.get("threshold", 0.50))
                prob_fake = float(np.clip(prob_fake, 0.01, 0.99))
                confidence = prob_fake if prob_fake >= threshold else (1.0 - prob_fake)
                prediction = "FAKE" if prob_fake >= threshold else "REAL"
                spatial_score = float(np.clip(0.70 * p_vis + 0.30 * spatial_score, 0.02, 0.98))
            else:
                prob_fake = p_vis if not has_audio_flag else float(np.clip(0.6 * p_vis + 0.4 * p_aud, 0.02, 0.98))
                threshold = float(self.ensemble.get("threshold", 0.50))
                prob_fake = float(np.clip(prob_fake, 0.01, 0.99))
                confidence = prob_fake if prob_fake >= threshold else (1.0 - prob_fake)
                prediction = "FAKE" if prob_fake >= threshold else "REAL"
                spatial_score = float(np.clip(0.70 * p_vis + 0.30 * spatial_score, 0.02, 0.98))
        else:
            with self._inference_lock, torch.no_grad():
                _, probs, _ = self.fusion_model(feat_v, feat_t, feat_a, feat_s, feat_f, has_audio_t)
                prob_fake = float(probs.squeeze().item())
                confidence = prob_fake if prob_fake >= 0.5 else (1.0 - prob_fake)
                prediction = "FAKE" if prob_fake >= 0.5 else "REAL"

        combined_frame_scores = 0.45 * frame_spatial_probs + 0.25 * tm_frame_anom_np + 0.30 * prob_fake
        frame_anomalies = np.clip(combined_frame_scores, 0.02, 0.98).tolist()

        return {
            "prediction": prediction,
            "confidence": round(float(confidence), 4),
            "prob_fake": round(float(prob_fake), 4),
            "spatial_score": round(float(spatial_score), 3),
            "temporal_score": round(float(temporal_score), 3),
            "audio_score": round(float(audio_score), 3),
            "sync_score": round(float(sync_score), 3),
            "sync_status": sync_status,
            "facial_behavior": {
                "blink": round(behavior_dict["blink"]["blink_anomaly_score"], 3),
                "gaze": round(behavior_dict["gaze"]["gaze_anomaly_score"], 3),
                "lip": round(behavior_dict["lip"]["lip_anomaly_score"], 3),
                "mean_ear": behavior_dict["blink"]["mean_ear"],
                "mean_mar": behavior_dict["lip"]["mean_mar"],
            },
            "behavior_matrix": behavior_dict["feature_matrix"],
            "frame_anomalies": frame_anomalies,
        }

    def generate_gradcam_overlay(
        self,
        aligned_rgb: np.ndarray,
        face_t_1: torch.Tensor,
        spec_t_1: torch.Tensor,
    ) -> np.ndarray:
        """Thread-safe Grad-CAM overlay generation on a single 224x224 RGB crop."""
        with self._inference_lock:
            cam = self.gradcam.generate_heatmap(face_t_1.to(self.device), spec_t_1.to(self.device))
        _, overlay = GradCAM.overlay_heatmap(aligned_rgb, cam)
        return overlay

    @staticmethod
    def _decode_scan_frames(video_path: str, max_scan_frames: int = 80) -> Tuple[Dict, List[Dict], List[int]]:
        """
        Reads video metadata and decodes the union of uniform 20 keyframes and
        denser tracking scan frames in a single sequential pass.
        """
        is_valid, err = VideoProcessor(target_frames=TEMPORAL_WINDOW_SIZE).validate_video(video_path)
        if not is_valid:
            raise ValueError(f"Invalid video: {err}")

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Unable to open video {video_path}")

        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        if fps <= 0 or np.isnan(fps):
            fps = 25.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = total_frames / fps if fps > 0 else 0.0

        uniform_20 = FrameSampler.get_uniform_indices(total_frames, TEMPORAL_WINDOW_SIZE)
        dense_indices = FrameSampler.get_uniform_indices(total_frames, min(total_frames, max_scan_frames))
        scan_set = set(uniform_20) | set(dense_indices)

        decoded: List[Dict] = []
        current_idx = 0
        max_target = max(scan_set) if scan_set else 0

        while cap.isOpened() and current_idx <= max_target:
            ret, frame = cap.read()
            if not ret:
                break
            if current_idx in scan_set:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                decoded.append({
                    "frame_idx": current_idx,
                    "timestamp": round(current_idx / fps, 3),
                    "image_rgb": rgb,
                })
            current_idx += 1

        cap.release()
        metadata = {
            "filename": os.path.basename(video_path),
            "width": w,
            "height": h,
            "fps": round(fps, 2),
            "total_frames": total_frames,
            "duration": round(duration, 2),
        }
        return metadata, decoded, uniform_20

    @staticmethod
    def _select_track_observations(
        valid_obs: List[Dict[str, Any]],
        uniform_20_set: set,
    ) -> List[Dict[str, Any]]:
        """
        Selects 20 observations from one track.
        If the track spans the baseline uniform-20 keyframes cleanly, prefers those exact
        indices for single-face backward compatibility; otherwise uniformly samples 20 frames.
        """
        uniform_matches = [obs for obs in valid_obs if obs["frame_idx"] in uniform_20_set]
        if len(uniform_matches) >= TEMPORAL_WINDOW_SIZE:
            chosen_idx = FrameSampler.get_uniform_indices(len(uniform_matches), TEMPORAL_WINDOW_SIZE)
            return [uniform_matches[i] for i in chosen_idx]

        chosen_idx = FrameSampler.get_uniform_indices(len(valid_obs), TEMPORAL_WINDOW_SIZE)
        return [valid_obs[i] for i in chosen_idx]

    def _build_track_evidence(
        self,
        track: FaceTrack,
        chosen_obs: List[Dict[str, Any]],
        seq_scores: Dict[str, Any],
        faces_t: torch.Tensor,
        spec_t: torch.Tensor,
        output_dir: str,
        analysis_id: Optional[str],
        use_legacy_filenames: bool = False,
    ) -> Dict[str, Any]:
        """Generates per-track crops, Grad-CAM heatmaps, timeline, and result dict."""
        analysis_frames_dir = os.path.join(output_dir, "frames", analysis_id if analysis_id else "latest")
        os.makedirs(analysis_frames_dir, exist_ok=True)
        os.makedirs(os.path.join(output_dir, "heatmaps"), exist_ok=True)

        prediction = seq_scores["prediction"]
        frame_anomalies = seq_scores["frame_anomalies"]
        behavior_matrix = seq_scores["behavior_matrix"]

        is_fake_track = prediction == "FAKE"
        suspicious_threshold = 0.50
        sorted_indices = sorted(range(len(frame_anomalies)), key=lambda i: frame_anomalies[i], reverse=True)
        top_suspicious_indices = set(sorted_indices[:3]) if is_fake_track else set()
        primary_keyframe_idx = sorted_indices[0] if sorted_indices else 0

        timeline = []
        heatmaps = []
        all_frames = []
        suspicious_frames = []

        rel_frame_dir = os.path.basename(analysis_frames_dir)
        prefix = f"{analysis_id}_" if analysis_id else ""
        track_tag = "" if use_legacy_filenames else f"track_{track.track_id}_"

        for idx, obs in enumerate(chosen_obs):
            f_idx = obs["frame_idx"]
            ts = obs["timestamp"]
            t_score = round(float(frame_anomalies[idx]), 3)
            if is_fake_track:
                is_suspicious = (t_score >= suspicious_threshold) or (idx in top_suspicious_indices)
            else:
                is_suspicious = t_score >= 0.65

            frame_filename = f"{track_tag}frame_{f_idx}.jpg"
            frame_file_path = os.path.join(analysis_frames_dir, frame_filename)
            cv2.imwrite(frame_file_path, cv2.cvtColor(obs["aligned_rgb"], cv2.COLOR_RGB2BGR))
            frame_url = f"/results/frames/{rel_frame_dir}/{frame_filename}"

            heatmap_url = None
            should_generate_cam = is_suspicious or (idx in top_suspicious_indices) or (idx == primary_keyframe_idx)
            if should_generate_cam:
                overlay = self.generate_gradcam_overlay(
                    obs["aligned_rgb"], faces_t[idx:idx + 1], spec_t[idx:idx + 1]
                )
                cam_name = f"{prefix}{track_tag}heatmap_frame_{f_idx}.jpg"
                cam_path = os.path.join(output_dir, "heatmaps", cam_name)
                cv2.imwrite(cam_path, cv2.cvtColor(overlay, cv2.COLOR_RGB2BGR))
                heatmap_url = f"/results/heatmaps/{cam_name}"

                heatmaps.append({
                    "frame": f_idx,
                    "timestamp": ts,
                    "anomaly_score": t_score,
                    "image_url": heatmap_url,
                    "track_id": track.track_id,
                })

            ear_val = float(behavior_matrix[idx][0]) if idx < len(behavior_matrix) else 0.2
            mar_val = float(behavior_matrix[idx][4]) if idx < len(behavior_matrix) else 0.05

            frame_entry = {
                "frame": f_idx,
                "timestamp": ts,
                "anomaly_score": t_score,
                "is_suspicious": is_suspicious,
                "status": "Suspicious" if is_suspicious else "Normal",
                "frame_url": frame_url,
                "heatmap_url": heatmap_url,
                "ear": round(ear_val, 3),
                "mar": round(mar_val, 3),
                "track_id": track.track_id,
            }
            all_frames.append(frame_entry)
            if is_suspicious:
                suspicious_frames.append(frame_entry)

            timeline.append({
                "frame": f_idx,
                "timestamp": ts,
                "anomaly_score": t_score,
            })

        return {
            "track_id": track.track_id,
            "temporary_id": True,
            "status": "evaluated",
            "prediction": prediction,
            "confidence": seq_scores["confidence"],
            "prob_fake": seq_scores["prob_fake"],
            "insufficient_reason": None,
            "start_timestamp": round(float(track.start_timestamp), 3),
            "end_timestamp": round(float(track.last_timestamp), 3),
            "duration_seconds": round(float(max(0.0, track.last_timestamp - track.start_timestamp)), 3),
            "total_observations": track.total_observations,
            "valid_frames": track.valid_observations,
            "low_quality_frames": track.low_quality_observations,
            "end_reason": track.end_reason,
            "bbox_latest": list(track.bbox),
            "spatial": {"score": seq_scores["spatial_score"]},
            "temporal": {"score": seq_scores["temporal_score"]},
            "facial_behavior": seq_scores["facial_behavior"],
            "timeline": timeline,
            "heatmaps": heatmaps,
            "all_frames": all_frames,
            "suspicious_frames": suspicious_frames,
        }

    def _build_insufficient_track_entry(
        self,
        track: FaceTrack,
        output_dir: str,
        analysis_id: Optional[str],
    ) -> Dict[str, Any]:
        """Builds an honest Insufficient Evidence entry without labeling real or fake."""
        all_obs = list(track.samples)
        valid_obs = [o for o in all_obs if o.get("is_valid")]
        spatial_score: Optional[float] = None
        preview_frames: List[Dict[str, Any]] = []

        if valid_obs:
            sample_obs = valid_obs[:min(3, len(valid_obs))]
            feats = self.extract_face_batch_features(
                [o["aligned_rgb"] for o in sample_obs],
                [o["landmarks_468"] for o in sample_obs],
                [o["iris_landmarks"] for o in sample_obs],
            )
            spatial_score = round(float(np.mean(feats["frame_spatial_probs"])), 3)

            analysis_frames_dir = os.path.join(output_dir, "frames", analysis_id if analysis_id else "latest")
            os.makedirs(analysis_frames_dir, exist_ok=True)
            rel_frame_dir = os.path.basename(analysis_frames_dir)
            for idx, obs in enumerate(sample_obs):
                fname = f"track_{track.track_id}_frame_{obs['frame_idx']}.jpg"
                fpath = os.path.join(analysis_frames_dir, fname)
                cv2.imwrite(fpath, cv2.cvtColor(obs["aligned_rgb"], cv2.COLOR_RGB2BGR))
                p_val = round(float(feats["frame_spatial_probs"][idx]), 3)
                preview_frames.append({
                    "frame": obs["frame_idx"],
                    "timestamp": obs["timestamp"],
                    "anomaly_score": p_val,
                    "is_suspicious": False,
                    "status": "Insufficient Evidence",
                    "frame_url": f"/results/frames/{rel_frame_dir}/{fname}",
                    "heatmap_url": None,
                    "track_id": track.track_id,
                })

        if track.valid_observations < TEMPORAL_WINDOW_SIZE:
            reason = (
                f"Track too short for temporal modeling ({track.valid_observations}/{TEMPORAL_WINDOW_SIZE} valid frames; "
                f"{track.low_quality_observations} low-quality frames excluded)."
            )
        else:
            reason = "Insufficient face quality or landmark reliability for confident evaluation."

        return {
            "track_id": track.track_id,
            "temporary_id": True,
            "status": "insufficient_evidence",
            "prediction": "INSUFFICIENT_EVIDENCE",
            "confidence": None,
            "prob_fake": None,
            "insufficient_reason": reason,
            "start_timestamp": round(float(track.start_timestamp), 3),
            "end_timestamp": round(float(track.last_timestamp), 3),
            "duration_seconds": round(float(max(0.0, track.last_timestamp - track.start_timestamp)), 3),
            "total_observations": track.total_observations,
            "valid_frames": track.valid_observations,
            "low_quality_frames": track.low_quality_observations,
            "end_reason": track.end_reason,
            "bbox_latest": list(track.bbox),
            "spatial": {"score": spatial_score},
            "temporal": {"score": None},
            "facial_behavior": None,
            "timeline": [],
            "heatmaps": [],
            "all_frames": preview_frames,
            "suspicious_frames": [],
        }

    def analyze_video(
        self,
        video_path: str,
        output_dir: str = str(RESULTS_DIR),
        progress_callback: Optional[Callable[[str, int], None]] = None,
        analysis_id: Optional[str] = None,
    ) -> Dict:
        start_time = time.time()
        os.makedirs(os.path.join(output_dir, "heatmaps"), exist_ok=True)

        def report(stage_name: str, pct: int):
            if progress_callback:
                progress_callback(stage_name, pct)

        report("extracting_frames", 10)
        metadata, scan_frames, uniform_20 = self._decode_scan_frames(video_path, max_scan_frames=80)
        if not scan_frames:
            raise ValueError("No frames could be extracted from video.")

        report("detecting_faces", 25)
        scene_detector = SceneCutDetector()
        tracker = ByteTrackFaceTracker(
            max_lost_frames=8,
            max_lost_seconds=1.25,
            live_buffer_size=None,
        )
        scene_cuts: List[Dict[str, Any]] = []
        max_concurrent_faces = 0

        for kf in scan_frames:
            rgb = kf["image_rgb"]
            f_idx = kf["frame_idx"]
            ts = kf["timestamp"]

            is_cut, cut_metrics = scene_detector.check(rgb)
            if is_cut:
                scene_cuts.append({
                    "frame": f_idx,
                    "timestamp": ts,
                    "mad": cut_metrics["mad"],
                    "hist_dist": cut_metrics["hist_dist"],
                })

            detections = self.fd.detect_all_faces(rgb)
            max_concurrent_faces = max(max_concurrent_faces, len(detections))
            step = tracker.update(detections, frame_idx=f_idx, timestamp=ts, is_scene_cut=is_cut)

            for tr, det in step["matched_pairs"]:
                aligned = self.fa.align_face(rgb, det["bbox"], det["landmarks_5pt"])
                is_valid = bool(det.get("is_valid_quality", True))
                tracker.record_sample(
                    tr,
                    {
                        "frame_idx": f_idx,
                        "timestamp": ts,
                        "bbox": det["bbox"],
                        "aligned_rgb": aligned,
                        "landmarks_468": det["all_landmarks_468"],
                        "iris_landmarks": det["iris_landmarks"],
                        "quality_score": det.get("quality_score", 0.0),
                        "is_valid": is_valid,
                    },
                    is_valid=is_valid,
                    timestamp=ts,
                )

            # Release raw full-resolution frame once aligned face crops are extracted
            kf["image_rgb"] = None

        all_tracks = tracker.finalize_all(reason="video_end")
        uniform_20_set = set(uniform_20)

        report("extracting_landmarks", 40)
        report("spatial_analysis", 55)
        report("temporal_analysis", 68)
        report("audio_analysis", 78)

        audio_res = self.ap.extract_audio(video_path)
        has_audio_flag = bool(audio_res["has_audio"])
        wav_t = torch.from_numpy(audio_res["waveform"]).unsqueeze(0).to(self.device)
        has_audio_t = torch.tensor([1 if has_audio_flag else 0], device=self.device)
        with self._inference_lock, torch.no_grad():
            feat_a = self.audio_model.extract_features(wav_t, has_audio_t)
            audio_logits = self.audio_model.classifier(feat_a)
            base_audio_score = float(torch.sigmoid(audio_logits).squeeze().item()) if has_audio_flag else 0.08

        report("lip_sync_analysis", 85)
        report("multimodal_fusion", 92)

        evaluated_candidates: List[Tuple[FaceTrack, List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]] = []
        insufficient_entries: List[Dict[str, Any]] = []

        # Separate tracks with enough valid quality frames from short/low-quality tracks
        eligible_tracks = [tr for tr in all_tracks if tr.valid_observations >= TEMPORAL_WINDOW_SIZE]
        multi_evaluated = len(eligible_tracks) > 1

        for tr in all_tracks:
            valid_obs = [o for o in tr.samples if o.get("is_valid")]
            if len(valid_obs) < TEMPORAL_WINDOW_SIZE:
                insufficient_entries.append(self._build_insufficient_track_entry(tr, output_dir, analysis_id))
                continue

            chosen_obs = self._select_track_observations(valid_obs, uniform_20_set)
            aligned_faces = [o["aligned_rgb"] for o in chosen_obs]
            landmark_seq = [o["landmarks_468"] for o in chosen_obs]
            iris_seq = [o["iris_landmarks"] for o in chosen_obs]
            timestamps = [o["timestamp"] for o in chosen_obs]

            feats = self.extract_face_batch_features(aligned_faces, landmark_seq, iris_seq)

            # In single-face videos, attribute video audio to that sole track;
            # in multi-face videos, score each track purely on its own visual/temporal stream
            # so audio from one speaker does not misattribute another face.
            use_audio_for_track = has_audio_flag and not multi_evaluated
            seq_scores = self.score_sequence(
                spatial_seq=feats["spatial_seq"],
                feat_f_matrix=feats["feat_f_matrix"],
                landmark_seq=landmark_seq,
                iris_seq=iris_seq,
                timestamps=timestamps,
                fps=metadata["fps"],
                duration=metadata.get("duration") if not multi_evaluated else max(0.1, timestamps[-1] - timestamps[0]),
                frame_spatial_probs=feats["frame_spatial_probs"],
                audio_emb=feat_a if use_audio_for_track else None,
                has_audio=use_audio_for_track,
                audio_duration=float(audio_res.get("duration", 0.0)),
                pixel_arr=feats.get("pixel_arr"),
            )
            evaluated_candidates.append((tr, chosen_obs, seq_scores, feats))

        report("explainability_gradcam", 96)

        # Select primary/summary track for backward-compatible top-level dashboard & PDF report
        primary_tuple = None
        if evaluated_candidates:
            fake_candidates = [c for c in evaluated_candidates if c[2]["prediction"] == "FAKE"]
            if fake_candidates:
                primary_tuple = max(fake_candidates, key=lambda c: c[2]["prob_fake"])
            else:
                primary_tuple = max(evaluated_candidates, key=lambda c: c[0].valid_observations)

        track_results: List[Dict[str, Any]] = []
        primary_result_entry: Optional[Dict[str, Any]] = None
        is_single_legacy = len(all_tracks) == 1 and primary_tuple is not None

        for tr, chosen_obs, seq_scores, feats in evaluated_candidates:
            is_primary = primary_tuple is not None and tr.track_id == primary_tuple[0].track_id
            entry = self._build_track_evidence(
                track=tr,
                chosen_obs=chosen_obs,
                seq_scores=seq_scores,
                faces_t=feats["faces_t"],
                spec_t=feats["spec_t"],
                output_dir=output_dir,
                analysis_id=analysis_id,
                use_legacy_filenames=(is_single_legacy and is_primary),
            )
            track_results.append(entry)
            if is_primary:
                primary_result_entry = entry

        track_results.extend(insufficient_entries)
        track_results.sort(key=lambda t: t["track_id"])

        total_time = round(time.time() - start_time, 2)
        report("completed", 100)

        multi_face_summary = {
            "total_tracks": len(track_results),
            "evaluated_tracks": len(evaluated_candidates),
            "insufficient_tracks": len(insufficient_entries),
            "max_concurrent_faces": max_concurrent_faces,
            "scene_cuts_count": len(scene_cuts),
            "primary_track_id": primary_result_entry["track_id"] if primary_result_entry else None,
            "temporary_ids_note": (
                "Track IDs are session-local temporary labels assigned by the tracker and may change "
                "after prolonged occlusion, frame exit, or scene cuts."
            ),
        }

        if primary_result_entry is not None and primary_tuple is not None:
            _, _, p_scores, _ = primary_tuple
            # Compute video-level audio/sync fields consistently even in multi-face mode
            if multi_evaluated:
                video_audio_score = base_audio_score
                if self.ensemble is not None and has_audio_flag and audio_res.get("duration", 0.0) >= 0.5:
                    aud_vec = feat_a.squeeze(0).detach().cpu().numpy()
                    video_audio_score = float(self.ensemble["audio_model"].predict_proba([aud_vec])[0, 1])
                elif not has_audio_flag:
                    video_audio_score = 0.04
                with self._inference_lock, torch.no_grad():
                    prim_feat_f = torch.mean(primary_tuple[3]["feat_f_matrix"], dim=0, keepdim=True)
                    _, _, sync_t = self.sync_model(prim_feat_f, feat_a, has_audio_t)
                    video_sync_score = float(sync_t.squeeze().item())
                    video_sync_status = self.sync_model.compute_sync_status(video_sync_score)
            else:
                video_audio_score = p_scores["audio_score"]
                video_sync_score = p_scores["sync_score"]
                video_sync_status = p_scores["sync_status"]

            return {
                "prediction": primary_result_entry["prediction"],
                "confidence": primary_result_entry["confidence"],
                "prob_fake": primary_result_entry["prob_fake"],
                "processing_time": total_time,
                "metadata": metadata,
                "spatial": primary_result_entry["spatial"],
                "temporal": primary_result_entry["temporal"],
                "audio": {
                    "score": round(float(video_audio_score), 3),
                    "has_audio": has_audio_flag,
                    "duration": audio_res["duration"],
                },
                "sync": {
                    "score": round(float(video_sync_score), 3),
                    "status": video_sync_status,
                },
                "facial_behavior": primary_result_entry["facial_behavior"],
                "timeline": primary_result_entry["timeline"],
                "heatmaps": primary_result_entry["heatmaps"],
                "all_frames": primary_result_entry["all_frames"],
                "suspicious_frames": primary_result_entry["suspicious_frames"],
                "tracks": track_results,
                "multi_face": multi_face_summary,
                "scene_cuts": scene_cuts,
            }

        # Zero evaluated tracks (no faces or all tracks too short / low quality):
        # Honestly return INSUFFICIENT_EVIDENCE instead of defaulting to REAL or FAKE.
        fallback_frames = []
        for t in track_results:
            fallback_frames.extend(t.get("all_frames", []))

        spatial_scores_valid = [t["spatial"]["score"] for t in track_results if t["spatial"]["score"] is not None]
        mean_spatial = round(float(np.mean(spatial_scores_valid)), 3) if spatial_scores_valid else 0.0

        return {
            "prediction": "INSUFFICIENT_EVIDENCE",
            "confidence": 0.0,
            "prob_fake": 0.0,
            "processing_time": total_time,
            "metadata": metadata,
            "spatial": {"score": mean_spatial},
            "temporal": {"score": 0.0},
            "audio": {
                "score": round(float(base_audio_score if has_audio_flag else 0.04), 3),
                "has_audio": has_audio_flag,
                "duration": audio_res["duration"],
            },
            "sync": {
                "score": 0.5,
                "status": "not_evaluated",
            },
            "facial_behavior": {
                "blink": 0.0,
                "gaze": 0.0,
                "lip": 0.0,
                "mean_ear": 0.0,
                "mean_mar": 0.0,
            },
            "timeline": [],
            "heatmaps": [],
            "all_frames": fallback_frames,
            "suspicious_frames": [],
            "tracks": track_results,
            "multi_face": multi_face_summary,
            "scene_cuts": scene_cuts,
        }

    def analyze_single_frame(
        self,
        image_rgb: np.ndarray,
        frame_id: str,
        output_dir: str = str(RESULTS_DIR),
    ) -> Dict[str, Any]:
        """Single-frame multi-face spatial-spectral + Grad-CAM inspection."""
        t0 = time.perf_counter()
        os.makedirs(os.path.join(output_dir, "frames", "single"), exist_ok=True)
        os.makedirs(os.path.join(output_dir, "heatmaps"), exist_ok=True)

        h, w = image_rgb.shape[:2]
        detections = self.fd.detect_all_faces(image_rgb)
        annotated = image_rgb.copy()
        face_entries: List[Dict[str, Any]] = []
        heatmaps: List[Dict[str, Any]] = []

        if detections:
            aligned_list = [self.fa.align_face(image_rgb, d["bbox"], d["landmarks_5pt"]) for d in detections]
            lm_list = [d["all_landmarks_468"] for d in detections]
            ir_list = [d["iris_landmarks"] for d in detections]
            feats = self.extract_face_batch_features(aligned_list, lm_list, ir_list)

            for idx, (det, aligned) in enumerate(zip(detections, aligned_list)):
                face_id = idx + 1
                sp_prob = float(feats["frame_spatial_probs"][idx])
                spec_vec = feats["spectral_arr"][idx]
                spec_energy = float(np.clip(np.mean(spec_vec[32:]) * 2.5, 0.02, 0.98))
                beh = feats["feat_f_matrix"][idx].detach().cpu().numpy()
                ear_v = float(beh[0]) if len(beh) > 0 else 0.0
                mar_v = float(beh[4]) if len(beh) > 4 else 0.0

                crop_name = f"sf_{frame_id}_face_{face_id}.jpg"
                crop_path = os.path.join(output_dir, "frames", "single", crop_name)
                cv2.imwrite(crop_path, cv2.cvtColor(aligned, cv2.COLOR_RGB2BGR))
                crop_url = f"/results/frames/single/{crop_name}"

                is_valid = bool(det.get("is_valid_quality", True))
                if not is_valid:
                    pred = "INSUFFICIENT_EVIDENCE"
                    conf = None
                    hm_url = None
                    reason = "Face crop failed minimum resolution, sharpness, or framing quality checks."
                    box_color = (245, 158, 11)
                else:
                    if self.ensemble is not None and "pixel_model" in self.ensemble and "pixel_arr" in feats:
                        spatial_emb = feats["spatial_seq"][idx].detach().cpu().numpy()
                        pix_vec = feats["pixel_arr"][idx]
                        pix_in = np.concatenate([spatial_emb[1792:1856], pix_vec, pix_vec, beh])
                        p_pix = float(self.ensemble["pixel_model"].predict_proba([pix_in])[0, 1])
                        p_frame = float(np.clip(0.75 * sp_prob + 0.25 * p_pix, 0.01, 0.99))
                    else:
                        p_frame = sp_prob

                    pred = "FAKE" if p_frame >= 0.50 else "REAL"
                    conf = round(p_frame if pred == "FAKE" else (1.0 - p_frame), 4)
                    reason = None
                    box_color = (244, 63, 94) if pred == "FAKE" else (16, 185, 129)

                    overlay = self.generate_gradcam_overlay(
                        aligned,
                        feats["faces_t"][idx:idx + 1],
                        feats["spec_t"][idx:idx + 1],
                    )
                    hm_name = f"sf_{frame_id}_hm_{face_id}.jpg"
                    hm_path = os.path.join(output_dir, "heatmaps", hm_name)
                    cv2.imwrite(hm_path, cv2.cvtColor(overlay, cv2.COLOR_RGB2BGR))
                    hm_url = f"/results/heatmaps/{hm_name}"
                    heatmaps.append({
                        "frame": face_id,
                        "timestamp": 0.0,
                        "anomaly_score": round(p_frame, 3),
                        "image_url": hm_url,
                        "track_id": face_id,
                    })

                x1, y1, x2, y2 = det["bbox"]
                cv2.rectangle(annotated, (x1, y1), (x2, y2), box_color, 2)
                cv2.putText(
                    annotated,
                    f"#{face_id} {pred}",
                    (x1, max(16, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    box_color,
                    2,
                )

                face_entries.append({
                    "face_id": face_id,
                    "bbox": [int(v) for v in det["bbox"]],
                    "prediction": pred,
                    "confidence": conf,
                    "spatial_score": round(sp_prob, 3),
                    "spectral_score": round(spec_energy, 3),
                    "ear": round(ear_v, 3),
                    "mar": round(mar_v, 3),
                    "crop_url": crop_url,
                    "heatmap_url": hm_url,
                    "insufficient_reason": reason,
                })

        ann_name = f"sf_{frame_id}_annotated.jpg"
        ann_path = os.path.join(output_dir, "frames", "single", ann_name)
        cv2.imwrite(ann_path, cv2.cvtColor(annotated, cv2.COLOR_RGB2BGR))

        valid_preds = [f["prediction"] for f in face_entries if f["prediction"] != "INSUFFICIENT_EVIDENCE"]
        if not valid_preds:
            overall_pred = "INSUFFICIENT_EVIDENCE"
        elif "FAKE" in valid_preds:
            overall_pred = "FAKE"
        else:
            overall_pred = "REAL"

        return {
            "frame_id": frame_id,
            "num_faces_detected": len(face_entries),
            "resolution": f"{w}x{h}",
            "processing_time_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "prediction": overall_pred,
            "temporal_note": "Single-frame analysis evaluates spatial, spectral, and pixel evidence only; Bi-LSTM temporal modeling requires multi-frame video or live feed.",
            "annotated_image_url": f"/results/frames/single/{ann_name}",
            "faces": face_entries,
            "heatmaps": heatmaps,
        }
