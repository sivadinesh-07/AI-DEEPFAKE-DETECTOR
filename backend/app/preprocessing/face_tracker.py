"""
Multi-Face ByteTrack-Compatible Tracker & Scene-Cut Detector.
Maintains session-local temporary track IDs with constant-velocity Kalman motion prediction,
two-stage high/low-confidence association, brief-occlusion persistence, track expiration,
and hard temporal resets on detected scene cuts.
"""

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple
import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment


def compute_iou(box_a: Tuple[int, int, int, int], box_b: Tuple[int, int, int, int]) -> float:
    """Computes Intersection over Union between two (x1, y1, x2, y2) boxes."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b

    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)

    iw = max(0, ix2 - ix1)
    ih = max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0

    area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1, (bx2 - bx1) * (by2 - by1))
    return float(inter / (area_a + area_b - inter))


def compute_center_distance_norm(
    box_a: Tuple[int, int, int, int],
    box_b: Tuple[int, int, int, int],
) -> float:
    """Center distance normalized by the mean diagonal of both boxes."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    acx, acy = (ax1 + ax2) * 0.5, (ay1 + ay2) * 0.5
    bcx, bcy = (bx1 + bx2) * 0.5, (by1 + by2) * 0.5

    diag_a = max(1.0, float(np.hypot(ax2 - ax1, ay2 - ay1)))
    diag_b = max(1.0, float(np.hypot(bx2 - bx1, by2 - by1)))
    mean_diag = 0.5 * (diag_a + diag_b)
    return float(np.hypot(acx - bcx, acy - bcy) / mean_diag)


class SceneCutDetector:
    """
    Lightweight scene-cut detector using downsampled HSV color histograms
    and luminance frame differences (~1ms per frame).
    """

    def __init__(
        self,
        mad_threshold: float = 0.24,
        hist_threshold: float = 0.35,
        extreme_mad_threshold: float = 0.38,
        extreme_hist_threshold: float = 0.55,
    ):
        self.mad_threshold = mad_threshold
        self.hist_threshold = hist_threshold
        self.extreme_mad_threshold = extreme_mad_threshold
        self.extreme_hist_threshold = extreme_hist_threshold
        self._prev_small: Optional[np.ndarray] = None
        self._prev_hist: Optional[np.ndarray] = None

    def reset(self) -> None:
        self._prev_small = None
        self._prev_hist = None

    def check(self, image_rgb: np.ndarray) -> Tuple[bool, Dict[str, float]]:
        """
        Compares current RGB frame against previous frame.
        Returns (is_scene_cut, metrics_dict).
        """
        small = cv2.resize(image_rgb, (64, 64), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
        cv2.normalize(hist, hist, alpha=1.0, norm_type=cv2.NORM_L1)

        if self._prev_small is None or self._prev_hist is None:
            self._prev_small = small
            self._prev_hist = hist
            return False, {"mad": 0.0, "hist_dist": 0.0}

        mad = float(np.mean(np.abs(small.astype(np.float32) - self._prev_small.astype(np.float32))) / 255.0)
        hist_dist = float(cv2.compareHist(self._prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))

        self._prev_small = small
        self._prev_hist = hist

        is_cut = (
            (mad >= self.mad_threshold and hist_dist >= self.hist_threshold)
            or mad >= self.extreme_mad_threshold
            or hist_dist >= self.extreme_hist_threshold
        )
        return is_cut, {"mad": round(mad, 4), "hist_dist": round(hist_dist, 4)}


class _KalmanBoxPredictor:
    """Constant-velocity 8-state Kalman filter over (cx, cy, aspect, height)."""

    def __init__(self, bbox: Tuple[int, int, int, int]):
        cx, cy, ar, h = self._to_state(bbox)
        self.state = np.array([cx, cy, ar, h, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
        self.P = np.eye(8, dtype=np.float32) * 10.0
        self.P[4:, 4:] *= 100.0
        self.Q_base = np.diag([1.0, 1.0, 0.01, 1.0, 2.0, 2.0, 0.01, 2.0]).astype(np.float32)
        self.R = np.diag([4.0, 4.0, 0.05, 4.0]).astype(np.float32)
        self.H = np.zeros((4, 8), dtype=np.float32)
        self.H[:4, :4] = np.eye(4, dtype=np.float32)

    @staticmethod
    def _to_state(bbox: Tuple[int, int, int, int]) -> Tuple[float, float, float, float]:
        x1, y1, x2, y2 = bbox
        w = max(1.0, float(x2 - x1))
        h = max(1.0, float(y2 - y1))
        cx = x1 + 0.5 * w
        cy = y1 + 0.5 * h
        ar = w / h
        return cx, cy, ar, h

    def predict(self, steps: float = 1.0) -> Tuple[int, int, int, int]:
        dt = float(np.clip(steps, 0.25, 3.0))
        F = np.eye(8, dtype=np.float32)
        F[0, 4] = dt
        F[1, 5] = dt
        F[2, 6] = dt
        F[3, 7] = dt

        self.state = F @ self.state
        # Dampen velocity slightly to avoid runaway drift during occlusion
        self.state[4:] *= 0.85
        self.state[2] = max(0.3, float(self.state[2]))
        self.state[3] = max(16.0, float(self.state[3]))

        self.P = F @ self.P @ F.T + self.Q_base * dt
        return self.current_bbox()

    def update(self, bbox: Tuple[int, int, int, int]) -> None:
        z = np.array(self._to_state(bbox), dtype=np.float32)
        y = z - self.H @ self.state
        S = self.H @ self.P @ self.H.T + self.R
        K = self.P @ self.H.T @ np.linalg.inv(S)
        self.state = self.state + K @ y
        self.state[2] = max(0.3, float(self.state[2]))
        self.state[3] = max(16.0, float(self.state[3]))
        I = np.eye(8, dtype=np.float32)
        self.P = (I - K @ self.H) @ self.P

    def current_bbox(self) -> Tuple[int, int, int, int]:
        cx, cy, ar, h = self.state[:4]
        w = max(8.0, float(ar * h))
        h = max(8.0, float(h))
        x1 = int(round(cx - 0.5 * w))
        y1 = int(round(cy - 0.5 * h))
        x2 = int(round(cx + 0.5 * w))
        y2 = int(round(cy + 0.5 * h))
        return (x1, y1, x2, y2)


@dataclass
class FaceTrack:
    """Isolated per-face track state and temporal sample buffer."""

    track_id: int
    start_timestamp: float
    last_timestamp: float
    bbox: Tuple[int, int, int, int]
    kalman: _KalmanBoxPredictor
    status: str = "tracked"  # tracked, lost, expired
    lost_frames: int = 0
    total_observations: int = 0
    valid_observations: int = 0
    low_quality_observations: int = 0
    latest_confidence: float = 0.0
    latest_quality: float = 0.0
    is_valid_latest: bool = False
    end_reason: Optional[str] = None
    # Sliding buffer (used in live streaming when max_buffer is set) or unbounded list (for offline video)
    samples: Deque[Dict[str, Any]] = field(default_factory=deque)
    last_valid_timestamp: Optional[float] = None
    last_feature_timestamp: Optional[float] = None
    # Latest live inference outputs for this track
    latest_result: Optional[Dict[str, Any]] = None
    last_evidence_timestamp: float = -1e9
    suspicious_events: List[Dict[str, Any]] = field(default_factory=list)


class ByteTrackFaceTracker:
    """
    ByteTrack-compatible multi-face tracker.

    Assigns session-local integer track IDs (1, 2, ...).
    IDs are temporary labels only and are intentionally NOT preserved across
    prolonged occlusion, extended frame exit, or scene cuts.
    """

    def __init__(
        self,
        high_conf_thresh: float = 0.62,
        low_conf_thresh: float = 0.35,
        min_iou_thresh: float = 0.22,
        max_center_dist_norm: float = 0.85,
        max_lost_frames: int = 8,
        max_lost_seconds: float = 1.25,
        max_temporal_gap_seconds: float = 2.0,
        live_buffer_size: Optional[int] = None,
    ):
        self.high_conf_thresh = high_conf_thresh
        self.low_conf_thresh = low_conf_thresh
        self.min_iou_thresh = min_iou_thresh
        self.max_center_dist_norm = max_center_dist_norm
        self.max_lost_frames = max_lost_frames
        self.max_lost_seconds = max_lost_seconds
        self.max_temporal_gap_seconds = max_temporal_gap_seconds
        self.live_buffer_size = live_buffer_size

        self._next_track_id = 1
        self.active_tracks: List[FaceTrack] = []
        self.finished_tracks: List[FaceTrack] = []
        self._last_update_ts: Optional[float] = None

    def _new_track(self, det: Dict, frame_idx: int, timestamp: float) -> FaceTrack:
        tid = self._next_track_id
        self._next_track_id += 1
        buf: Deque[Dict[str, Any]] = deque(maxlen=self.live_buffer_size) if self.live_buffer_size else deque()
        track = FaceTrack(
            track_id=tid,
            start_timestamp=timestamp,
            last_timestamp=timestamp,
            bbox=det["bbox"],
            kalman=_KalmanBoxPredictor(det["bbox"]),
            status="tracked",
            total_observations=1,
            latest_confidence=float(det.get("confidence", 0.0)),
            latest_quality=float(det.get("quality_score", 0.0)),
            is_valid_latest=bool(det.get("is_valid_quality", False)),
            samples=buf,
        )
        return track

    def _associate(
        self,
        tracks: List[FaceTrack],
        detections: List[Dict],
        iou_thresh: float,
        allow_distance_fallback: bool = True,
    ) -> Tuple[List[Tuple[int, int]], List[int], List[int]]:
        """Optimal Hungarian matching using IoU + normalized center-distance gating."""
        if not tracks or not detections:
            return [], list(range(len(tracks))), list(range(len(detections)))

        cost = np.full((len(tracks), len(detections)), 1e6, dtype=np.float32)
        for ti, tr in enumerate(tracks):
            pred_box = tr.kalman.current_bbox()
            for di, det in enumerate(detections):
                det_box = det["bbox"]
                iou = compute_iou(pred_box, det_box)
                dist = compute_center_distance_norm(pred_box, det_box)
                if iou >= iou_thresh:
                    cost[ti, di] = 1.0 - iou + 0.15 * dist
                elif allow_distance_fallback and dist <= self.max_center_dist_norm:
                    # Smooth motion fallback when face moved quickly between sampled frames
                    cost[ti, di] = 0.85 + 0.35 * dist

        row_ind, col_ind = linear_sum_assignment(cost)
        matches: List[Tuple[int, int]] = []
        matched_tracks = set()
        matched_dets = set()

        for r, c in zip(row_ind, col_ind):
            if cost[r, c] < 1.5:
                matches.append((int(r), int(c)))
                matched_tracks.add(int(r))
                matched_dets.add(int(c))

        unmatched_tracks = [i for i in range(len(tracks)) if i not in matched_tracks]
        unmatched_dets = [i for i in range(len(detections)) if i not in matched_dets]
        return matches, unmatched_tracks, unmatched_dets

    def reset_for_scene_cut(self, timestamp: float, reason: str = "scene_cut") -> List[FaceTrack]:
        """
        Immediately expires all active/lost tracks at a scene cut so unrelated faces
        before and after the cut are never joined into a single temporal sequence.
        """
        expired: List[FaceTrack] = []
        for tr in self.active_tracks:
            tr.status = "expired"
            tr.end_reason = reason
            self.finished_tracks.append(tr)
            expired.append(tr)
        self.active_tracks = []
        self._last_update_ts = timestamp
        return expired

    def update(
        self,
        detections: List[Dict],
        frame_idx: int,
        timestamp: float,
        is_scene_cut: bool = False,
    ) -> Dict[str, Any]:
        """
        Updates tracker state for one frame and returns mapping metadata:
          {
            "matched_pairs": [(track, det), ...],
            "active_tracks": [...],
            "expired_tracks": [...],
            "scene_cut": bool,
          }
        """
        expired_this_step: List[FaceTrack] = []
        if is_scene_cut:
            expired_this_step.extend(self.reset_for_scene_cut(timestamp, reason="scene_cut"))

        dt = (timestamp - self._last_update_ts) if self._last_update_ts is not None else 0.04
        steps = max(0.5, dt / 0.125) if dt > 0 else 1.0
        self._last_update_ts = timestamp

        # 1. Predict Kalman motion for all currently active/lost tracks
        for tr in self.active_tracks:
            tr.kalman.predict(steps=steps)

        # 2. Split detections into high-quality / high-conf vs low-conf (ByteTrack two-stage)
        high_indices = {
            idx for idx, d in enumerate(detections)
            if float(d.get("confidence", 0.0)) >= self.high_conf_thresh and d.get("is_valid_quality", True)
        }
        high_dets = [detections[i] for i in range(len(detections)) if i in high_indices]
        low_dets = [
            detections[i] for i in range(len(detections))
            if i not in high_indices and float(detections[i].get("confidence", 0.0)) >= self.low_conf_thresh
        ]

        # Stage 1: Associate active + lost tracks with high-confidence detections
        matches_1, unmatched_tr_idx_1, unmatched_high_idx = self._associate(
            self.active_tracks, high_dets, iou_thresh=self.min_iou_thresh, allow_distance_fallback=True
        )

        matched_pairs: List[Tuple[FaceTrack, Dict]] = []
        updated_track_ids = set()

        for ti, di in matches_1:
            tr = self.active_tracks[ti]
            det = high_dets[di]
            self._apply_match(tr, det, timestamp)
            matched_pairs.append((tr, det))
            updated_track_ids.add(tr.track_id)

        # Stage 2: Associate remaining tracks (recently tracked or occluded) with low-conf detections
        rem_tracks = [self.active_tracks[i] for i in unmatched_tr_idx_1]
        matches_2, unmatched_tr_idx_2, _ = self._associate(
            rem_tracks, low_dets, iou_thresh=0.18, allow_distance_fallback=False
        )

        for rti, di in matches_2:
            tr = rem_tracks[rti]
            det = low_dets[di]
            self._apply_match(tr, det, timestamp)
            matched_pairs.append((tr, det))
            updated_track_ids.add(tr.track_id)

        # Mark remaining unmatched tracks as LOST or EXPIRE if prolonged occlusion / exit
        still_active: List[FaceTrack] = []
        for tr in self.active_tracks:
            if tr.track_id in updated_track_ids:
                still_active.append(tr)
                continue
            tr.status = "lost"
            tr.lost_frames += 1
            lost_duration = timestamp - tr.last_timestamp
            if tr.lost_frames > self.max_lost_frames or lost_duration > self.max_lost_seconds:
                tr.status = "expired"
                tr.end_reason = "lost_timeout"
                self.finished_tracks.append(tr)
                expired_this_step.append(tr)
            else:
                still_active.append(tr)

        # Spawn new tracks only from unmatched high-confidence valid detections
        for di in unmatched_high_idx:
            det = high_dets[di]
            tr = self._new_track(det, frame_idx, timestamp)
            still_active.append(tr)
            matched_pairs.append((tr, det))

        self.active_tracks = still_active
        return {
            "matched_pairs": matched_pairs,
            "active_tracks": list(self.active_tracks),
            "expired_tracks": expired_this_step,
            "scene_cut": is_scene_cut,
        }

    def _apply_match(self, track: FaceTrack, det: Dict, timestamp: float) -> None:
        # Guard against stale temporal gap in live streams: reset sequence buffer if gap > threshold
        if (
            self.live_buffer_size is not None
            and track.last_valid_timestamp is not None
            and (timestamp - track.last_valid_timestamp) > self.max_temporal_gap_seconds
        ):
            track.samples.clear()
            track.valid_observations = 0
            track.last_valid_timestamp = None
            track.last_feature_timestamp = None
            track.latest_result = None

        track.kalman.update(det["bbox"])
        track.bbox = det["bbox"]
        track.status = "tracked"
        track.lost_frames = 0
        track.last_timestamp = timestamp
        track.total_observations += 1
        track.latest_confidence = float(det.get("confidence", 0.0))
        track.latest_quality = float(det.get("quality_score", 0.0))
        track.is_valid_latest = bool(det.get("is_valid_quality", False))

    def record_sample(self, track: FaceTrack, sample: Dict[str, Any], is_valid: bool, timestamp: float) -> None:
        """Records a quality-checked sample into this track's isolated buffer only."""
        if is_valid:
            track.samples.append(sample)
            track.valid_observations += 1
            track.last_valid_timestamp = timestamp
        else:
            track.low_quality_observations += 1

    def finalize_all(self, reason: str = "stream_ended") -> List[FaceTrack]:
        """Moves all active/lost tracks into finished_tracks and returns all tracks."""
        for tr in self.active_tracks:
            tr.status = "expired"
            tr.end_reason = reason
            self.finished_tracks.append(tr)
        self.active_tracks = []
        return list(self.finished_tracks)
