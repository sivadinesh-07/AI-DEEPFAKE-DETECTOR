"""
Pixel & Chrominance Boundary Residual Extractor.
Computes SRM-style high-pass noise statistics, YCbCr chrominance ratios, and
central-face vs outer-contour discrepancies on aligned 224x224 RGB crops.
Runs in < 1ms per face on CPU and pairs orthogonally with CNN + 2D-FFT features.
"""

import cv2
import numpy as np
from typing import List


_SRM_LAPLACIAN = np.array(
    [[0.0, -1.0, 0.0], [-1.0, 4.0, -1.0], [0.0, -1.0, 0.0]],
    dtype=np.float32,
) / 4.0

_SRM_5X5 = np.array(
    [
        [-1.0, 2.0, -2.0, 2.0, -1.0],
        [2.0, -6.0, 8.0, -6.0, 2.0],
        [-2.0, 8.0, -12.0, 8.0, -2.0],
        [2.0, -6.0, 8.0, -6.0, 2.0],
        [-1.0, 2.0, -2.0, 2.0, -1.0],
    ],
    dtype=np.float32,
) / 12.0

# Precompute inner-face vs outer-contour boolean masks for standard 224x224 aligned crops
_INNER_MASK = np.zeros((224, 224), dtype=bool)
_INNER_MASK[52:176, 52:172] = True
_OUTER_MASK = ~_INNER_MASK


class PixelForensicAnalyzer:
    FEATURE_DIM = 46

    @classmethod
    def extract_pixel_features(cls, face_rgb: np.ndarray) -> np.ndarray:
        """
        Extracts a 46-dimensional forensic pixel/chrominance noise vector from a
        224x224 uint8 RGB face crop.
        """
        if face_rgb is None or face_rgb.size == 0:
            return np.zeros(cls.FEATURE_DIM, dtype=np.float32)

        if face_rgb.shape[:2] != (224, 224):
            face_rgb = cv2.resize(face_rgb, (224, 224), interpolation=cv2.INTER_AREA)

        rgb_f = face_rgb.astype(np.float32) / 255.0
        ycrcb_f = cv2.cvtColor(face_rgb, cv2.COLOR_RGB2YCrCb).astype(np.float32) / 255.0

        feats: List[float] = []
        # 2 color spaces x 3 channels x 7 statistics = 42 dims
        for img in (rgb_f, ycrcb_f):
            for c in range(3):
                ch = img[:, :, c]
                r1 = cv2.filter2D(ch, -1, _SRM_LAPLACIAN)
                r2 = cv2.filter2D(ch, -1, _SRM_5X5)
                in_std = float(np.std(r1[_INNER_MASK]))
                out_std = float(np.std(r1[_OUTER_MASK]))
                in_abs = float(np.mean(np.abs(r2[_INNER_MASK])))
                out_abs = float(np.mean(np.abs(r2[_OUTER_MASK])))
                feats.extend([
                    in_std,
                    out_std,
                    in_std - out_std,
                    in_std / (out_std + 1e-5),
                    in_abs,
                    out_abs,
                    in_abs / (out_abs + 1e-5),
                ])

        # Edge gradient magnitude inner-vs-outer (4 dims)
        gray = cv2.cvtColor(face_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        gmag = np.sqrt(gx * gx + gy * gy)
        feats.extend([
            float(np.mean(gmag[_INNER_MASK])),
            float(np.std(gmag[_INNER_MASK])),
            float(np.mean(gmag[_OUTER_MASK])),
            float(np.std(gmag[_OUTER_MASK])),
        ])

        arr = np.array(feats, dtype=np.float32)
        return np.nan_to_num(arr, nan=0.0, posinf=10.0, neginf=-10.0)
