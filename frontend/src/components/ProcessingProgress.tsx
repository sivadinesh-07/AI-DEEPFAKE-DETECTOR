import React from 'react';
import { Loader2, CheckCircle2, Circle } from 'lucide-react';

interface ProcessingProgressProps {
  stage: string;
  progress: number;
}

export const ProcessingProgress: React.FC<ProcessingProgressProps> = ({ stage, progress }) => {
  const STAGES = [
    { key: 'extracting_frames', label: 'Extracting Video Keyframes' },
    { key: 'detecting_faces', label: 'Face Detection & Multi-Face Tracking' },
    { key: 'extracting_landmarks', label: '468-Point Biometric Mesh Extraction' },
    { key: 'spatial_analysis', label: 'Spatial & 2D-FFT Spectral Analysis' },
    { key: 'temporal_analysis', label: 'Bi-LSTM Temporal Continuity Modeling' },
    { key: 'audio_analysis', label: 'Wav2Vec 2.0 Speech Acoustics' },
    { key: 'lip_sync_analysis', label: 'Audio-Visual Lip-Sync Alignment' },
    { key: 'multimodal_fusion', label: 'Calibrated Multimodal Ensemble Fusion' },
    { key: 'explainability_gradcam', label: 'Grad-CAM Saliency & Report Compilation' },
  ];

  const currentStageIndex = STAGES.findIndex((s) => s.key === stage);

  return (
    <div className="glass-panel-glow rounded-2xl p-6 sm:p-8 space-y-5">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold text-white flex items-center space-x-2.5 font-heading">
            <Loader2 className="w-4 h-4 text-sky-400 animate-spin" />
            <span>Analyzing Footage</span>
          </h3>
          <p className="text-xs text-zinc-400 mt-0.5">
            Running independent per-track neural pipelines across spatial, spectral, temporal &amp; acoustic branches
          </p>
        </div>
        <div className="text-right shrink-0">
          <span className="text-2xl font-bold text-white font-mono">{progress}%</span>
        </div>
      </div>

      <div className="w-full bg-black/40 rounded-full h-2 overflow-hidden border border-white/[0.08]">
        <div
          className="bg-sky-400 h-full transition-all duration-300 rounded-full"
          style={{ width: `${progress}%` }}
        />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2 pt-1">
        {STAGES.map((s, idx) => {
          const isDone = currentStageIndex > idx || progress === 100;
          const isCurrent = currentStageIndex === idx && progress < 100;

          return (
            <div
              key={s.key}
              className={`flex items-center space-x-2.5 px-3.5 py-2.5 rounded-xl text-xs transition-colors border ${
                isDone
                  ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-300'
                  : isCurrent
                  ? 'bg-sky-500/10 border-sky-500/30 text-white font-medium'
                  : 'bg-black/20 border-white/[0.06] text-zinc-500'
              }`}
            >
              {isDone ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              ) : isCurrent ? (
                <Loader2 className="w-4 h-4 text-sky-400 animate-spin shrink-0" />
              ) : (
                <Circle className="w-3.5 h-3.5 text-zinc-700 shrink-0" />
              )}
              <span className="truncate">{s.label}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
};
