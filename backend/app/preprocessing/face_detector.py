"""
Face Detector: Robust face detection supporting multi-face resolution and 5-point alignment extraction.
Uses MediaPipe Face Landmarker with XNNPACK acceleration.
"""

import os
from typing import Dict, List, Optional, Tuple
import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from backend.app.utils.paths import FACE_LANDMARKER_MODEL_PATH


class FaceDetector:
    DEFAULT_MODEL_PATH = str(FACE_LANDMARKER_MODEL_PATH)
    MIN_FACE_SIZE_PX = 40
    MIN_INTER_OCULAR_PX = 12.0
    MIN_LAPLACIAN_SHARPNESS = 8.0
    MIN_QUALITY_SCORE = 0.42

    def __init__(
        self,
        model_path: Optional[str] = None,
        min_detection_confidence: float = 0.5,
        max_faces: int = 6,
    ):
        self.model_path = model_path or self.DEFAULT_MODEL_PATH
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(f"Face landmarker model not found at: {self.model_path}")

        self.max_faces = max_faces
        self.min_detection_confidence = min_detection_confidence
        base_options = python.BaseOptions(model_asset_path=self.model_path)
        options = vision.FaceLandmarkerOptions(
            base_options=base_options,
            output_face_blendshapes=False,
            output_facial_transformation_matrixes=False,
            num_faces=max_faces,
            min_face_detection_confidence=min_detection_confidence,
            min_face_presence_confidence=min(min_detection_confidence, 0.45),
        )
        self.detector = vision.FaceLandmarker.create_from_options(options)

    @classmethod
    def compute_face_quality(
        cls,
        image_rgb: np.ndarray,
        bbox: Tuple[int, int, int, int],
        landmarks_5pt: np.ndarray,
        all_landmarks: np.ndarray,
    ) -> Dict:
        """
        Computes objective face geometry and sharpness quality metrics for gating
        low-quality or heavily occluded crops out of temporal feature buffers.
        """
        h, w = image_rgb.shape[:2]
        x1, y1, x2, y2 = bbox
        bw = max(0, x2 - x1)
        bh = max(0, y2 - y1)
        min_side = min(bw, bh)

        # Inter-ocular pixel distance
        inter_ocular = float(np.linalg.norm(landmarks_5pt[1] - landmarks_5pt[0])) if len(landmarks_5pt) >= 2 else 0.0

        # Check how many landmarks lie cleanly inside frame bounds
        in_bounds = np.logical_and.reduce((
            all_landmarks[:, 0] >= 0,
            all_landmarks[:, 0] <= w,
            all_landmarks[:, 1] >= 0,
            all_landmarks[:, 1] <= h,
        ))
        in_bounds_ratio = float(np.mean(in_bounds)) if len(all_landmarks) > 0 else 0.0

        # Laplacian variance on face crop (focus / motion-blur check)
        crop = image_rgb[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        sharpness = 0.0
        if crop.size > 0 and crop.shape[0] >= 16 and crop.shape[1] >= 16:
            gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())

        size_score = min(1.0, min_side / 96.0)
        ocular_score = min(1.0, inter_ocular / 32.0)
        sharp_score = min(1.0, sharpness / 80.0)
        quality_score = float(np.clip(
            0.35 * size_score + 0.25 * ocular_score + 0.20 * sharp_score + 0.20 * in_bounds_ratio,
            0.0,
            1.0,
        ))

        is_valid = (
            min_side >= cls.MIN_FACE_SIZE_PX
            and inter_ocular >= cls.MIN_INTER_OCULAR_PX
            and sharpness >= cls.MIN_LAPLACIAN_SHARPNESS
            and in_bounds_ratio >= 0.70
            and quality_score >= cls.MIN_QUALITY_SCORE
        )

        # Synthetic confidence proxy scaled by quality for ByteTrack high/low gating
        conf = float(np.clip(0.45 + 0.50 * quality_score, 0.35, 0.98))

        return {
            "quality_score": round(quality_score, 3),
            "sharpness": round(sharpness, 2),
            "min_side_px": int(min_side),
            "inter_ocular_px": round(inter_ocular, 2),
            "in_bounds_ratio": round(in_bounds_ratio, 3),
            "is_valid_quality": bool(is_valid),
            "confidence": round(conf, 3),
        }

    def detect_all_faces(self, image_rgb: np.ndarray) -> List[Dict]:
        """
        Detects all supported faces (up to self.max_faces) in image_rgb.
        Returns a list sorted by bounding-box area descending.
        """
        if image_rgb is None or image_rgb.size == 0:
            return []

        h, w = image_rgb.shape[:2]
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(image_rgb))
        detection_result = self.detector.detect(mp_image)
        if not detection_result.face_landmarks:
            return []

        candidates: List[Dict] = []
        for face_idx, landmarks in enumerate(detection_result.face_landmarks):
            pts = np.array([[lm.x * w, lm.y * h, lm.z * w] for lm in landmarks], dtype=np.float32)
            x_coords = pts[:, 0]
            y_coords = pts[:, 1]

            x1 = max(0, int(np.min(x_coords)))
            y1 = max(0, int(np.min(y_coords)))
            x2 = min(w, int(np.max(x_coords)))
            y2 = min(h, int(np.max(y_coords)))

            if x2 <= x1 or y2 <= y1:
                continue

            area = (x2 - x1) * (y2 - y1)
            left_eye = pts[468][:2] if len(pts) > 468 else np.mean(pts[[33, 133], :2], axis=0)
            right_eye = pts[473][:2] if len(pts) > 473 else np.mean(pts[[362, 263], :2], axis=0)
            nose_tip = pts[4][:2]
            mouth_l = pts[61][:2]
            mouth_r = pts[291][:2]

            landmarks_5pt = np.array([left_eye, right_eye, nose_tip, mouth_l, mouth_r], dtype=np.float32)
            quality = self.compute_face_quality(image_rgb, (x1, y1, x2, y2), landmarks_5pt, pts[:468])

            candidates.append({
                "bbox": (x1, y1, x2, y2),
                "area": area,
                "confidence": quality["confidence"],
                "quality_score": quality["quality_score"],
                "sharpness": quality["sharpness"],
                "min_side_px": quality["min_side_px"],
                "in_bounds_ratio": quality["in_bounds_ratio"],
                "is_valid_quality": quality["is_valid_quality"],
                "landmarks_5pt": landmarks_5pt,
                "all_landmarks_468": pts[:468],
                "iris_landmarks": pts[468:478] if len(pts) >= 478 else None,
                "face_idx": face_idx,
            })

        candidates.sort(key=lambda c: c["area"], reverse=True)
        for c in candidates:
            c["num_faces_detected"] = len(candidates)
        return candidates

    def detect_primary_face(self, image_rgb: np.ndarray) -> Optional[Dict]:
        """
        Detects all faces in image_rgb, selects primary face (largest area),
        and returns the single primary detection dict (or None).
        Preserved for backward compatibility with existing single-face callers.
        """
        candidates = self.detect_all_faces(image_rgb)
        if not candidates:
            return None
        return candidates[0]
