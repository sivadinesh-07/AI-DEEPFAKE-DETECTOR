"""
Real-Time Webcam Forensic Streaming Service.
Manages bounded-queue webcam analysis sessions, per-track temporal buffers,
scene-cut resets, Grad-CAM suspicious evidence snapshots, and session lifecycle cleanup.
"""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import os
import shutil
import threading
import time
import uuid
from typing import Any, Callable, Deque, Dict, List, Optional
import cv2
import numpy as np
import torch

from backend.app.preprocessing.face_tracker import ByteTrackFaceTracker, FaceTrack, SceneCutDetector
from backend.app.services.inference_service import ForensicInferencePipeline, TEMPORAL_WINDOW_SIZE
from backend.app.utils.paths import RESULTS_DIR


class DuplicateSessionError(Exception):
    """Raised when starting a live webcam session while another session is already active."""


class SessionNotFoundError(Exception):
    """Raised when referencing a non-existent webcam session ID."""


class SessionInactiveError(Exception):
    """Raised when submitting frames to a stopped or errored session."""


@dataclass
class _QueuedFrame:
    frame_idx: int
    timestamp_ms: float
    jpeg_bytes: bytes
    enqueued_perf: float
    done_event: threading.Event = field(default_factory=threading.Event)
    dropped: bool = False
    drop_reason: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class WebcamSession:
    """
    Bounded-queue live forensic session with a dedicated worker thread.
    Reuses the shared ForensicInferencePipeline without duplicating model weights.
    """

    MAX_QUEUE_SIZE = 2
    EVIDENCE_COOLDOWN_SEC = 2.0
    SUSPICIOUS_FRAME_THRESHOLD = 0.55
    LOW_LATENCY_FEATURE_INTERVAL_SEC = 0.14

    def __init__(
        self,
        session_id: str,
        pipeline: Any,
        output_dir: str = str(RESULTS_DIR),
        max_faces: int = 6,
        latency_mode: str = "low_latency",
        source_type: str = "webcam",
        feature_interval_sec: float = LOW_LATENCY_FEATURE_INTERVAL_SEC,
    ):
        self.session_id = session_id
        self.pipeline = pipeline
        self.output_dir = output_dir
        self.max_faces = max_faces
        self.latency_mode = latency_mode if latency_mode in ("low_latency", "full") else "low_latency"
        self.source_type = source_type
        self.feature_interval_sec = max(0.0, float(feature_interval_sec))

        self.evidence_dir = os.path.join(self.output_dir, "webcam", self.session_id)
        os.makedirs(self.evidence_dir, exist_ok=True)

        self.state: str = "ready"  # ready, collecting_frames, analyzing, stopped, error
        self.error_message: Optional[str] = None
        self.created_at_wall: float = time.time()
        self.created_perf: float = time.perf_counter()
        self.first_frame_ts_ms: Optional[float] = None
        self.last_submitted_ts_ms: Optional[float] = None

        self._cond = threading.Condition()
        self._queue: Deque[_QueuedFrame] = deque()
        self._stop_requested: bool = False

        # Per-session tracker and scene detector
        self.scene_detector = SceneCutDetector()
        self.tracker = ByteTrackFaceTracker(
            max_lost_frames=8,
            max_lost_seconds=1.5,
            max_temporal_gap_seconds=2.5,
            live_buffer_size=TEMPORAL_WINDOW_SIZE,
        )

        # Metrics & evidence logs (bounded)
        self.processed_frames: int = 0
        self.feature_frames: int = 0
        self.dropped_frames: int = 0
        self.dropped_queue_frames: int = 0
        self.dropped_timestamp_frames: int = 0
        self.last_backend_latency_ms: Optional[float] = None
        self.last_inference_ms: Optional[float] = None
        self.last_detector_ms: Optional[float] = None
        self.last_resolution: Optional[str] = None
        self._completed_perf: Deque[float] = deque(maxlen=20)
        self._feature_perf: Deque[float] = deque(maxlen=15)

        self.scene_cuts: Deque[Dict[str, Any]] = deque(maxlen=30)
        self.evidence_events: Deque[Dict[str, Any]] = deque(maxlen=40)
        self.finalized_tracks: Deque[Dict[str, Any]] = deque(maxlen=50)
        self._latest_snapshot: Optional[Dict[str, Any]] = None
        self._evidence_lock = threading.Lock()
        self._evidence_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"Evidence-{self.session_id}")
        self._pending_evidence = 0

        self._worker = threading.Thread(
            target=self._worker_loop,
            daemon=True,
            name=f"WebcamWorker-{self.session_id}",
        )
        self._worker.start()

    @staticmethod
    def _compute_fps_from_window(stamps: Deque[float]) -> Optional[float]:
        if len(stamps) < 2:
            return None
        dt = stamps[-1] - stamps[0]
        if dt <= 0.05:
            return None
        return round(float((len(stamps) - 1) / dt), 2)

    def _compute_processing_fps(self) -> Optional[float]:
        return self._compute_fps_from_window(self._completed_perf)

    def _compute_feature_fps(self) -> Optional[float]:
        return self._compute_fps_from_window(self._feature_perf)

    def _format_active_track(self, tr: FaceTrack) -> Dict[str, Any]:
        valid_count = min(len(tr.samples), TEMPORAL_WINDOW_SIZE)
        is_ready = len(tr.samples) >= TEMPORAL_WINDOW_SIZE
        latest_res = tr.latest_result or {}

        if is_ready and latest_res:
            prediction = latest_res["prediction"]
            confidence = latest_res["confidence"]
            prob_fake = latest_res["prob_fake"]
            spatial_score = latest_res["spatial_score"]
            temporal_score = latest_res["temporal_score"]
            facial_behavior = latest_res["facial_behavior"]
            status_label = "analyzing"
            insufficient_reason = None
        else:
            # Never emit a temporal score or REAL/FAKE verdict before the temporal window fills
            latest_sample = tr.samples[-1] if tr.samples else None
            spatial_score = round(float(latest_sample["spatial_prob"]), 3) if latest_sample else None
            temporal_score = None
            prediction = "INSUFFICIENT_EVIDENCE"
            confidence = None
            prob_fake = None
            facial_behavior = None
            if not tr.is_valid_latest and len(tr.samples) == 0:
                status_label = "low_quality"
                insufficient_reason = "Face crop too small, blurry, or clipped; waiting for clear frames."
            else:
                status_label = "collecting_frames"
                insufficient_reason = f"Collecting frames ({valid_count}/{TEMPORAL_WINDOW_SIZE}) for temporal model."

        return {
            "track_id": tr.track_id,
            "temporary_id": True,
            "tracker_state": tr.status,
            "status": status_label,
            "bbox": list(tr.bbox),
            "prediction": prediction,
            "confidence": confidence,
            "prob_fake": prob_fake,
            "spatial_score": spatial_score,
            "spatial_preliminary": bool(not is_ready and spatial_score is not None),
            "temporal_score": temporal_score,
            "facial_behavior": facial_behavior,
            "window_progress": valid_count,
            "window_target": TEMPORAL_WINDOW_SIZE,
            "valid_frames": tr.valid_observations,
            "low_quality_frames": tr.low_quality_observations,
            "quality_score": round(float(tr.latest_quality), 3),
            "start_timestamp": round(float(tr.start_timestamp), 3),
            "last_timestamp": round(float(tr.last_timestamp), 3),
            "insufficient_reason": insufficient_reason,
            "suspicious_timestamps": [e["timestamp"] for e in tr.suspicious_events],
        }

    def _finalize_track_summary(self, tr: FaceTrack) -> Dict[str, Any]:
        is_ready = tr.valid_observations >= TEMPORAL_WINDOW_SIZE and tr.latest_result is not None
        if is_ready:
            res = tr.latest_result
            return {
                "track_id": tr.track_id,
                "temporary_id": True,
                "status": "evaluated",
                "prediction": res["prediction"],
                "confidence": res["confidence"],
                "prob_fake": res["prob_fake"],
                "spatial_score": res["spatial_score"],
                "temporal_score": res["temporal_score"],
                "valid_frames": tr.valid_observations,
                "low_quality_frames": tr.low_quality_observations,
                "start_timestamp": round(float(tr.start_timestamp), 3),
                "last_timestamp": round(float(tr.last_timestamp), 3),
                "end_reason": tr.end_reason,
                "insufficient_reason": None,
                "suspicious_timestamps": [e["timestamp"] for e in tr.suspicious_events],
            }

        latest_sample = tr.samples[-1] if tr.samples else None
        sp_score = round(float(latest_sample["spatial_prob"]), 3) if latest_sample else None
        return {
            "track_id": tr.track_id,
            "temporary_id": True,
            "status": "insufficient_evidence",
            "prediction": "INSUFFICIENT_EVIDENCE",
            "confidence": None,
            "prob_fake": None,
            "spatial_score": sp_score,
            "temporal_score": None,
            "valid_frames": tr.valid_observations,
            "low_quality_frames": tr.low_quality_observations,
            "start_timestamp": round(float(tr.start_timestamp), 3),
            "last_timestamp": round(float(tr.last_timestamp), 3),
            "end_reason": tr.end_reason,
            "insufficient_reason": (
                f"Insufficient evidence ({tr.valid_observations}/{TEMPORAL_WINDOW_SIZE} valid frames; "
                f"{tr.low_quality_observations} low-quality frames)."
            ),
            "suspicious_timestamps": [],
        }

    def _build_metrics(self, elapsed_sec: float) -> Dict[str, Any]:
        tracking_fps = self._compute_processing_fps()
        return {
            "processing_fps": tracking_fps,
            "tracking_fps": tracking_fps,
            "feature_fps": self._compute_feature_fps(),
            "backend_latency_ms": self.last_backend_latency_ms,
            "inference_ms": self.last_inference_ms,
            "detector_ms": self.last_detector_ms,
            "processed_frames": self.processed_frames,
            "feature_frames": self.feature_frames,
            "dropped_frames": self.dropped_frames,
            "dropped_queue_frames": self.dropped_queue_frames,
            "dropped_timestamp_frames": self.dropped_timestamp_frames,
            "elapsed_seconds": round(max(0.0, elapsed_sec), 3),
            "resolution": self.last_resolution,
            "latency_mode": self.latency_mode,
            "source_type": self.source_type,
        }

    def submit_frame(
        self,
        frame_idx: int,
        timestamp_ms: float,
        jpeg_bytes: bytes,
        wait_timeout: float = 15.0,
    ) -> Dict[str, Any]:
        """Enqueues a live frame into the bounded queue and awaits its outcome."""
        with self._cond:
            if self._stop_requested or self.state in ("stopped", "error"):
                raise SessionInactiveError(f"Session {self.session_id} is {self.state}.")

            if self.last_submitted_ts_ms is not None and timestamp_ms <= self.last_submitted_ts_ms:
                self.dropped_frames += 1
                self.dropped_timestamp_frames += 1
                elapsed = self._elapsed_from(timestamp_ms)
                return {
                    "session_id": self.session_id,
                    "state": self.state,
                    "accepted": False,
                    "dropped": True,
                    "drop_reason": "out_of_order_timestamp",
                    "frame_idx": frame_idx,
                    "timestamp_ms": timestamp_ms,
                    "elapsed_seconds": round(elapsed, 3),
                    "tracks": self.get_state().get("tracks", []),
                    "evidence_events": list(self.evidence_events),
                    "scene_cuts": list(self.scene_cuts),
                    "metrics": self._build_metrics(elapsed),
                }

            self.last_submitted_ts_ms = timestamp_ms
            if self.first_frame_ts_ms is None:
                self.first_frame_ts_ms = timestamp_ms

            # Drop oldest queued unstarted frame if bounded queue is full
            while len(self._queue) >= self.MAX_QUEUE_SIZE:
                evicted = self._queue.popleft()
                evicted.dropped = True
                evicted.drop_reason = "stale_frame_dropped"
                self.dropped_frames += 1
                self.dropped_queue_frames += 1
                evicted.done_event.set()

            item = _QueuedFrame(
                frame_idx=frame_idx,
                timestamp_ms=timestamp_ms,
                jpeg_bytes=jpeg_bytes,
                enqueued_perf=time.perf_counter(),
            )
            self._queue.append(item)
            self._cond.notify_all()

        finished = item.done_event.wait(timeout=wait_timeout)
        if not finished:
            with self._cond:
                self.dropped_frames += 1
                self.dropped_queue_frames += 1
            elapsed = self._elapsed_from(timestamp_ms)
            return {
                "session_id": self.session_id,
                "state": self.state,
                "accepted": False,
                "dropped": True,
                "drop_reason": "processing_timeout",
                "frame_idx": frame_idx,
                "timestamp_ms": timestamp_ms,
                "elapsed_seconds": round(elapsed, 3),
                "tracks": self.get_state().get("tracks", []),
                "evidence_events": list(self.evidence_events),
                "scene_cuts": list(self.scene_cuts),
                "metrics": self._build_metrics(elapsed),
            }

        if item.dropped:
            elapsed = self._elapsed_from(timestamp_ms)
            snapshot = self._latest_snapshot or {}
            return {
                "session_id": self.session_id,
                "state": self.state,
                "accepted": False,
                "dropped": True,
                "drop_reason": item.drop_reason or "stale_frame_dropped",
                "frame_idx": frame_idx,
                "timestamp_ms": timestamp_ms,
                "elapsed_seconds": round(elapsed, 3),
                "tracks": snapshot.get("tracks", []),
                "evidence_events": list(self.evidence_events),
                "scene_cuts": list(self.scene_cuts),
                "metrics": self._build_metrics(elapsed),
            }

        if item.error:
            raise RuntimeError(item.error)

        return item.result or self.get_state()

    def _worker_loop(self) -> None:
        while True:
            item: Optional[_QueuedFrame] = None
            with self._cond:
                while not self._queue and not self._stop_requested:
                    self._cond.wait(timeout=0.5)
                if self._stop_requested:
                    while self._queue:
                        evicted = self._queue.popleft()
                        evicted.dropped = True
                        evicted.drop_reason = "session_stopped"
                        evicted.done_event.set()
                    break

                # Always prefer the newest queued frame; evict older queued unstarted frames
                while len(self._queue) > 1:
                    stale = self._queue.popleft()
                    stale.dropped = True
                    stale.drop_reason = "stale_frame_dropped"
                    self.dropped_frames += 1
                    self.dropped_queue_frames += 1
                    stale.done_event.set()

                if self._queue:
                    item = self._queue.popleft()

            if item is None:
                continue

            try:
                res = self._process_single_frame(item)
                item.result = res
            except Exception as exc:
                self.state = "error"
                self.error_message = str(exc)
                item.error = str(exc)
            finally:
                item.done_event.set()

    def _elapsed_from(self, timestamp_ms: float) -> float:
        base_ts = self.first_frame_ts_ms if self.first_frame_ts_ms is not None else timestamp_ms
        return max(0.0, (timestamp_ms - base_ts) / 1000.0)

    def _process_single_frame(self, item: _QueuedFrame) -> Dict[str, Any]:
        work_start = time.perf_counter()
        elapsed_sec = self._elapsed_from(item.timestamp_ms)

        np_buf = np.frombuffer(item.jpeg_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(np_buf, cv2.IMREAD_COLOR)
        if bgr is None or bgr.size == 0:
            raise ValueError("Failed to decode webcam JPEG frame.")

        h, w = bgr.shape[:2]
        self.last_resolution = f"{w}x{h}"
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

        # 1. Scene-cut check & face detection
        is_cut, cut_metrics = self.scene_detector.check(rgb)
        if is_cut:
            self.scene_cuts.append({
                "frame": item.frame_idx,
                "timestamp": round(elapsed_sec, 3),
                "mad": cut_metrics["mad"],
                "hist_dist": cut_metrics["hist_dist"],
            })

        det_t0 = time.perf_counter()
        detections = self.pipeline.fd.detect_all_faces(rgb)
        self.last_detector_ms = round((time.perf_counter() - det_t0) * 1000.0, 2)

        step = self.tracker.update(
            detections,
            frame_idx=item.frame_idx,
            timestamp=elapsed_sec,
            is_scene_cut=is_cut,
        )

        for exp_tr in step["expired_tracks"]:
            self.finalized_tracks.append(self._finalize_track_summary(exp_tr))
            exp_tr.samples.clear()

        # 2. Align matched faces and extract spatial-spectral + biometric features on due tracks
        # In "low_latency" mode, tracks update bounding boxes on every frame (~25ms) while
        # neural feature extraction runs at the temporal sampling interval (default ~7 Hz).
        valid_pairs = []
        due_tracks = set()
        for tr, det in step["matched_pairs"]:
            is_valid = bool(det.get("is_valid_quality", True))
            if not is_valid:
                self.tracker.record_sample(tr, {}, is_valid=False, timestamp=elapsed_sec)
                continue

            should_extract = (
                self.latency_mode == "full"
                or tr.last_feature_timestamp is None
                or (elapsed_sec - tr.last_feature_timestamp + 1e-6) >= self.feature_interval_sec
            )
            if not should_extract:
                continue

            aligned = self.pipeline.fa.align_face(rgb, det["bbox"], det["landmarks_5pt"])
            valid_pairs.append((tr, det, aligned))
            due_tracks.add(tr.track_id)

        if valid_pairs:
            feats = self.pipeline.extract_face_batch_features(
                [p[2] for p in valid_pairs],
                [p[1]["all_landmarks_468"] for p in valid_pairs],
                [p[1]["iris_landmarks"] for p in valid_pairs],
            )
            spatial_seq_batch = feats["spatial_seq"].detach().cpu()
            feat_f_batch = feats["feat_f_matrix"].detach().cpu()
            faces_t_batch = feats["faces_t"].detach().cpu()
            spec_t_batch = feats["spec_t"].detach().cpu()
            sp_probs = feats["frame_spatial_probs"]
            pixel_batch = feats.get("pixel_arr")

            self.feature_frames += 1
            self._feature_perf.append(time.perf_counter())

            for idx, (tr, det, aligned) in enumerate(valid_pairs):
                tr.last_feature_timestamp = elapsed_sec
                sample_entry = {
                    "frame_idx": item.frame_idx,
                    "timestamp": elapsed_sec,
                    "bbox": det["bbox"],
                    "aligned_rgb": aligned,
                    "landmarks_468": det["all_landmarks_468"],
                    "iris_landmarks": det["iris_landmarks"],
                    "spatial_emb": spatial_seq_batch[idx],
                    "feat_f": feat_f_batch[idx],
                    "face_t": faces_t_batch[idx:idx + 1],
                    "spec_t": spec_t_batch[idx:idx + 1],
                    "pixel_feat": pixel_batch[idx] if pixel_batch is not None else None,
                    "spatial_prob": float(sp_probs[idx]),
                    "quality_score": det.get("quality_score", 0.0),
                    "is_valid": True,
                }
                self.tracker.record_sample(tr, sample_entry, is_valid=True, timestamp=elapsed_sec)

        # 3. Independently run temporal+ensemble inference for tracks with updated 20-frame windows
        fps_est = self._compute_feature_fps() or self._compute_processing_fps() or 6.0
        any_analyzing = False

        for tr in self.tracker.active_tracks:
            if len(tr.samples) < TEMPORAL_WINDOW_SIZE:
                continue

            any_analyzing = True
            # Skip re-scoring Bi-LSTM/ensemble on intermediate box-only tracking frames
            if tr.latest_result is not None and tr.track_id not in due_tracks:
                continue

            buf_list = list(tr.samples)
            spatial_seq = torch.stack([s["spatial_emb"] for s in buf_list], dim=0)
            feat_f_matrix = torch.stack([s["feat_f"] for s in buf_list], dim=0)
            landmark_seq = [s["landmarks_468"] for s in buf_list]
            iris_seq = [s["iris_landmarks"] for s in buf_list]
            timestamps = [s["timestamp"] for s in buf_list]
            sp_prob_arr = np.array([s["spatial_prob"] for s in buf_list], dtype=np.float32)
            pix_samples = [s.get("pixel_feat") for s in buf_list]
            pixel_arr = np.stack(pix_samples, axis=0) if all(p is not None for p in pix_samples) else None

            seq_scores = self.pipeline.score_sequence(
                spatial_seq=spatial_seq,
                feat_f_matrix=feat_f_matrix,
                landmark_seq=landmark_seq,
                iris_seq=iris_seq,
                timestamps=timestamps,
                fps=fps_est,
                duration=max(0.1, timestamps[-1] - timestamps[0]),
                frame_spatial_probs=sp_prob_arr,
                audio_emb=None,
                has_audio=False,
                audio_duration=0.0,
                **({"pixel_arr": pixel_arr} if pixel_arr is not None else {}),
            )

            latest_anom = float(seq_scores["frame_anomalies"][-1])
            tr.latest_result = {
                "prediction": seq_scores["prediction"],
                "confidence": seq_scores["confidence"],
                "prob_fake": seq_scores["prob_fake"],
                "spatial_score": seq_scores["spatial_score"],
                "temporal_score": seq_scores["temporal_score"],
                "facial_behavior": seq_scores["facial_behavior"],
                "latest_frame_anomaly": round(latest_anom, 3),
            }

            # Capture crop immediately and offload Grad-CAM overlay generation so live stream never stalls
            should_capture_evidence = (
                seq_scores["prediction"] == "FAKE" or latest_anom >= self.SUSPICIOUS_FRAME_THRESHOLD
            ) and ((elapsed_sec - tr.last_evidence_timestamp) >= self.EVIDENCE_COOLDOWN_SEC)

            if should_capture_evidence:
                tr.last_evidence_timestamp = elapsed_sec
                latest_s = buf_list[-1]
                crop_name = f"track_{tr.track_id}_frame_{item.frame_idx}.jpg"
                crop_path = os.path.join(self.evidence_dir, crop_name)
                cv2.imwrite(crop_path, cv2.cvtColor(latest_s["aligned_rgb"], cv2.COLOR_RGB2BGR))

                hm_name = f"track_{tr.track_id}_heatmap_{item.frame_idx}.jpg"
                hm_path = os.path.join(self.evidence_dir, hm_name)
                hm_url = f"/results/webcam/{self.session_id}/{hm_name}"

                ev = {
                    "track_id": tr.track_id,
                    "frame": item.frame_idx,
                    "timestamp": round(elapsed_sec, 3),
                    "anomaly_score": round(latest_anom, 3),
                    "prediction": seq_scores["prediction"],
                    "confidence": seq_scores["confidence"],
                    "frame_url": f"/results/webcam/{self.session_id}/{crop_name}",
                    "heatmap_url": None,
                }
                with self._evidence_lock:
                    self.evidence_events.append(ev)
                    tr.suspicious_events.append(ev)
                    if len(tr.suspicious_events) > 20:
                        tr.suspicious_events.pop(0)

                self._schedule_async_gradcam(
                    ev=ev,
                    aligned_rgb=latest_s["aligned_rgb"].copy(),
                    face_t=latest_s["face_t"].clone(),
                    spec_t=latest_s["spec_t"].clone(),
                    hm_path=hm_path,
                    hm_url=hm_url,
                )

        done_perf = time.perf_counter()
        self.processed_frames += 1
        self._completed_perf.append(done_perf)
        self.last_backend_latency_ms = round((done_perf - item.enqueued_perf) * 1000.0, 2)
        self.last_inference_ms = round((done_perf - work_start) * 1000.0, 2)
        with self._cond:
            if not self._stop_requested:
                self.state = "analyzing" if any_analyzing else "collecting_frames"

        active_formatted = [
            self._format_active_track(tr)
            for tr in self.tracker.active_tracks
            if tr.status == "tracked"
        ]

        with self._evidence_lock:
            ev_snapshot = [dict(e) for e in self.evidence_events]

        snapshot = {
            "session_id": self.session_id,
            "state": self.state,
            "accepted": True,
            "dropped": False,
            "drop_reason": None,
            "frame_idx": item.frame_idx,
            "timestamp_ms": item.timestamp_ms,
            "elapsed_seconds": round(elapsed_sec, 3),
            "scene_cut": is_cut,
            "tracks": active_formatted,
            "finalized_tracks": list(self.finalized_tracks),
            "evidence_events": ev_snapshot,
            "scene_cuts": list(self.scene_cuts),
            "metrics": self._build_metrics(elapsed_sec),
        }
        self._latest_snapshot = snapshot
        return snapshot

    def _schedule_async_gradcam(
        self,
        ev: Dict[str, Any],
        aligned_rgb: np.ndarray,
        face_t: torch.Tensor,
        spec_t: torch.Tensor,
        hm_path: str,
        hm_url: str,
    ) -> None:
        with self._evidence_lock:
            if self._stop_requested or self._pending_evidence >= 2:
                return
            self._pending_evidence += 1

        def _worker():
            try:
                overlay = self.pipeline.generate_gradcam_overlay(aligned_rgb, face_t, spec_t)
                cv2.imwrite(hm_path, cv2.cvtColor(overlay, cv2.COLOR_RGB2BGR))
                with self._evidence_lock:
                    ev["heatmap_url"] = hm_url
            except Exception:
                pass
            finally:
                with self._evidence_lock:
                    self._pending_evidence = max(0, self._pending_evidence - 1)

        try:
            self._evidence_executor.submit(_worker)
        except RuntimeError:
            with self._evidence_lock:
                self._pending_evidence = max(0, self._pending_evidence - 1)

    def get_state(self) -> Dict[str, Any]:
        elapsed = 0.0
        if self.first_frame_ts_ms is not None and self.last_submitted_ts_ms is not None:
            elapsed = self._elapsed_from(self.last_submitted_ts_ms)
        with self._evidence_lock:
            ev_snapshot = [dict(e) for e in self.evidence_events]
        return {
            "session_id": self.session_id,
            "state": self.state,
            "error_message": self.error_message,
            "elapsed_seconds": round(elapsed, 3),
            "temporal_window": TEMPORAL_WINDOW_SIZE,
            "max_faces": self.max_faces,
            "latency_mode": self.latency_mode,
            "source_type": self.source_type,
            "tracks": [self._format_active_track(tr) for tr in self.tracker.active_tracks],
            "finalized_tracks": list(self.finalized_tracks),
            "evidence_events": ev_snapshot,
            "scene_cuts": list(self.scene_cuts),
            "metrics": self._build_metrics(elapsed),
        }

    def stop(self) -> Dict[str, Any]:
        with self._cond:
            if not self._stop_requested:
                self._stop_requested = True
                if self.state != "error":
                    self.state = "stopped"
                while self._queue:
                    evicted = self._queue.popleft()
                    evicted.dropped = True
                    evicted.drop_reason = "session_stopped"
                    evicted.done_event.set()
                self._cond.notify_all()

        if self._worker.is_alive() and threading.current_thread() is not self._worker:
            self._worker.join(timeout=5.0)

        try:
            self._evidence_executor.shutdown(wait=True, cancel_futures=False)
        except Exception:
            pass

        with self._cond:
            if self.state != "error":
                self.state = "stopped"

        # Finalize any still-active tracks cleanly
        for tr in list(self.tracker.active_tracks):
            tr.end_reason = tr.end_reason or "session_stopped"
            self.finalized_tracks.append(self._finalize_track_summary(tr))
            tr.samples.clear()
        self.tracker.active_tracks = []
        return self.get_state()

    def cleanup_files(self) -> None:
        if os.path.exists(self.evidence_dir):
            shutil.rmtree(self.evidence_dir, ignore_errors=True)


class WebcamSessionManager:
    """Singleton registry managing live webcam sessions and preventing duplicates."""

    _instance = None
    _singleton_lock = threading.Lock()

    def __new__(cls):
        with cls._singleton_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self._lock = threading.RLock()
        self._sessions: Dict[str, WebcamSession] = {}
        self._active_session_id: Optional[str] = None
        self._pipeline_provider: Optional[Callable[[], Any]] = None

    def set_pipeline_provider(self, provider: Callable[[], Any]) -> None:
        """Allows tests to inject a custom/mock pipeline provider cleanly."""
        with self._lock:
            self._pipeline_provider = provider

    def _get_pipeline(self) -> Any:
        if self._pipeline_provider is not None:
            return self._pipeline_provider()
        from backend.app.services.job_queue import ForensicJobQueue
        return ForensicJobQueue().get_pipeline()

    def create_session(
        self,
        force_replace: bool = False,
        max_faces: int = 6,
        latency_mode: str = "low_latency",
        source_type: str = "webcam",
    ) -> WebcamSession:
        with self._lock:
            if self._active_session_id and self._active_session_id in self._sessions:
                existing = self._sessions[self._active_session_id]
                if existing.state not in ("stopped", "error"):
                    if not force_replace:
                        raise DuplicateSessionError(
                            f"Webcam session '{existing.session_id}' is already active (state={existing.state})."
                        )
                    existing.stop()

            session_id = f"CAM-{uuid.uuid4().hex[:8].upper()}"
            pipeline = self._get_pipeline()
            session = WebcamSession(
                session_id=session_id,
                pipeline=pipeline,
                output_dir=str(RESULTS_DIR),
                max_faces=max_faces,
                latency_mode=latency_mode,
                source_type=source_type,
            )
            self._sessions[session_id] = session
            self._active_session_id = session_id
            return session

    def get_session(self, session_id: str) -> WebcamSession:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Webcam session '{session_id}' not found.")
            return session

    def stop_session(self, session_id: str) -> Dict[str, Any]:
        session = self.get_session(session_id)
        summary = session.stop()
        with self._lock:
            if self._active_session_id == session_id:
                self._active_session_id = None
        return summary

    def delete_session(self, session_id: str) -> None:
        session = self.get_session(session_id)
        session.stop()
        session.cleanup_files()
        with self._lock:
            self._sessions.pop(session_id, None)
            if self._active_session_id == session_id:
                self._active_session_id = None

    def shutdown_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._active_session_id = None
        for s in sessions:
            try:
                s.stop()
            except Exception:
                pass
