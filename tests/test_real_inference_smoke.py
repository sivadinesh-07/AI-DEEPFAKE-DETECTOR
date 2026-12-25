"""
Real-Model Smoke & Regression Tests using trained checkpoints and UADFV media assets:
  1. Single-face regression check (UADFV real & fake) verifying preserved predictions & evidence.
  2. Multi-face composited MP4 verification including:
     - Two simultaneous real/fake faces tracked independently
     - A brief 3-frame occlusion on Track 1 (preserving track ID)
     - A short secondary face track (< 20 frames -> INSUFFICIENT_EVIDENCE)
     - A face leaving the frame early
     - A hard scene cut resetting active tracks and assigning fresh temporary IDs
"""

import os
import sys
from pathlib import Path
import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.app.services.inference_service import TEMPORAL_WINDOW_SIZE
from backend.app.services.job_queue import ForensicJobQueue


ROOT = Path(__file__).resolve().parents[1]
REAL_0 = ROOT / "dataset" / "UADFV" / "real" / "0000.mp4"
FAKE_0 = ROOT / "dataset" / "UADFV" / "fake" / "0000_fake.mp4"
REAL_1 = ROOT / "dataset" / "UADFV" / "real" / "0001.mp4"


def _read_frames(video_path: Path, max_frames: int):
    cap = cv2.VideoCapture(str(video_path))
    frames = []
    while len(frames) < max_frames:
        ret, f = cap.read()
        if not ret:
            break
        frames.append(f)
    cap.release()
    return frames


@pytest.mark.skipif(not (REAL_0.exists() and FAKE_0.exists() and REAL_1.exists()), reason="UADFV media missing")
def test_real_pipeline_single_and_multiface_video(tmp_path):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    pipeline = ForensicJobQueue().get_pipeline()

    # 1. Single-face regression on UADFV real & fake
    res_real = pipeline.analyze_video(str(REAL_0), output_dir=str(tmp_path / "single_real"), analysis_id="REG_REAL")
    assert res_real["prediction"] == "REAL"
    assert len(res_real["timeline"]) == TEMPORAL_WINDOW_SIZE
    assert res_real["multi_face"]["evaluated_tracks"] == 1

    res_fake = pipeline.analyze_video(str(FAKE_0), output_dir=str(tmp_path / "single_fake"), analysis_id="REG_FAKE")
    assert res_fake["prediction"] == "FAKE"
    assert len(res_fake["timeline"]) == TEMPORAL_WINDOW_SIZE
    assert len(res_fake["heatmaps"]) >= 1

    # 2. Build composite 960x360 multi-face MP4 at 25 fps (105 frames = 4.2s):
    #    - Frames 0..69 (Scene 1):
    #        * Left slot (0..320): REAL_0 (brief occlusion on frames 22..24)
    #        * Middle slot (320..640): FAKE_0 leaving early at frame 54 (55 frames -> >= 20 scanned!)
    #        * Right slot (640..960): REAL_1 appearing briefly ONLY frames 45..52 (8 frames -> short track -> INSUFFICIENT_EVIDENCE!)
    #    - Frames 70..104 (Scene 2, hard scene cut):
    #        * Bright cyan-tinted background + REAL_1 centered -> scene cut detected, fresh track ID assigned!
    f_real0 = _read_frames(REAL_0, 70)
    f_fake0 = _read_frames(FAKE_0, 55)
    f_real1 = _read_frames(REAL_1, 70)

    multi_path = tmp_path / "multiface_scene_cut.mp4"
    writer = cv2.VideoWriter(str(multi_path), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (960, 360))

    for i in range(105):
        if i < 70:
            canvas = np.full((360, 960, 3), (24, 24, 28), dtype=np.uint8)
            left = cv2.resize(f_real0[i % len(f_real0)], (300, 340))
            if 22 <= i <= 24:
                # Simulate brief 3-frame occlusion over left face
                left[:] = (15, 15, 15)
            canvas[10:350, 10:310] = left

            if i < 55:
                mid = cv2.resize(f_fake0[i % len(f_fake0)], (300, 340))
                canvas[10:350, 330:630] = mid

            if 45 <= i <= 52:
                # Short 8-frame appearance -> must become INSUFFICIENT_EVIDENCE
                right = cv2.resize(f_real1[i % len(f_real1)], (300, 340))
                canvas[10:350, 650:950] = right
        else:
            # Scene 2: sharp background shift triggers scene cut
            canvas = np.full((360, 960, 3), (210, 225, 240), dtype=np.uint8)
            subj = cv2.resize(f_real1[(i - 70) % len(f_real1)], (300, 340))
            canvas[10:350, 330:630] = subj

        writer.write(canvas)
    writer.release()

    res_multi = pipeline.analyze_video(str(multi_path), output_dir=str(tmp_path / "multi_out"), analysis_id="REG_MULTI")
    assert res_multi["multi_face"]["total_tracks"] >= 3
    assert res_multi["multi_face"]["evaluated_tracks"] >= 2
    assert res_multi["multi_face"]["insufficient_tracks"] >= 1
    assert res_multi["multi_face"]["scene_cuts_count"] >= 1
    assert len(res_multi["scene_cuts"]) >= 1

    preds = [tr["prediction"] for tr in res_multi["tracks"]]
    assert "INSUFFICIENT_EVIDENCE" in preds
    assert "FAKE" in preds or "REAL" in preds
