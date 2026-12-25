import React, { useRef, useState } from 'react';
import {
  Image as ImageIcon,
  UploadCloud,
  Users,
  ShieldAlert,
  ShieldCheck,
  AlertTriangle,
  Sparkles,
  Info,
  RefreshCw,
} from 'lucide-react';
import { api, resolveMediaUrl } from '../services/api';
import type { SingleFrameResult } from '../types/analysis';
import { HeatmapViewer } from './HeatmapViewer';

interface SingleFrameInspectorProps {
  disabled?: boolean;
  externalResult?: SingleFrameResult | null;
  onResetExternal?: () => void;
}

export const SingleFrameInspector: React.FC<SingleFrameInspectorProps> = ({
  disabled,
  externalResult,
  onResetExternal,
}) => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [localResult, setLocalResult] = useState<SingleFrameResult | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const result = externalResult ?? localResult;

  const handleSelectFile = (file: File) => {
    setError(null);
    const ext = '.' + (file.name.split('.').pop()?.toLowerCase() || '');
    if (!['.jpg', '.jpeg', '.png', '.webp', '.bmp'].includes(ext)) {
      setError('Unsupported image format. Upload JPG, PNG, WEBP, or BMP.');
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      setError('Image exceeds 25MB limit.');
      return;
    }
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setSelectedFile(file);
    setPreviewUrl(URL.createObjectURL(file));
    setLocalResult(null);
  };

  const handleRunCheck = async () => {
    if (!selectedFile || disabled) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.analyzeSingleFrame(selectedFile);
      setLocalResult(res);
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || 'Failed to analyze single frame.');
    } finally {
      setLoading(false);
    }
  };

  const handleReset = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setSelectedFile(null);
    setPreviewUrl(null);
    setLocalResult(null);
    setError(null);
    if (inputRef.current) inputRef.current.value = '';
    onResetExternal?.();
  };

  return (
    <div className="space-y-6">
      <div className="glass-panel rounded-2xl p-5 sm:p-7 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start space-x-3">
            <div className="p-2 rounded-xl bg-white/[0.05] border border-white/[0.09] text-sky-400 shrink-0">
              <ImageIcon className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white font-heading">
                Single-Frame Multi-Face Inspection
              </h2>
              <p className="text-xs text-zinc-400 mt-0.5">
                Detects every face in a single image or webcam snapshot and evaluates each face independently with Spatial-Spectral + Grad-CAM.
              </p>
            </div>
          </div>

          {result && (
            <button
              type="button"
              onClick={handleReset}
              className="px-4 py-2 bg-white/[0.05] hover:bg-white/[0.1] text-zinc-200 rounded-xl text-xs font-medium border border-white/[0.08] flex items-center space-x-1.5 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5 text-sky-400" />
              <span>Check Another Frame</span>
            </button>
          )}
        </div>

        {error && (
          <div className="bg-rose-500/10 border border-rose-500/25 text-rose-200 px-4 py-3 rounded-xl text-xs flex items-center space-x-2">
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {!result && !externalResult && (
          <>
            <div
              onClick={() => !disabled && inputRef.current?.click()}
              className={`border border-dashed rounded-2xl p-10 flex flex-col items-center justify-center transition-colors ${disabled
                ? 'border-white/10 bg-black/20 opacity-50 cursor-not-allowed'
                : 'border-white/[0.14] hover:border-white/[0.28] hover:bg-white/[0.02] bg-black/20 cursor-pointer'
                }`}
            >
              <input
                ref={inputRef}
                type="file"
                accept=".jpg,.jpeg,.png,.webp,.bmp,image/*"
                disabled={disabled}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleSelectFile(f);
                }}
                className="hidden"
              />
              <UploadCloud className="w-8 h-8 text-sky-400 mb-3" />
              <p className="text-sm font-medium text-zinc-100">
                Upload a single frame or multi-face photo (JPG, PNG, WEBP)
              </p>
              <p className="text-xs text-zinc-500 font-mono mt-1">
                Detects up to 6 faces per frame across close-up and wide group scenes
              </p>
            </div>

            {previewUrl && selectedFile && (
              <div className="space-y-4">
                <div className="rounded-xl overflow-hidden border border-white/[0.08] bg-black max-h-96 flex items-center justify-center">
                  <img src={previewUrl} alt={selectedFile.name} className="max-h-96 object-contain" />
                </div>
                <div className="flex justify-end space-x-2.5">
                  <button
                    type="button"
                    onClick={handleReset}
                    className="px-4 py-2 text-xs font-medium text-zinc-300 bg-white/[0.05] hover:bg-white/[0.1] rounded-xl border border-white/[0.08] cursor-pointer"
                  >
                    Clear
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleRunCheck()}
                    disabled={disabled || loading}
                    className="px-5 py-2 text-xs font-semibold text-zinc-950 bg-zinc-100 hover:bg-white rounded-xl flex items-center space-x-2 cursor-pointer disabled:opacity-50"
                  >
                    <Sparkles className="w-4 h-4" />
                    <span>{loading ? 'Detecting & Checking Faces...' : 'Detect & Check All Faces'}</span>
                  </button>
                </div>
              </div>
            )}
          </>
        )}

        {result && (
          <div className="space-y-5 animate-fadeIn">
            {/* Summary Ribbon */}
            <div className="flex flex-wrap items-center justify-between gap-3 bg-black/35 border border-white/[0.08] rounded-xl p-4 text-xs font-mono">
              <div className="flex flex-wrap items-center gap-3">
                <span className="flex items-center space-x-1.5 text-zinc-200 font-semibold">
                  <Users className="w-4 h-4 text-sky-400" />
                  <span>Detected Faces: {result.num_faces_detected}</span>
                </span>
                <span className="text-zinc-400">Resolution: {result.resolution}</span>
                <span className="text-zinc-400">Time: {result.processing_time_ms.toFixed(0)} ms</span>
              </div>
              <span
                className={`px-2.5 py-0.5 rounded-md font-semibold border ${result.prediction === 'FAKE'
                  ? 'bg-rose-500/10 text-rose-300 border-rose-500/35'
                  : result.prediction === 'REAL'
                    ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/35'
                    : 'bg-amber-500/10 text-amber-300 border-amber-500/35'
                  }`}
              >
                {result.prediction === 'INSUFFICIENT_EVIDENCE' ? 'Insufficient evidence' : result.prediction}
              </span>
            </div>

            <div className="bg-black/30 border border-white/[0.07] rounded-xl px-4 py-2.5 text-[11px] text-zinc-300 flex items-start space-x-2">
              <Info className="w-4 h-4 text-sky-400 shrink-0 mt-0.5" />
              <span>{result.temporal_note}</span>
            </div>

            {/* Annotated Multi-Face Output */}
            <div className="rounded-xl overflow-hidden border border-white/[0.08] bg-black flex items-center justify-center max-h-[460px]">
              <img
                src={resolveMediaUrl(result.annotated_image_url)}
                alt="Annotated multi-face detection result"
                className="max-h-[460px] object-contain"
              />
            </div>

            {/* Per-Face Check Cards */}
            {result.faces.length === 0 ? (
              <div className="bg-amber-500/10 border border-amber-500/25 rounded-xl p-4 text-xs text-amber-200">
                No detectable faces were found in this frame.
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {result.faces.map((face) => {
                  const isFake = face.prediction === 'FAKE';
                  const isInsuff = face.prediction === 'INSUFFICIENT_EVIDENCE';
                  const badgeCls = isInsuff
                    ? 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                    : isFake
                      ? 'bg-rose-500/10 text-rose-300 border-rose-500/30'
                      : 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30';

                  return (
                    <div
                      key={face.face_id}
                      className="glass-card rounded-xl p-4 space-y-3 text-xs"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-semibold text-zinc-100">Face #{face.face_id}</span>
                        <span className={`px-2 py-0.5 rounded-md text-[10px] font-mono font-semibold border flex items-center space-x-1 ${badgeCls}`}>
                          {isInsuff ? (
                            <AlertTriangle className="w-3 h-3" />
                          ) : isFake ? (
                            <ShieldAlert className="w-3 h-3" />
                          ) : (
                            <ShieldCheck className="w-3 h-3" />
                          )}
                          <span>
                            {isInsuff
                              ? 'Insufficient evidence'
                              : `${face.prediction} ${face.confidence !== null ? `${Math.round(face.confidence * 100)}%` : ''}`}
                          </span>
                        </span>
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div className="aspect-square rounded-lg overflow-hidden border border-white/[0.08] bg-black">
                          <img
                            src={resolveMediaUrl(face.crop_url)}
                            alt={`Face ${face.face_id} aligned crop`}
                            className="w-full h-full object-cover"
                          />
                        </div>
                        <div className="aspect-square rounded-lg overflow-hidden border border-white/[0.08] bg-black flex items-center justify-center">
                          {face.heatmap_url ? (
                            <img
                              src={resolveMediaUrl(face.heatmap_url)}
                              alt={`Face ${face.face_id} Grad-CAM`}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            <span className="text-[10px] text-zinc-500 p-2 text-center font-mono">
                              Grad-CAM skipped (low quality)
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-2 font-mono text-[11px]">
                        <div className="bg-black/35 rounded-lg px-2.5 py-1.5 border border-white/[0.06]">
                          <span className="text-[9px] text-zinc-500 block">SPATIAL</span>
                          <span>{Math.round(face.spatial_score * 100)}%</span>
                        </div>
                        <div className="bg-black/35 rounded-lg px-2.5 py-1.5 border border-white/[0.06]">
                          <span className="text-[9px] text-zinc-500 block">SPECTRAL FFT</span>
                          <span>{Math.round(face.spectral_score * 100)}%</span>
                        </div>
                        <div className="bg-black/35 rounded-lg px-2.5 py-1.5 border border-white/[0.06]">
                          <span className="text-[9px] text-zinc-500 block">TEMPORAL</span>
                          <span className="text-zinc-500">N/A (Single Frame)</span>
                        </div>
                        <div className="bg-black/35 rounded-lg px-2.5 py-1.5 border border-white/[0.06]">
                          <span className="text-[9px] text-zinc-500 block">EAR / MAR</span>
                          <span>{face.ear.toFixed(2)} / {face.mar.toFixed(2)}</span>
                        </div>
                      </div>

                      {face.insufficient_reason && (
                        <p className="text-[11px] text-amber-300/90 leading-snug">{face.insufficient_reason}</p>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {result.heatmaps.length > 0 && <HeatmapViewer heatmaps={result.heatmaps} />}
          </div>
        )}
      </div>
    </div>
  );
};
