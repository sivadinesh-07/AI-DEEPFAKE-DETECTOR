import React from 'react';
import { Users, ShieldAlert, ShieldCheck, AlertTriangle, Scissors, Clock, Info } from 'lucide-react';
import type { FaceTrackResult, MultiFaceSummary, SceneCutEvent } from '../types/analysis';

interface MultiFaceTrackPanelProps {
  tracks: FaceTrackResult[];
  multiFace?: MultiFaceSummary | null;
  sceneCuts?: SceneCutEvent[];
  selectedTrackId: number | null;
  onSelectTrack: (trackId: number) => void;
}

export const MultiFaceTrackPanel: React.FC<MultiFaceTrackPanelProps> = ({
  tracks,
  multiFace,
  sceneCuts = [],
  selectedTrackId,
  onSelectTrack,
}) => {
  if (!tracks || tracks.length === 0) {
    return null;
  }

  return (
    <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-4">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex items-start space-x-3">
          <div className="p-2 rounded-xl bg-white/[0.05] border border-white/[0.09] text-sky-400 shrink-0">
            <Users className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-base font-semibold text-white font-heading">
              Multi-Face Tracking Breakdown
            </h3>
            <p className="text-xs text-zinc-400 mt-0.5">
              Each tracked face maintains isolated crops, temporal buffers, anomaly scores &amp; Grad-CAM evidence.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
          <span className="px-2.5 py-1 rounded-lg bg-black/40 border border-white/[0.08] text-zinc-200">
            Tracks: <strong>{multiFace?.total_tracks ?? tracks.length}</strong>
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-black/40 border border-white/[0.08] text-emerald-400">
            Evaluated: <strong>{multiFace?.evaluated_tracks ?? tracks.filter((t) => t.status === 'evaluated').length}</strong>
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-black/40 border border-white/[0.08] text-amber-300">
            Insufficient: <strong>{multiFace?.insufficient_tracks ?? tracks.filter((t) => t.status !== 'evaluated').length}</strong>
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-black/40 border border-white/[0.08] text-sky-400 flex items-center space-x-1">
            <Scissors className="w-3 h-3" />
            <span>Scene Cuts: <strong>{sceneCuts.length}</strong></span>
          </span>
        </div>
      </div>

      {/* Temporary Track ID Notice */}
      <div className="bg-black/30 border border-white/[0.07] rounded-xl px-3.5 py-2.5 flex items-start space-x-2.5 text-[11px] text-zinc-300">
        <Info className="w-4 h-4 text-sky-400 shrink-0 mt-0.5" />
        <span>
          {multiFace?.temporary_ids_note ||
            'Tracking IDs are temporary session-local labels, not persistent identities, and may change after prolonged occlusion, frame exit, or scene cuts.'}
        </span>
      </div>

      {sceneCuts.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
          <span className="text-zinc-500 uppercase text-[10px] font-semibold">Scene Cuts (Temporal Reset):</span>
          {sceneCuts.map((sc, idx) => (
            <span
              key={`${sc.frame}-${idx}`}
              className="px-2.5 py-0.5 rounded-md bg-white/[0.05] border border-white/[0.08] text-zinc-300"
            >
              {sc.timestamp.toFixed(2)}s (Frame #{sc.frame})
            </span>
          ))}
        </div>
      )}

      {/* Track Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        {tracks.map((tr) => {
          const isSelected = selectedTrackId === tr.track_id;
          const isFake = tr.prediction === 'FAKE';
          const isInsufficient = tr.prediction === 'INSUFFICIENT_EVIDENCE' || tr.status === 'insufficient_evidence';

          const badgeClass = isInsufficient
            ? 'bg-amber-500/10 text-amber-300 border-amber-500/25'
            : isFake
            ? 'bg-rose-500/10 text-rose-400 border-rose-500/25'
            : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25';

          const cardBorder = isSelected
            ? 'border-sky-400/70 bg-white/[0.06]'
            : 'border-white/[0.08] hover:border-white/[0.18] bg-black/25';

          return (
            <button
              key={tr.track_id}
              type="button"
              onClick={() => onSelectTrack(tr.track_id)}
              className={`text-left rounded-xl p-4 border transition-colors cursor-pointer space-y-3 ${cardBorder}`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center space-x-2">
                  <span className="px-2 py-0.5 rounded-md bg-black/50 border border-white/[0.1] font-mono text-xs font-semibold text-zinc-100">
                    Track #{tr.track_id}
                  </span>
                  {isSelected && (
                    <span className="text-[10px] font-mono text-sky-400 font-medium">Selected</span>
                  )}
                </div>

                <span className={`px-2 py-0.5 rounded-md text-[10px] font-semibold font-mono border flex items-center space-x-1 ${badgeClass}`}>
                  {isInsufficient ? (
                    <AlertTriangle className="w-3 h-3" />
                  ) : isFake ? (
                    <ShieldAlert className="w-3 h-3" />
                  ) : (
                    <ShieldCheck className="w-3 h-3" />
                  )}
                  <span>{isInsufficient ? 'Insufficient evidence' : tr.prediction}</span>
                </span>
              </div>

              <div className="grid grid-cols-2 gap-2 text-[11px] font-mono text-zinc-300">
                <div className="bg-black/35 rounded-lg px-2.5 py-2 border border-white/[0.06]">
                  <span className="text-[9px] text-zinc-500 block uppercase">Time Span</span>
                  <span className="flex items-center space-x-1">
                    <Clock className="w-3 h-3 text-zinc-500" />
                    <span>{tr.start_timestamp.toFixed(1)}s–{tr.end_timestamp.toFixed(1)}s</span>
                  </span>
                </div>
                <div className="bg-black/35 rounded-lg px-2.5 py-2 border border-white/[0.06]">
                  <span className="text-[9px] text-zinc-500 block uppercase">Valid Frames</span>
                  <span>
                    {tr.valid_frames}
                    {tr.low_quality_frames > 0 ? ` (${tr.low_quality_frames} low-q)` : ''}
                  </span>
                </div>
                <div className="bg-black/35 rounded-lg px-2.5 py-2 border border-white/[0.06]">
                  <span className="text-[9px] text-zinc-500 block uppercase">Spatial</span>
                  <span>{tr.spatial.score !== null ? `${Math.round(tr.spatial.score * 100)}%` : '—'}</span>
                </div>
                <div className="bg-black/35 rounded-lg px-2.5 py-2 border border-white/[0.06]">
                  <span className="text-[9px] text-zinc-500 block uppercase">Temporal</span>
                  <span>{tr.temporal.score !== null ? `${Math.round(tr.temporal.score * 100)}%` : '—'}</span>
                </div>
              </div>

              {isInsufficient ? (
                <p className="text-[11px] text-amber-300/90 leading-snug">
                  {tr.insufficient_reason || 'Insufficient evidence to classify this track.'}
                </p>
              ) : (
                <div className="flex items-center justify-between text-[11px] font-mono text-zinc-400">
                  <span>Confidence: <strong className="text-zinc-100">{tr.confidence !== null ? `${(tr.confidence * 100).toFixed(1)}%` : '—'}</strong></span>
                  <span>Suspicious: <strong className="text-zinc-100">{tr.suspicious_frames.length}</strong></span>
                </div>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
};
