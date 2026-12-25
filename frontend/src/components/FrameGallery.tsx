import React, { useState } from 'react';
import { AlertCircle, CheckCircle2, Film, Eye, X, ZoomIn, Clock } from 'lucide-react';
import type { FrameItem } from '../types/analysis';
import { resolveMediaUrl } from '../services/api';

interface FrameGalleryProps {
  frames: FrameItem[];
  suspiciousFrames: FrameItem[];
  onSeek?: (timestamp: number) => void;
}

export const FrameGallery: React.FC<FrameGalleryProps> = ({ frames, suspiciousFrames, onSeek }) => {
  const [activeTab, setActiveTab] = useState<'suspicious' | 'all'>('suspicious');
  const [selectedFrame, setSelectedFrame] = useState<FrameItem | null>(null);

  const displayList = activeTab === 'suspicious' ? suspiciousFrames : frames;

  return (
    <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center space-x-3">
          <div className="bg-rose-500/10 p-2 rounded-xl text-rose-400 border border-rose-500/20">
            <Film className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-base font-semibold text-white tracking-tight font-heading">
              Suspicious Frame Localization Filmstrip
            </h3>
            <p className="text-xs text-zinc-400 mt-0.5">
              Frame-level temporal inconsistency, spectral anomalies &amp; facial biometric diagnostics
            </p>
          </div>
        </div>

        {/* Tab Switcher */}
        <div className="flex items-center bg-black/40 p-1 rounded-xl border border-white/[0.08] text-xs font-mono">
          <button
            onClick={() => setActiveTab('suspicious')}
            className={`px-3 py-1.5 rounded-lg font-medium transition-colors flex items-center space-x-1.5 cursor-pointer ${
              activeTab === 'suspicious'
                ? 'bg-rose-500 text-white'
                : 'text-zinc-400 hover:text-white'
            }`}
          >
            <AlertCircle className="w-3.5 h-3.5" />
            <span>Suspicious ({suspiciousFrames.length})</span>
          </button>
          <button
            onClick={() => setActiveTab('all')}
            className={`px-3 py-1.5 rounded-lg font-medium transition-colors flex items-center space-x-1.5 cursor-pointer ${
              activeTab === 'all'
                ? 'bg-zinc-100 text-zinc-950 font-semibold'
                : 'text-zinc-400 hover:text-white'
            }`}
          >
            <span>All Frames ({frames.length})</span>
          </button>
        </div>
      </div>

      {/* Frame Grid */}
      {displayList.length === 0 ? (
        <div className="bg-black/25 border border-dashed border-white/[0.09] rounded-xl p-8 text-center text-xs text-zinc-400">
          <CheckCircle2 className="w-7 h-7 text-emerald-400 mx-auto mb-2" />
          <p className="font-semibold text-white">No Suspicious Keyframes Flagged</p>
          <p className="text-zinc-500 mt-0.5">All sampled frames demonstrate consistent spatial and spectral parameters.</p>
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3.5">
          {displayList.map((f) => {
            const isAnom = f.is_suspicious || f.anomaly_score >= 0.50;
            const pct = Math.round(f.anomaly_score * 100);

            return (
              <div
                key={f.frame}
                onClick={() => setSelectedFrame(f)}
                className={`group bg-black/35 rounded-xl overflow-hidden border transition-all cursor-pointer hover:-translate-y-0.5 ${
                  isAnom
                    ? 'border-rose-500/35 hover:border-rose-400/70'
                    : 'border-white/[0.08] hover:border-white/[0.2]'
                }`}
              >
                <div className="aspect-square relative overflow-hidden bg-black">
                  <img
                    src={resolveMediaUrl(f.frame_url)}
                    alt={`Frame ${f.frame}`}
                    className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                  />
                  <div className="absolute top-2 left-2 bg-black/75 backdrop-blur-md px-2 py-0.5 rounded-md text-[10px] text-zinc-200 font-mono border border-white/10">
                    #{f.frame}
                  </div>
                  <div
                    className={`absolute top-2 right-2 px-2 py-0.5 rounded-md text-[9px] font-semibold border backdrop-blur-md font-mono ${
                      isAnom
                        ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
                        : 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                    }`}
                  >
                    {isAnom ? 'SUSPICIOUS' : 'NOMINAL'}
                  </div>

                  <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center">
                    <div className="bg-[#111115]/90 p-2 rounded-full text-sky-400 border border-white/15">
                      <ZoomIn className="w-4 h-4" />
                    </div>
                  </div>
                </div>

                <div className="p-3 space-y-2 text-xs">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="flex items-center space-x-1 text-zinc-400">
                      <Clock className="w-3 h-3 text-zinc-500" />
                      <span className="font-mono">{f.timestamp.toFixed(2)}s</span>
                    </span>
                    <span className={`font-semibold font-mono ${isAnom ? 'text-rose-400' : 'text-sky-400'}`}>
                      {pct}%
                    </span>
                  </div>

                  <div className="w-full bg-black/50 rounded-full h-1.5 overflow-hidden border border-white/[0.06]">
                    <div
                      className={`h-full rounded-full ${isAnom ? 'bg-rose-500' : 'bg-sky-400'}`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>

                  <div className="pt-0.5 flex items-center justify-between text-[10px] text-zinc-500 font-mono">
                    <span>EAR: {f.ear !== undefined ? f.ear.toFixed(2) : '—'}</span>
                    <span>MAR: {f.mar !== undefined ? f.mar.toFixed(2) : '—'}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Frame Diagnostic Modal */}
      {selectedFrame && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-[#111115] border border-white/[0.12] rounded-2xl max-w-3xl w-full p-6 space-y-5 shadow-2xl relative animate-fadeIn">
            <button
              onClick={() => setSelectedFrame(null)}
              className="absolute top-5 right-5 p-2 rounded-lg bg-white/[0.05] text-zinc-400 hover:text-white transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>

            <div>
              <div className="flex items-center space-x-2.5">
                <span
                  className={`px-2 py-0.5 rounded-md text-[11px] font-semibold border font-mono ${
                    selectedFrame.is_suspicious || selectedFrame.anomaly_score >= 0.5
                      ? 'bg-rose-500/15 text-rose-300 border-rose-500/35'
                      : 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
                  }`}
                >
                  {selectedFrame.status.toUpperCase()}
                </span>
                <h3 className="text-lg font-semibold text-white font-heading">
                  Frame #{selectedFrame.frame} Inspection
                </h3>
              </div>
              <p className="text-xs text-zinc-400 mt-1 font-mono">
                Timestamp: {selectedFrame.timestamp.toFixed(2)}s • Anomaly Score: {Math.round(selectedFrame.anomaly_score * 100)}%
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <p className="text-xs font-medium text-zinc-300">Aligned Facial Crop (224x224)</p>
                <div className="aspect-square rounded-xl overflow-hidden border border-white/[0.08] bg-black">
                  <img
                    src={resolveMediaUrl(selectedFrame.frame_url)}
                    alt={`Frame ${selectedFrame.frame}`}
                    className="w-full h-full object-cover"
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <p className="text-xs font-medium text-zinc-300">Grad-CAM Saliency Map</p>
                <div className="aspect-square rounded-xl overflow-hidden border border-white/[0.08] bg-black flex items-center justify-center">
                  {selectedFrame.heatmap_url ? (
                    <img
                      src={resolveMediaUrl(selectedFrame.heatmap_url)}
                      alt={`Heatmap ${selectedFrame.frame}`}
                      className="w-full h-full object-cover"
                    />
                  ) : (
                    <div className="text-center p-4 text-xs text-zinc-500">
                      <Eye className="w-6 h-6 mx-auto mb-1 text-zinc-600" />
                      <span>Heatmap generated for top anomalous keyframes</span>
                    </div>
                  )}
                </div>
              </div>
            </div>

            <div className="bg-black/40 border border-white/[0.08] rounded-xl p-4 grid grid-cols-3 gap-4 text-xs text-center font-mono">
              <div>
                <span className="text-zinc-500 text-[10px] block">Eye Aspect Ratio</span>
                <strong className="text-white text-sm">
                  {selectedFrame.ear !== undefined ? selectedFrame.ear.toFixed(3) : '—'}
                </strong>
                <span className="text-[10px] text-zinc-400 block mt-0.5">
                  {selectedFrame.ear && selectedFrame.ear < 0.20 ? 'Blink Event' : 'Open'}
                </span>
              </div>
              <div>
                <span className="text-zinc-500 text-[10px] block">Mouth Aspect Ratio</span>
                <strong className="text-white text-sm">
                  {selectedFrame.mar !== undefined ? selectedFrame.mar.toFixed(3) : '—'}
                </strong>
                <span className="text-[10px] text-zinc-400 block mt-0.5">Articulation</span>
              </div>
              <div>
                <span className="text-zinc-500 text-[10px] block">Anomaly Score</span>
                <strong className={`text-sm ${selectedFrame.anomaly_score >= 0.5 ? 'text-rose-400' : 'text-sky-400'}`}>
                  {(selectedFrame.anomaly_score * 100).toFixed(1)}%
                </strong>
                <span className="text-[10px] text-zinc-400 block mt-0.5">Frame Residual</span>
              </div>
            </div>

            <div className="flex justify-end space-x-2.5 pt-1">
              {onSeek && (
                <button
                  onClick={() => {
                    onSeek(selectedFrame.timestamp);
                    setSelectedFrame(null);
                  }}
                  className="px-4 py-2 bg-zinc-100 hover:bg-white text-zinc-950 rounded-xl text-xs font-semibold flex items-center space-x-1.5 transition-colors cursor-pointer"
                >
                  <Clock className="w-3.5 h-3.5" />
                  <span>Seek to {selectedFrame.timestamp.toFixed(2)}s</span>
                </button>
              )}
              <button
                onClick={() => setSelectedFrame(null)}
                className="px-4 py-2 bg-white/[0.06] hover:bg-white/[0.1] text-zinc-200 rounded-xl text-xs font-medium transition-colors cursor-pointer"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
