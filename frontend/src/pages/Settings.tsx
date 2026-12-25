import React from 'react';
import { HardDrive, CheckCircle2, Sliders, Info, Activity, RefreshCw, WifiOff, CloudOff } from 'lucide-react';
import { useBackendStatus } from '../context/BackendStatusContext';
import { getEndpointDisplayUrl, isRemoteBackendConfigured } from '../services/api';

export const Settings: React.FC = () => {
  const { isOnline, isChecking, latencyMs, lastChecked, checkHealth } = useBackendStatus();
  const isRemote = isRemoteBackendConfigured();

  return (
    <div className="space-y-6 max-w-4xl mx-auto animate-fadeIn">
      <div>
        <h1 className="text-2xl font-bold text-white tracking-tight font-heading">
          System Diagnostics &amp; Model Checkpoints
        </h1>
        <p className="text-xs text-zinc-400 mt-0.5">
          Checkpoint status, forensic decision thresholds &amp; runtime telemetry
        </p>
      </div>

      {/* Backend Telemetry */}
      <div className="glass-panel rounded-2xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider flex items-center space-x-2 font-mono">
            <Activity className="w-4 h-4 text-sky-400" />
            <span>FastAPI Inference Telemetry</span>
          </h2>
          <button
            onClick={() => checkHealth()}
            disabled={isChecking}
            className="px-3.5 py-2 bg-white/[0.05] hover:bg-white/[0.1] disabled:opacity-50 text-zinc-200 rounded-xl text-xs font-medium flex items-center space-x-1.5 transition-colors border border-white/[0.08] cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 text-sky-400 ${isChecking ? 'animate-spin' : ''}`} />
            <span>{isChecking ? 'Pinging...' : 'Ping Server'}</span>
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div className="glass-card p-4 rounded-xl">
            <p className="text-zinc-500 text-[11px] mb-1 font-mono uppercase">Endpoint</p>
            <p className="font-mono font-medium text-sky-400 truncate" title={getEndpointDisplayUrl()}>
              {getEndpointDisplayUrl()}
            </p>
          </div>

          <div className="glass-card p-4 rounded-xl">
            <p className="text-zinc-500 text-[11px] mb-1 font-mono uppercase">Status</p>
            {isOnline ? (
              <div className="flex items-center space-x-2 text-emerald-400 font-medium font-mono">
                <span className="w-2 h-2 rounded-full bg-emerald-400" />
                <span>Operational {latencyMs !== null ? `(${latencyMs}ms)` : ''}</span>
              </div>
            ) : (
              <div className="flex items-center space-x-2 text-rose-400 font-medium font-mono">
                <WifiOff className="w-3.5 h-3.5" />
                <span>Offline / Unreachable</span>
              </div>
            )}
          </div>

          <div className="glass-card p-4 rounded-xl">
            <p className="text-zinc-500 text-[11px] mb-1 font-mono uppercase">Last Check</p>
            <p className="font-mono text-zinc-200 font-medium">
              {lastChecked ? lastChecked.toLocaleTimeString() : 'Awaiting check...'}
            </p>
          </div>
        </div>

        {!isOnline && (
          <div className="bg-rose-500/10 border border-rose-500/25 rounded-xl p-4 text-xs text-rose-200 flex items-start space-x-3">
            {isRemote ? <CloudOff className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" /> : <WifiOff className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />}
            <div>
              <p className="font-semibold text-white">Backend Offline</p>
              {isRemote ? (
                <p className="text-rose-200/80 mt-0.5">
                  The configured server at <code className="text-zinc-100 font-mono">{getEndpointDisplayUrl()}</code> is not responding.
                </p>
              ) : (
                <p className="text-rose-200/80 mt-0.5">
                  Start the local FastAPI engine:
                  <code className="block mt-1.5 font-mono text-[11px] text-zinc-200 bg-black/40 px-3 py-1.5 rounded-lg border border-white/10 select-all">
                    python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
                  </code>
                </p>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Model Checkpoints */}
      <div className="glass-panel rounded-2xl p-6 space-y-4">
        <h2 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider flex items-center space-x-2 font-mono">
          <HardDrive className="w-4 h-4 text-sky-400" />
          <span>Active Checkpoints</span>
        </h2>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          {[
            { name: 'Spatial-Spectral Backbone', path: 'checkpoints/spatial_best.pt' },
            { name: 'Temporal Bi-LSTM', path: 'checkpoints/lstm_best.pt' },
            { name: 'Audio-Visual Lip-Sync Net', path: 'checkpoints/av_sync_best.pt' },
            { name: 'Gated Multimodal Fusion & Ensemble', path: 'checkpoints/fusion_best.pt' },
          ].map((ckpt) => (
            <div key={ckpt.path} className="glass-card p-4 rounded-xl flex items-center justify-between">
              <div>
                <p className="font-semibold text-white">{ckpt.name}</p>
                <p className="text-[11px] text-zinc-400 font-mono">{ckpt.path}</p>
              </div>
              <div className="flex items-center space-x-1.5 text-emerald-400 font-mono text-[11px]">
                <CheckCircle2 className="w-4 h-4" />
                <span>Loaded</span>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Forensic Thresholds */}
      <div className="glass-panel rounded-2xl p-6 space-y-4">
        <h2 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider flex items-center space-x-2 font-mono">
          <Sliders className="w-4 h-4 text-sky-400" />
          <span>Decision Threshold Specifications</span>
        </h2>

        <div className="space-y-2.5 text-xs">
          <div className="glass-card p-4 rounded-xl flex items-center justify-between gap-4">
            <div>
              <p className="font-semibold text-white">Lip-Sync Consistent Threshold</p>
              <p className="text-[11px] text-zinc-400">Cosine correlation &ge; 0.65 indicates consistent viseme-phoneme synchronization</p>
            </div>
            <span className="font-mono font-semibold text-emerald-400 text-sm bg-black/40 px-3 py-1 rounded-lg border border-white/[0.08]">
              0.65
            </span>
          </div>

          <div className="glass-card p-4 rounded-xl flex items-center justify-between gap-4">
            <div>
              <p className="font-semibold text-white">Lip-Sync Mild Mismatch Threshold</p>
              <p className="text-[11px] text-zinc-400">0.40 &le; Score &lt; 0.65 flags minor audio-video lag or blur</p>
            </div>
            <span className="font-mono font-semibold text-amber-400 text-sm bg-black/40 px-3 py-1 rounded-lg border border-white/[0.08]">
              0.40
            </span>
          </div>

          <div className="glass-card p-4 rounded-xl flex items-center justify-between gap-4">
            <div>
              <p className="font-semibold text-white">Eye Aspect Ratio (EAR) Closure Threshold</p>
              <p className="text-[11px] text-zinc-400">EAR &lt; 0.20 triggers biological blink event</p>
            </div>
            <span className="font-mono font-semibold text-sky-400 text-sm bg-black/40 px-3 py-1 rounded-lg border border-white/[0.08]">
              0.20
            </span>
          </div>
        </div>
      </div>

      {/* Execution Environment */}
      <div className="glass-panel rounded-2xl p-6 space-y-3 text-xs">
        <h2 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider flex items-center space-x-2 font-mono">
          <Info className="w-4 h-4 text-sky-400" />
          <span>Execution Environment &amp; Frameworks</span>
        </h2>
        <div className="space-y-1.5 text-zinc-400 leading-relaxed font-mono text-[11px]">
          <p>• <strong className="text-zinc-200">Deep Learning Framework:</strong> PyTorch 2.13.0 with Torchvision &amp; Torchaudio</p>
          <p>• <strong className="text-zinc-200">Facial Landmark Engine:</strong> Google MediaPipe Tasks FaceLandmarker (XNNPACK CPU)</p>
          <p>• <strong className="text-zinc-200">Audio Embedding Backbone:</strong> HuggingFace Transformers Wav2Vec 2.0 (960h Base)</p>
          <p>• <strong className="text-zinc-200">Explainability Module:</strong> Grad-CAM on EfficientNet-B4 final convolutional stage</p>
          <p>• <strong className="text-zinc-200">Training Corpus:</strong> Celeb-DF-v2, UADFV &amp; FakeAVCeleb multi-domain split</p>
        </div>
      </div>
    </div>
  );
};
