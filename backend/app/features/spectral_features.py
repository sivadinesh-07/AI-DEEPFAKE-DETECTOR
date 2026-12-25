"""
Spectral FFT Analysis:
Extracts 2D Fast Fourier Transform (FFT) Azimuthal Power Spectrum features from face crops.
Deepfake generators (GANs, diffusion models) introduce unnatural high-frequency periodic grid artifacts.
"""

from functools import lru_cache
from typing import Tuple
import cv2
import numpy as np


@lru_cache(maxsize=8)
def _get_azimuthal_cache(h: int, w: int, num_bins: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Precomputes 2D Hanning window and radial bin masks for fast azimuthal pooling."""
    center_y, center_x = h // 2, w // 2
    y, x = np.indices((h, w))
    r = np.sqrt((x - center_x) ** 2 + (y - center_y) ** 2)

    max_radius = min(center_x, center_y)
    bin_edges = np.linspace(0, max_radius, num_bins + 1)

    bin_idx = np.full((h, w), -1, dtype=np.int32)
    for i in range(num_bins):
        bin_idx[(r >= bin_edges[i]) & (r < bin_edges[i + 1])] = i

    valid_mask = (bin_idx >= 0).ravel()
    valid_bins = bin_idx.ravel()[valid_mask]
    counts = np.bincount(valid_bins, minlength=num_bins).astype(np.float32)
    window = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    return window, valid_mask, valid_bins, counts


class SpectralAnalyzer:
    @staticmethod
    def azimuthal_average(image_2d: np.ndarray, num_bins: int = 64) -> np.ndarray:
        """
        Computes the radially averaged power spectrum profile (azimuthal average).
        """
        h, w = image_2d.shape
        _, valid_mask, valid_bins, counts = _get_azimuthal_cache(h, w, num_bins)
        sums = np.bincount(valid_bins, weights=image_2d.ravel()[valid_mask], minlength=num_bins)
        radial_profile = np.where(counts > 0, sums / np.maximum(counts, 1.0), 0.0).astype(np.float32)
        return radial_profile

    @classmethod
    def extract_spectral_features(cls, face_rgb: np.ndarray, num_bins: int = 64) -> np.ndarray:
        """
        Takes a 224x224 RGB face crop, applies 2D FFT with shifted DC component,
        and computes the log magnitude azimuthal average.
        Returns a 64-dimensional spectral vector.
        """
        gray = cv2.cvtColor(face_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0

        h, w = gray.shape
        window, valid_mask, valid_bins, counts = _get_azimuthal_cache(h, w, num_bins)
        windowed_gray = gray * window

        fft2 = np.fft.fft2(windowed_gray)
        fft_shift = np.fft.fftshift(fft2)
        log_magnitude = np.log1p(np.abs(fft_shift))

        sums = np.bincount(valid_bins, weights=log_magnitude.ravel()[valid_mask], minlength=num_bins)
        profile = np.where(counts > 0, sums / np.maximum(counts, 1.0), 0.0).astype(np.float32)

        norm = np.linalg.norm(profile)
        if norm > 1e-6:
            profile = profile / norm

        return profile.astype(np.float32)

    @classmethod
    def compute_spectral_anomaly(cls, profile: np.ndarray) -> float:
        """
        Computes high-frequency spectral artifact ratio.
        Deepfakes exhibit prominent high-frequency energy due to upsampling and GAN synthesis.
        """
        if len(profile) < 64:
            return 0.20
        high_freq = float(np.mean(profile[32:]))
        low_freq = float(np.mean(profile[:16])) + 1e-6
        ratio = high_freq / low_freq
        score = float(np.clip((ratio - 0.08) / 0.20, 0.08, 0.92))
        return round(score, 3)
