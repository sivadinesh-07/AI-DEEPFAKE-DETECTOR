import React, { useState } from 'react';
import { ChevronLeft, ChevronRight, Sliders, Layers, Eye } from 'lucide-react';
import type { HeatmapItem } from '../types/analysis';
import { resolveMediaUrl } from '../services/api';

interface HeatmapViewerProps {
  heatmaps: HeatmapItem[];
}

export const HeatmapViewer: React.FC<HeatmapViewerProps> = ({ heatmaps }) => {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [opacity, setOpacity] = useState(0.75);

  if (!heatmaps || heatmaps.length === 0) {
    return (
      <div className="glass-panel rounded-2xl p-8 text-center text-zinc-400 text-sm">
        <Eye className="w-7 h-7 mx-auto mb-2 text-zinc-600" />
        <p>No anomalous frames detected for Grad-CAM explainability generation.</p>
      </div>
    );
  }

  const current = heatmaps[currentIndex] || heatmaps[0];

  return (
    <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold text-white flex items-center space-x-2 font-heading">
            <Layers className="w-4 h-4 text-sky-400" />
            <span>Grad-CAM Spatial Saliency</span>
          </h3>
          <p className="text-xs text-zinc-400 mt-0.5">
            Convolutional activation maps highlighting blending seams &amp; facial manipulation zones
          </p>
        </div>

        <div className="flex items-center space-x-3 bg-black/40 px-3.5 py-2 rounded-xl border border-white/[0.08] font-mono text-xs">
          <Sliders className="w-3.5 h-3.5 text-sky-400" />
          <span className="text-zinc-400">Alpha:</span>
          <input
            type="range"
            min="0"
            max="1"
            step="0.05"
            value={opacity}
            onChange={(e) => setOpacity(parseFloat(e.target.value))}
            className="w-24 accent-sky-400 cursor-pointer"
          />
          <span className="font-semibold text-zinc-200 w-8">{Math.round(opacity * 100)}%</span>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-center">
        <div className="relative rounded-xl overflow-hidden border border-white/[0.09] bg-black aspect-square max-w-sm mx-auto w-full">
          <img
            src={resolveMediaUrl(current.image_url)}
            alt={`Grad-CAM frame ${current.frame}`}
            className="w-full h-full object-cover transition-opacity duration-200"
            style={{ opacity: opacity }}
          />
          <div className="absolute top-3 left-3 bg-black/75 backdrop-blur-md px-2.5 py-1 rounded-lg border border-white/10 text-[11px] text-zinc-200 font-mono">
            Frame <strong className="text-sky-400">#{current.frame}</strong>
          </div>
          <div className="absolute top-3 right-3 bg-rose-500/20 backdrop-blur-md px-2.5 py-1 rounded-lg border border-rose-500/35 text-[11px] text-rose-300 font-semibold font-mono">
            Anomaly {Math.round(current.anomaly_score * 100)}%
          </div>
        </div>

        <div className="space-y-4">
          <div className="glass-card rounded-xl p-5 space-y-2.5 text-xs leading-relaxed">
            <p className="text-zinc-300">
              <strong className="text-white font-mono">Timestamp:</strong> {current.timestamp.toFixed(2)}s
            </p>
            <p className="text-zinc-300">
              <strong className="text-white">Localization:</strong> Warmer saliency zones highlight spatial texture discontinuities, warping, and blending boundaries around facial contours.
            </p>
            <p className="text-zinc-300">
              <strong className="text-white">Spectral Attribution:</strong> Cross-validated with 2D azimuthal FFT frequency residuals.
            </p>
          </div>

          <div className="flex items-center justify-between pt-1">
            <button
              onClick={() => setCurrentIndex((prev) => (prev > 0 ? prev - 1 : heatmaps.length - 1))}
              className="px-3.5 py-2 bg-white/[0.05] hover:bg-white/[0.1] text-zinc-200 rounded-xl text-xs font-medium flex items-center space-x-1.5 transition-colors border border-white/[0.08] cursor-pointer"
            >
              <ChevronLeft className="w-4 h-4 text-sky-400" />
              <span>Previous</span>
            </button>

            <span className="text-xs text-zinc-400 font-mono">
              {currentIndex + 1} / {heatmaps.length}
            </span>

            <button
              onClick={() => setCurrentIndex((prev) => (prev < heatmaps.length - 1 ? prev + 1 : 0))}
              className="px-3.5 py-2 bg-white/[0.05] hover:bg-white/[0.1] text-zinc-200 rounded-xl text-xs font-medium flex items-center space-x-1.5 transition-colors border border-white/[0.08] cursor-pointer"
            >
              <span>Next</span>
              <ChevronRight className="w-4 h-4 text-sky-400" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
