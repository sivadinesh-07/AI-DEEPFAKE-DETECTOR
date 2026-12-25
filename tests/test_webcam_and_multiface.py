"""
Automated unit and API integration tests for:
  - ByteTrack multi-face tracker (track loss, brief occlusion, prolonged exit, scene-cut reset)
  - Webcam session lifecycle (Start, duplicate prevention, Stop, Restart, cleanup)
  - Temporal warm-up (no temporal score before 20 valid frames) & insufficient-evidence gating
  - Independent per-face temporal buffers and score attribution
  - Bounded frame queue behavior under load (dropping stale frames, out-of-order rejection)
  - Uploaded-video API compatibility (preserving existing response fields + additive track fields)

NOTE: Uses explicit test doubles cleanly isolated inside this test module; production
inference code uses trained checkpoints exclusively.
"""

import os
import sys
import time
import threading
import concurrent.futures
from pathlib import Path
import cv2
import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.app.preprocessing.face_tracker import ByteTrackFaceTracker, SceneCutDetector
from backend.app.services.inference_service import TEMPORAL_WINDOW_SIZE
from backend.app.services.webcam_service import WebcamSession, WebcamSessionManager
from backend.app.database.models import Base


def _make_jpeg(width: int = 320, height: int = 240, color=(20, 40, 80), marker_x: int = 40) -> bytes:
    img = np.full((height, width, 3), color, dtype=np.uint8)
    cv2.rectangle(img, (marker_x, 30), (marker_x + 80, 150), (220, 210, 200), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


class _FakeAligner:
    def align_face(self, image_rgb, bbox=None, landmarks=None):
        x1, y1, x2, y2 = bbox or (0, 0, 100, 100)
        x1 = max(0, x1)
        y1 = max(0, y1)
        x2 = min(image_rgb.shape[1], x2)
        y2 = min(image_rgb.shape[0], y2)
        crop = image_rgb[y1:y2, x1:x2]
        if crop.size == 0:
            crop = image_rgb
        return cv2.resize(crop, (224, 224))


class _FakeFaceDetector:
    """Deterministic test-double detector encoding synthetic face identity via pixel color/position."""

    def __init__(self, script_fn):
        self.script_fn = script_fn

    def detect_all_faces(self, image_rgb):
        return self.script_fn(image_rgb)


class _FakePipeline:
    """
    Test-double inference pipeline that scores tracks strictly from each track's OWN
    cropped pixel intensity (left/fake face bright blue -> FAKE, right/real face dark -> REAL).
    If frames from two different faces were ever mixed, score attribution would visibly corrupt.
    """

    def __init__(self, detector, processing_delay_sec: float = 0.0):
        self.fd = detector
        self.fa = _FakeAligner()
        self.processing_delay_sec = processing_delay_sec
        self.gradcam_calls = 0

    def extract_face_batch_features(self, aligned_faces, landmark_seq, iris_seq):
        if self.processing_delay_sec > 0:
            time.sleep(self.processing_delay_sec)

        embs = []
        probs = []
        beh = []
        for crop in aligned_faces:
            # Encode mean red channel directly in embedding[0] so buffer contamination is testable
            mean_r = float(np.mean(crop[:, :, 0])) / 255.0
            vec = torch.zeros(1856, dtype=torch.float32)
            vec[0] = mean_r
            embs.append(vec)
            probs.append(0.85 if mean_r > 0.60 else 0.15)
            beh.append(torch.full((16,), 0.25, dtype=torch.float32))

        return {
            "spatial_seq": torch.stack(embs, dim=0),
            "frame_spatial_probs": np.array(probs, dtype=np.float32),
            "feat_f_matrix": torch.stack(beh, dim=0),
            "faces_t": torch.zeros((len(aligned_faces), 3, 224, 224), dtype=torch.float32),
            "spec_t": torch.zeros((len(aligned_faces), 64), dtype=torch.float32),
        }

    def score_sequence(
        self,
        spatial_seq,
        feat_f_matrix,
        landmark_seq,
        iris_seq,
        timestamps,
        fps,
        duration=None,
        frame_spatial_probs=None,
        audio_emb=None,
        has_audio=False,
        audio_duration=0.0,
    ):
        assert len(timestamps) >= TEMPORAL_WINDOW_SIZE
        # Verify strict single-identity buffer homogeneity in test double
        vals = spatial_seq[:, 0].cpu().numpy()
        spread = float(np.max(vals) - np.min(vals))
        assert spread < 0.25, f"Mixed frames detected in one track buffer! spread={spread}, vals={vals}"

        mean_signal = float(np.mean(vals))
        is_fake = mean_signal > 0.60
        prob_fake = 0.88 if is_fake else 0.12
        return {
            "prediction": "FAKE" if is_fake else "REAL",
            "confidence": prob_fake if is_fake else (1.0 - prob_fake),
            "prob_fake": prob_fake,
            "spatial_score": round(prob_fake, 3),
            "temporal_score": round(prob_fake, 3),
            "audio_score": 0.04,
            "sync_score": 0.5,
            "sync_status": "consistent",
            "facial_behavior": {
                "blink": 0.2,
                "gaze": 0.2,
                "lip": 0.2,
                "mean_ear": 0.25,
                "mean_mar": 0.12,
            },
            "behavior_matrix": np.zeros((len(timestamps), 16), dtype=np.float32),
            "frame_anomalies": [prob_fake] * len(timestamps),
        }

    def generate_gradcam_overlay(self, aligned_rgb, face_t_1, spec_t_1):
        self.gradcam_calls += 1
        return aligned_rgb


def _det(bbox, conf=0.9, valid=True):
    return {
        "bbox": bbox,
        "area": (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]),
        "confidence": conf,
        "quality_score": 0.9 if valid else 0.25,
        "is_valid_quality": valid,
        "landmarks_5pt": np.array([[bbox[0] + 20, bbox[1] + 25], [bbox[0] + 60, bbox[1] + 25]], dtype=np.float32),
        "all_landmarks_468": np.zeros((468, 3), dtype=np.float32),
        "iris_landmarks": None,
    }


def test_tracker_occlusion_expiry_and_scene_cut():
    tracker = ByteTrackFaceTracker(max_lost_frames=3, max_lost_seconds=1.0, live_buffer_size=20)
    scene_detector = SceneCutDetector()

    # Initial frame with 2 faces
    frame1 = np.full((240, 320, 3), (30, 30, 30), dtype=np.uint8)
    cut1, _ = scene_detector.check(frame1)
    assert not cut1
    res1 = tracker.update([_det((20, 40, 100, 140)), _det((180, 40, 260, 140))], frame_idx=0, timestamp=0.0, is_scene_cut=cut1)
    ids_initial = sorted([tr.track_id for tr, _ in res1["matched_pairs"]])
    assert ids_initial == [1, 2]

    # Brief occlusion (2 frames) on face 1 using low-conf observation, then missing 1 frame
    res2 = tracker.update([_det((22, 41, 102, 141), conf=0.45, valid=False), _det((181, 40, 261, 140))], frame_idx=1, timestamp=0.1)
    assert sorted(tr.track_id for tr, _ in res2["matched_pairs"]) == [1, 2]
    res3 = tracker.update([_det((182, 40, 262, 140))], frame_idx=2, timestamp=0.2)
    assert [tr.track_id for tr, _ in res3["matched_pairs"]] == [2]
    assert len(tracker.active_tracks) == 2  # Track 1 is LOST, not expired yet

    # Face 1 returns cleanly -> keeps temporary ID 1
    res4 = tracker.update([_det((24, 42, 104, 142)), _det((182, 40, 262, 140))], frame_idx=3, timestamp=0.3)
    assert sorted(tr.track_id for tr, _ in res4["matched_pairs"]) == [1, 2]

    # Prolonged absence (> max_lost_frames=3) -> Track 1 expires; re-entry assigns NEW ID 3
    for k in range(4, 9):
        tracker.update([_det((182, 40, 262, 140))], frame_idx=k, timestamp=k * 0.1)
    assert [tr.track_id for tr in tracker.active_tracks] == [2]
    res_reenter = tracker.update([_det((24, 42, 104, 142)), _det((182, 40, 262, 140))], frame_idx=9, timestamp=0.9)
    assert sorted(tr.track_id for tr, _ in res_reenter["matched_pairs"]) == [2, 3]

    # Scene cut: completely different bright frame resets all active tracks
    frame_cut = np.full((240, 320, 3), (240, 220, 40), dtype=np.uint8)
    is_cut, _ = scene_detector.check(frame_cut)
    assert is_cut
    res_cut = tracker.update([_det((24, 42, 104, 142))], frame_idx=10, timestamp=1.0, is_scene_cut=is_cut)
    assert len(res_cut["expired_tracks"]) == 2  # Tracks 2 & 3 expired on scene cut
    assert [tr.track_id for tr, _ in res_cut["matched_pairs"]] == [4]  # Fresh post-cut track ID


def test_webcam_warmup_insufficient_evidence_and_independent_buffers(tmp_path):
    # Frame has two faces: left (bright red -> FAKE in _FakePipeline), right (dark -> REAL in _FakePipeline)
    def multi_face_script(rgb):
        return [
            _det((10, 30, 120, 180), conf=0.92, valid=True),
            _det((190, 30, 300, 180), conf=0.92, valid=True),
        ]

    img = np.zeros((240, 320, 3), dtype=np.uint8)
    img[:, :160] = (230, 20, 20)   # RGB bright red -> FAKE
    img[:, 160:] = (20, 20, 230)   # RGB dark red (blue) -> REAL
    bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    ok, enc = cv2.imencode(".jpg", bgr)
    assert ok
    jpeg_bytes = enc.tobytes()

    pipeline = _FakePipeline(_FakeFaceDetector(multi_face_script))
    session = WebcamSession("CAM-TEST1", pipeline=pipeline, output_dir=str(tmp_path))

    try:
        # Frames 1..19: temporal warm-up must withhold temporal_score and label INSUFFICIENT_EVIDENCE
        for idx in range(TEMPORAL_WINDOW_SIZE - 1):
            resp = session.submit_frame(frame_idx=idx, timestamp_ms=idx * 150.0, jpeg_bytes=jpeg_bytes)
            assert resp["state"] == "collecting_frames"
            assert len(resp["tracks"]) == 2
            for tr in resp["tracks"]:
                assert tr["temporal_score"] is None
                assert tr["prediction"] == "INSUFFICIENT_EVIDENCE"
                assert tr["window_progress"] == idx + 1

        # Frame 20: both independent tracks reach window size and classify accurately
        resp20 = session.submit_frame(frame_idx=19, timestamp_ms=19 * 150.0, jpeg_bytes=jpeg_bytes)
        assert resp20["state"] == "analyzing"
        by_box = {tuple(tr["bbox"]): tr for tr in resp20["tracks"]}
        left_track = by_box[(10, 30, 120, 180)]
        right_track = by_box[(190, 30, 300, 180)]
        assert left_track["prediction"] == "FAKE"
        assert left_track["temporal_score"] is not None
        assert right_track["prediction"] == "REAL"
        assert right_track["temporal_score"] is not None
        assert left_track["track_id"] != right_track["track_id"]
        assert len(resp20["evidence_events"]) >= 1
        assert resp20["evidence_events"][0]["track_id"] == left_track["track_id"]
    finally:
        session.stop()
        session.cleanup_files()


def test_webcam_short_session_finalizes_insufficient_and_bounded_queue_drops_stale(tmp_path):
    def single_face_script(rgb):
        return [_det((40, 30, 160, 180), conf=0.92, valid=True)]

    jpeg = _make_jpeg()
    slow_pipeline = _FakePipeline(_FakeFaceDetector(single_face_script), processing_delay_sec=0.12)
    session = WebcamSession("CAM-LOAD", pipeline=slow_pipeline, output_dir=str(tmp_path))

    try:
        # Send burst of 8 concurrent frames faster than 120ms worker -> bounded queue must drop stale ones
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futs = [
                pool.submit(session.submit_frame, idx, float((idx + 1) * 50), jpeg)
                for idx in range(8)
            ]
            results = [f.result(timeout=10) for f in futs]

        dropped_count = sum(1 for r in results if r.get("dropped"))
        assert dropped_count >= 1
        assert session.dropped_queue_frames >= 1

        # Out-of-order timestamp must be dropped cleanly
        stale_ts = session.submit_frame(frame_idx=99, timestamp_ms=100.0, jpeg_bytes=jpeg)
        assert stale_ts["dropped"] is True
        assert stale_ts["drop_reason"] == "out_of_order_timestamp"

        # Stop before 20 frames -> track finalized as INSUFFICIENT_EVIDENCE (never REAL/FAKE)
        final_state = session.stop()
        assert final_state["state"] == "stopped"
        assert len(final_state["finalized_tracks"]) == 1
        assert final_state["finalized_tracks"][0]["prediction"] == "INSUFFICIENT_EVIDENCE"
        assert final_state["finalized_tracks"][0]["temporal_score"] is None
    finally:
        session.stop()
        session.cleanup_files()


def test_webcam_api_routes_lifecycle_and_duplicate_prevention(tmp_path, monkeypatch):
    from backend.app.main import app
    from backend.app.utils import paths as path_utils
    from backend.app.services import webcam_service
    from backend.app.services import job_queue as jq_mod

    monkeypatch.setattr(webcam_service, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(path_utils, "RESULTS_DIR", tmp_path)

    fake_pipe = _FakePipeline(_FakeFaceDetector(lambda _: [_det((30, 30, 150, 180))]))
    jq = jq_mod.ForensicJobQueue()
    orig_pipeline = jq.pipeline
    jq.pipeline = fake_pipe
    monkeypatch.setattr(jq, "recover_orphaned_jobs", lambda: None)

    mgr = WebcamSessionManager()
    mgr.shutdown_all()
    mgr.set_pipeline_provider(lambda: fake_pipe)

    try:
        with TestClient(app) as client:
            r_start = client.post("/api/v1/webcam/sessions", json={})
            assert r_start.status_code == 200
            sid = r_start.json()["session_id"]
            assert r_start.json()["state"] == "ready"

            # Duplicate active session rejected with 409
            r_dup = client.post("/api/v1/webcam/sessions", json={})
            assert r_dup.status_code == 409

            # Send 1 frame via multipart /frame
            r_frame = client.post(
                f"/api/v1/webcam/sessions/{sid}/frame",
                data={"frame_idx": "0", "timestamp_ms": "100"},
                files={"frame": ("f.jpg", _make_jpeg(), "image/jpeg")},
            )
            assert r_frame.status_code == 200
            assert r_frame.json()["state"] == "collecting_frames"
            assert r_frame.json()["tracks"][0]["temporal_score"] is None

            # Send 2nd frame via low-overhead binary /frame-bin
            r_bin = client.post(
                f"/api/v1/webcam/sessions/{sid}/frame-bin?frame_idx=1&timestamp_ms=135",
                content=_make_jpeg(),
                headers={"Content-Type": "application/octet-stream"},
            )
            assert r_bin.status_code == 200
            assert r_bin.json()["accepted"] is True
            assert "tracking_fps" in r_bin.json()["metrics"]

            # Stop session
            r_stop = client.post(f"/api/v1/webcam/sessions/{sid}/stop")
            assert r_stop.status_code == 200
            assert r_stop.json()["state"] == "stopped"

            # Frame after stop fails with 409
            r_after = client.post(
                f"/api/v1/webcam/sessions/{sid}/frame",
                data={"frame_idx": "1", "timestamp_ms": "200"},
                files={"frame": ("f.jpg", _make_jpeg(), "image/jpeg")},
            )
            assert r_after.status_code == 409

            # Clean restart succeeds
            r_restart = client.post("/api/v1/webcam/sessions", json={})
            assert r_restart.status_code == 200
            sid2 = r_restart.json()["session_id"]
            assert sid2 != sid
            assert client.delete(f"/api/v1/webcam/sessions/{sid2}").status_code == 200
            assert client.delete(f"/api/v1/webcam/sessions/{sid}").status_code == 200
            assert client.get(f"/api/v1/webcam/sessions/{sid2}").status_code == 404
    finally:
        mgr.shutdown_all()
        mgr.set_pipeline_provider(None)
        jq.pipeline = orig_pipeline


def test_low_latency_call_mode_skips_redundant_spatial_between_intervals(tmp_path):
    """
    Verifies low_latency mode updates tracking on every frame (~33ms) while running
    neural spatial feature extraction only at the configured cadence (~0.14s).
    """
    extract_calls = 0

    class _CountingFakePipeline(_FakePipeline):
        def extract_face_batch_features(self, aligned_faces, landmark_seq, iris_seq):
            nonlocal extract_calls
            extract_calls += 1
            return super().extract_face_batch_features(aligned_faces, landmark_seq, iris_seq)

    img = np.zeros((240, 320, 3), dtype=np.uint8)
    img[:, :] = (20, 20, 230)
    ok, enc = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    assert ok
    jpeg_bytes = enc.tobytes()

    pipe = _CountingFakePipeline(_FakeFaceDetector(lambda _: [_det((30, 30, 150, 180))]))
    session = WebcamSession(
        "CAM-LOWLAT",
        pipeline=pipe,
        output_dir=str(tmp_path),
        latency_mode="low_latency",
        source_type="video_call",
        feature_interval_sec=0.14,
    )
    try:
        # 10 frames at 33ms spacing (0..297ms) -> feature extraction runs at t=0, t=165ms (~0.165s), t=297ms? Wait: 0, 165ms (2-3 times, NOT 10 times!)
        for idx in range(10):
            resp = session.submit_frame(frame_idx=idx, timestamp_ms=float(idx * 33.0), jpeg_bytes=jpeg_bytes)
            assert resp["accepted"] is True
            assert len(resp["tracks"]) == 1
        assert extract_calls == 2  # t=0.000s and t=0.165s (0.297 - 0.165 = 0.132 < 0.14)
        assert resp["metrics"]["processed_frames"] == 10
        assert resp["metrics"]["feature_frames"] == 2
        assert resp["metrics"]["source_type"] == "video_call"
        assert resp["metrics"]["latency_mode"] == "low_latency"
    finally:
        session.stop()
        session.cleanup_files()


def test_uploaded_video_api_compatibility_with_isolated_db(tmp_path, monkeypatch):
    """
    Verifies upload, status, result, timeline, heatmaps, report, and history routes
    preserve all legacy fields while exposing additive multi-face fields.
    """
    from backend.app.main import app
    from backend.app.database import database as db_mod
    from backend.app.api import routes_analysis, routes_reports
    from backend.app.services import job_queue as jq_mod

    test_db_path = tmp_path / "test_forensics.db"
    test_engine = create_engine(f"sqlite:///{test_db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def override_get_db():
        s = TestSession()
        try:
            yield s
        finally:
            s.close()

    uploads_dir = tmp_path / "uploads"
    results_dir = tmp_path / "results"
    reports_dir = tmp_path / "reports"
    uploads_dir.mkdir()
    results_dir.mkdir()
    reports_dir.mkdir()
    (results_dir / "heatmaps").mkdir()

    monkeypatch.setattr(db_mod, "SessionLocal", TestSession)
    monkeypatch.setattr(jq_mod, "SessionLocal", TestSession)
    monkeypatch.setattr(routes_analysis, "UPLOAD_DIR", str(uploads_dir))
    monkeypatch.setattr(jq_mod, "RESULTS_DIR", results_dir)
    monkeypatch.setattr(jq_mod, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(routes_reports, "REPORTS_DIR", reports_dir)

    class _StubUploadPipeline:
        def reload_checkpoints(self):
            pass

        def analyze_video(self, video_path, output_dir, progress_callback=None, analysis_id=None):
            if progress_callback:
                progress_callback("completed", 100)
            return {
                "prediction": "FAKE",
                "confidence": 0.91,
                "prob_fake": 0.91,
                "processing_time": 0.42,
                "metadata": {"width": 640, "height": 480, "fps": 25.0, "duration": 4.0},
                "spatial": {"score": 0.88},
                "temporal": {"score": 0.82},
                "audio": {"score": 0.04, "has_audio": False, "duration": 0.0},
                "sync": {"score": 0.5, "status": "consistent"},
                "facial_behavior": {"blink": 0.2, "gaze": 0.2, "lip": 0.2, "mean_ear": 0.25, "mean_mar": 0.1},
                "timeline": [{"frame": 0, "timestamp": 0.0, "anomaly_score": 0.88}],
                "heatmaps": [],
                "all_frames": [{"frame": 0, "timestamp": 0.0, "anomaly_score": 0.88, "is_suspicious": True, "status": "Suspicious", "frame_url": "/results/frames/x/f0.jpg"}],
                "suspicious_frames": [{"frame": 0, "timestamp": 0.0, "anomaly_score": 0.88, "is_suspicious": True, "status": "Suspicious", "frame_url": "/results/frames/x/f0.jpg"}],
                "tracks": [{
                    "track_id": 1,
                    "temporary_id": True,
                    "status": "evaluated",
                    "prediction": "FAKE",
                    "confidence": 0.91,
                    "prob_fake": 0.91,
                    "insufficient_reason": None,
                    "start_timestamp": 0.0,
                    "end_timestamp": 4.0,
                    "duration_seconds": 4.0,
                    "total_observations": 20,
                    "valid_frames": 20,
                    "low_quality_frames": 0,
                    "spatial": {"score": 0.88},
                    "temporal": {"score": 0.82},
                    "facial_behavior": {"blink": 0.2, "gaze": 0.2, "lip": 0.2, "mean_ear": 0.25, "mean_mar": 0.1},
                    "timeline": [{"frame": 0, "timestamp": 0.0, "anomaly_score": 0.88}],
                    "heatmaps": [],
                    "all_frames": [],
                    "suspicious_frames": [],
                }],
                "multi_face": {"total_tracks": 1, "evaluated_tracks": 1, "insufficient_tracks": 0, "max_concurrent_faces": 1, "scene_cuts_count": 0, "primary_track_id": 1, "temporary_ids_note": "temp"},
                "scene_cuts": [],
            }

    jq = jq_mod.ForensicJobQueue()
    orig_pipeline = jq.pipeline
    jq.pipeline = _StubUploadPipeline()
    monkeypatch.setattr(jq, "recover_orphaned_jobs", lambda: None)
    app.dependency_overrides[db_mod.get_db] = override_get_db

    try:
        sample_mp4 = Path(__file__).resolve().parents[1] / "dataset" / "UADFV" / "fake" / "0000_fake.mp4"
        video_bytes = sample_mp4.read_bytes() if sample_mp4.exists() else b"fake-mp4-bytes"

        with TestClient(app) as client:
            up = client.post(
                "/api/v1/analysis/upload",
                files={"file": ("compat_sample.mp4", video_bytes, "video/mp4")},
            )
            assert up.status_code == 200
            anl_id = up.json()["analysis_id"]

            for _ in range(30):
                st = client.get(f"/api/v1/analysis/{anl_id}").json()
                if st["status"] == "completed":
                    break
                time.sleep(0.1)

            res = client.get(f"/api/v1/analysis/{anl_id}/result").json()
            for required_key in [
                "analysis_id", "status", "filename", "prediction", "confidence",
                "processing_time", "metadata", "spatial", "temporal", "audio",
                "sync", "facial_behavior", "timeline", "heatmaps", "all_frames",
                "suspicious_frames", "report_url", "tracks", "multi_face", "scene_cuts",
            ]:
                assert required_key in res

            assert res["prediction"] == "FAKE"
            assert len(res["tracks"]) == 1
            assert client.get(f"/api/v1/analysis/{anl_id}/timeline").status_code == 200
            assert client.get(f"/api/v1/analysis/{anl_id}/heatmaps").status_code == 200
            rep = client.get(f"/api/v1/analysis/{anl_id}/report")
            assert rep.status_code == 200 and len(rep.content) > 500
            hist = client.get("/api/v1/history").json()
            assert any(item["id"] == anl_id for item in hist["items"])
    finally:
        app.dependency_overrides.clear()
        jq.pipeline = orig_pipeline
        test_engine.dispose()


def test_suspicious_frames_normalization_and_api_404_routes():
    from fastapi.testclient import TestClient
    import backend.app.services.job_queue as jq_mod
    from backend.app.main import app
    from backend.app.api.routes_analysis import _normalize_suspicious_frames

    legacy_frames = [
        {"frame": 0, "timestamp": 0.0, "anomaly_score": 0.31, "is_suspicious": False, "status": "Normal", "heatmap_url": None},
        {"frame": 12, "timestamp": 0.5, "anomaly_score": 0.34, "is_suspicious": False, "status": "Normal", "heatmap_url": "/results/heatmaps/h12.jpg"},
        {"frame": 24, "timestamp": 1.0, "anomaly_score": 0.33, "is_suspicious": False, "status": "Normal", "heatmap_url": "/results/heatmaps/h24.jpg"},
        {"frame": 36, "timestamp": 1.5, "anomaly_score": 0.32, "is_suspicious": False, "status": "Normal", "heatmap_url": "/results/heatmaps/h36.jpg"},
    ]
    all_fake, susp_fake = _normalize_suspicious_frames(legacy_frames, "FAKE")
    assert len(susp_fake) == 3
    assert all(f["is_suspicious"] is True and f["status"] == "Suspicious" for f in susp_fake)
    assert {f["frame"] for f in susp_fake} == {12, 24, 36}
    assert sum(1 for f in all_fake if f["is_suspicious"]) == 3

    _, susp_real = _normalize_suspicious_frames(legacy_frames, "REAL")
    assert susp_real == []

    # Health endpoint and API 404 safety (never swallowed by SPA fallback)
    jq = jq_mod.ForensicJobQueue()
    orig_pipeline = jq.pipeline
    jq.pipeline = object()
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/health").status_code == 200
            assert client.get("/api/v1/does-not-exist").status_code == 404
    finally:
        jq.pipeline = orig_pipeline
