import React, { useState, useRef } from 'react';
import { UploadCloud, FileVideo, X, AlertCircle, ArrowRight } from 'lucide-react';

interface VideoUploaderProps {
  onAnalyze: (file: File) => void;
  disabled?: boolean;
}

export const VideoUploader: React.FC<VideoUploaderProps> = ({ onAnalyze, disabled }) => {
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const validateAndSetFile = (file: File) => {
    setError(null);
    const validExtensions = ['.mp4', '.mov', '.avi', '.mkv', '.webm'];
    const ext = '.' + file.name.split('.').pop()?.toLowerCase();

    if (!validExtensions.includes(ext)) {
      setError(`Unsupported video format. Please upload MP4, MOV, AVI, or WEBM.`);
      return;
    }

    if (file.size > 250 * 1024 * 1024) {
      setError(`File size exceeds 250MB limit.`);
      return;
    }

    setSelectedFile(file);
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
  };

  const handleDrag = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);

    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      validateAndSetFile(e.dataTransfer.files[0]);
    }
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    e.preventDefault();
    if (e.target.files && e.target.files[0]) {
      validateAndSetFile(e.target.files[0]);
    }
  };

  const handleRemove = () => {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    setSelectedFile(null);
    setPreviewUrl(null);
    setError(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleSubmit = () => {
    if (selectedFile) {
      onAnalyze(selectedFile);
    }
  };

  return (
    <div className="glass-panel rounded-2xl p-6 sm:p-8">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-5">
        <div>
          <h2 className="text-base font-semibold text-white font-heading">
            Submit Video for Forensic Verification
          </h2>
          <p className="text-xs text-zinc-400 mt-0.5">
            Upload recorded footage or suspected synthetic facial media for multi-face tracking &amp; scoring.
          </p>
        </div>
        <span className="text-[11px] font-mono text-zinc-300 bg-white/[0.04] border border-white/[0.08] px-2.5 py-1 rounded-md self-start sm:self-auto">
          Up to 250 MB
        </span>
      </div>

      {error && (
        <div className="mb-5 bg-rose-500/10 border border-rose-500/25 text-rose-200 px-4 py-3 rounded-xl flex items-center space-x-2.5 text-xs">
          <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {!selectedFile ? (
        <div
          onDragEnter={disabled ? undefined : handleDrag}
          onDragLeave={disabled ? undefined : handleDrag}
          onDragOver={disabled ? undefined : handleDrag}
          onDrop={disabled ? undefined : handleDrop}
          onClick={() => {
            if (!disabled) fileInputRef.current?.click();
          }}
          className={`border border-dashed rounded-2xl p-10 sm:p-14 flex flex-col items-center justify-center transition-colors ${
            disabled
              ? 'border-white/10 bg-black/20 opacity-50 cursor-not-allowed'
              : dragActive
              ? 'border-sky-400 bg-sky-500/10 cursor-pointer'
              : 'border-white/[0.14] hover:border-white/[0.28] hover:bg-white/[0.02] bg-black/20 cursor-pointer group'
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".mp4,.mov,.avi,.mkv,.webm,video/mp4,video/quicktime,video/x-msvideo,video/webm"
            onChange={handleChange}
            disabled={disabled}
            className="hidden"
          />

          <div className="w-12 h-12 rounded-xl bg-white/[0.05] border border-white/[0.1] flex items-center justify-center text-sky-400 mb-4 group-hover:scale-105 transition-transform">
            <UploadCloud className="w-6 h-6" />
          </div>

          <p className="text-sm font-medium text-zinc-100 mb-1 text-center">
            Drop a video file here, or <span className="text-sky-400 underline underline-offset-4">browse files</span>
          </p>
          <p className="text-xs text-zinc-500 font-mono">
            Supported: MP4, MOV, AVI, MKV, WEBM
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="glass-card rounded-xl p-4 flex items-center justify-between">
            <div className="flex items-center space-x-3.5 overflow-hidden">
              <div className="bg-sky-500/10 border border-sky-500/25 p-2.5 rounded-xl text-sky-400 shrink-0">
                <FileVideo className="w-5 h-5" />
              </div>
              <div className="truncate">
                <p className="text-sm font-semibold text-white truncate">{selectedFile.name}</p>
                <p className="text-xs text-zinc-400 font-mono">
                  {(selectedFile.size / (1024 * 1024)).toFixed(2)} MB • Ready
                </p>
              </div>
            </div>
            <button
              onClick={handleRemove}
              disabled={disabled}
              className="p-2 rounded-lg text-zinc-400 hover:text-rose-400 hover:bg-rose-500/10 transition-colors disabled:opacity-50 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {previewUrl && (
            <div className="rounded-xl overflow-hidden border border-white/[0.08] bg-black aspect-video max-h-80 flex items-center justify-center">
              <video src={previewUrl} controls className="max-h-full max-w-full" />
            </div>
          )}

          <div className="flex justify-end space-x-2.5 pt-2">
            <button
              onClick={handleRemove}
              disabled={disabled}
              className="px-4 py-2 text-xs font-medium text-zinc-300 hover:text-white bg-white/[0.05] hover:bg-white/[0.1] rounded-xl border border-white/[0.08] transition-colors disabled:opacity-50 cursor-pointer"
            >
              Cancel
            </button>
            <button
              onClick={handleSubmit}
              disabled={disabled}
              className="px-5 py-2 text-xs font-semibold text-zinc-950 bg-zinc-100 hover:bg-white rounded-xl flex items-center space-x-2 transition-colors disabled:opacity-50 cursor-pointer"
            >
              <span>Run Forensic Audit</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
