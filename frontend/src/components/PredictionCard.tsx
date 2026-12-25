import React from 'react';
import { ShieldCheck, ShieldAlert, AlertTriangle, Clock, FileBadge, Download, Hash } from 'lucide-react';
import type { AnalysisResult } from '../types/analysis';
import { api } from '../services/api';

interface PredictionCardProps {
  result: AnalysisResult;
}

export const PredictionCard: React.FC<PredictionCardProps> = ({ result }) => {
  const isFake = result.prediction === 'FAKE';
  const isInsufficient = result.prediction === 'INSUFFICIENT_EVIDENCE';
  const confidencePercent = (result.confidence * 100).toFixed(1);

  return (
    <div
      className={`glass-panel-glow rounded-2xl p-6 sm:p-7 border ${
        isInsufficient
          ? 'border-amber-500/35'
          : isFake
          ? 'border-rose-500/35'
          : 'border-emerald-500/35'
      }`}
    >
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2.5 text-xs text-zinc-400 font-mono">
            <span className="flex items-center space-x-1">
              <Hash className="w-3.5 h-3.5 text-sky-400" />
              <strong className="text-zinc-200">{result.analysis_id}</strong>
            </span>
            <span className="text-zinc-700">•</span>
            <span className="flex items-center space-x-1">
              <Clock className="w-3.5 h-3.5 text-zinc-500" />
              <span>{result.processing_time}s inference</span>
            </span>
          </div>

          <h2 className="text-lg sm:text-xl font-bold text-white tracking-tight font-heading">
            {result.filename}
          </h2>

          <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono text-zinc-300">
            <span className="px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.08]">
              {result.metadata.resolution}
            </span>
            <span className="px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.08]">
              {result.metadata.fps} FPS
            </span>
            <span className="px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.08]">
              {result.metadata.duration}s
            </span>
          </div>
        </div>

        <div className="flex items-center space-x-5">
          <div className="text-right">
            <p className="text-[10px] uppercase tracking-wider text-zinc-400 font-mono">
              Certainty
            </p>
            <p className="text-2xl sm:text-3xl font-bold text-white font-mono">
              {confidencePercent}%
            </p>
          </div>

          <div
            className={`px-5 py-3.5 rounded-xl border flex items-center space-x-3 ${
              isInsufficient
                ? 'bg-amber-500/10 border-amber-500/35 text-amber-300'
                : isFake
                ? 'bg-rose-500/10 border-rose-500/35 text-rose-300'
                : 'bg-emerald-500/10 border-emerald-500/35 text-emerald-300'
            }`}
          >
            {isInsufficient ? (
              <AlertTriangle className="w-7 h-7 shrink-0 text-amber-400" />
            ) : isFake ? (
              <ShieldAlert className="w-7 h-7 shrink-0 text-rose-400" />
            ) : (
              <ShieldCheck className="w-7 h-7 shrink-0 text-emerald-400" />
            )}
            <div>
              <p className="text-[10px] uppercase tracking-wider font-mono opacity-80">
                Verdict
              </p>
              <p className="text-xl sm:text-2xl font-bold tracking-tight font-mono">
                {isInsufficient ? 'Insufficient evidence' : result.prediction}
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="mt-5 pt-4 border-t border-white/[0.07] flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center space-x-2 text-xs text-zinc-400">
          <FileBadge className="w-4 h-4 text-sky-400" />
          <span>Calibrated multimodal forensic assessment</span>
        </div>

        <a
          href={api.getReportUrl(result.analysis_id)}
          target="_blank"
          rel="noreferrer"
          className="px-4 py-2 bg-zinc-100 hover:bg-white text-zinc-950 rounded-xl text-xs font-semibold flex items-center space-x-2 transition-colors cursor-pointer"
        >
          <Download className="w-3.5 h-3.5" />
          <span>Download PDF Dossier</span>
        </a>
      </div>
    </div>
  );
};
