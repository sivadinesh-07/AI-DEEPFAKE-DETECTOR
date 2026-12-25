import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ShieldAlert, ShieldCheck, Video, ArrowUpRight, Layers, Activity, Database, Camera } from 'lucide-react';
import { api } from '../services/api';
import type { HistoryResponse } from '../types/analysis';
import { useBackendStatus } from '../context/BackendStatusContext';

export const Dashboard: React.FC = () => {
  const [data, setData] = useState<HistoryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const { isOnline } = useBackendStatus();

  useEffect(() => {
    if (isOnline) {
      setLoading(true);
      api.getHistory(0, 5)
        .then((res) => setData(res))
        .catch((err) => console.error(err))
        .finally(() => setLoading(false));
    }
  }, [isOnline]);

  const kpis = data?.kpis || { total_analyses: 0, total_real: 0, total_fake: 0, avg_confidence: 0.0 };

  const stages = [
    { tag: 'Spatial', dim: '1792-D', title: 'EfficientNet-B4', desc: 'Pixel blending seams, skin texture discontinuities & warping.', accent: 'text-sky-400' },
    { tag: 'Spectral', dim: '64-D', title: '2D Azimuthal FFT', desc: 'Periodic frequency artifacts in high-band spectral residuals.', accent: 'text-cyan-400' },
    { tag: 'Temporal', dim: '512-D', title: 'Bi-LSTM Sequence', desc: 'Inter-frame flicker & drift across isolated face tracks.', accent: 'text-indigo-400' },
    { tag: 'Acoustic', dim: '768-D', title: 'Wav2Vec 2.0', desc: '16kHz speech phoneme anomalies & audio-visual viseme sync.', accent: 'text-violet-400' },
    { tag: 'Biometrics', dim: '468-pt', title: 'MediaPipe Mesh', desc: 'Physiological blink EAR, iris gaze divergence & mouth MAR.', accent: 'text-emerald-400' },
  ];

  return (
    <div className="space-y-7 animate-fadeIn">
      {/* Studio Command Banner */}
      <section className="glass-panel-glow rounded-2xl p-6 sm:p-8 relative overflow-hidden">
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6">
          <div className="max-w-2xl space-y-3">
            <span className="inline-flex items-center space-x-2 px-2.5 py-1 rounded-md text-[11px] font-mono font-medium bg-white/[0.05] text-zinc-300 border border-white/[0.08]">
              <span className="w-1.5 h-1.5 rounded-full bg-sky-400" />
              <span>Temporal-Spectral Multimodal Forensics</span>
            </span>

            <h1 className="text-2xl sm:text-3xl font-bold text-white tracking-tight font-heading">
              Real-Time &amp; Forensic Deepfake Verification
            </h1>

            <p className="text-xs sm:text-sm text-zinc-400 leading-relaxed">
              Multi-face tracking, live video-call inspection, 2D-FFT spectral attribution, Bi-LSTM temporal dynamics,
              and Grad-CAM explainability across uploaded footage and real-time streams.
            </p>

            <div className="pt-2 flex flex-wrap items-center gap-2.5">
              <Link
                to="/analyze"
                className="px-4 py-2.5 bg-zinc-100 hover:bg-white text-zinc-950 font-semibold rounded-xl text-xs flex items-center space-x-2 transition-colors shadow-xs"
              >
                <Video className="w-4 h-4" />
                <span>Inspect Video File</span>
              </Link>

              <Link
                to="/analyze?mode=webcam"
                className="px-4 py-2.5 bg-white/[0.06] hover:bg-white/[0.11] text-zinc-100 font-medium rounded-xl text-xs border border-white/[0.1] flex items-center space-x-2 transition-colors"
              >
                <Camera className="w-4 h-4 text-sky-400" />
                <span>Live Call / Webcam</span>
              </Link>

              <Link
                to="/history"
                className="px-4 py-2.5 text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.04] rounded-xl text-xs font-medium transition-colors"
              >
                Audit Ledger &rarr;
              </Link>
            </div>
          </div>

          {/* Right Spec Strip */}
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-2 gap-3 text-xs font-mono shrink-0 lg:w-72">
            <div className="bg-black/30 border border-white/[0.07] rounded-xl px-3.5 py-2.5">
              <span className="text-[10px] text-zinc-500 uppercase block">Sequence Window</span>
              <strong className="text-zinc-100 font-semibold">20 Valid Frames</strong>
            </div>
            <div className="bg-black/30 border border-white/[0.07] rounded-xl px-3.5 py-2.5">
              <span className="text-[10px] text-zinc-500 uppercase block">Face Tracker</span>
              <strong className="text-sky-400 font-semibold">Up to 6 Tracks</strong>
            </div>
            <div className="bg-black/30 border border-white/[0.07] rounded-xl px-3.5 py-2.5">
              <span className="text-[10px] text-zinc-500 uppercase block">Spectral Mode</span>
              <strong className="text-zinc-100 font-semibold">2D Azimuthal FFT</strong>
            </div>
            <div className="bg-black/30 border border-white/[0.07] rounded-xl px-3.5 py-2.5">
              <span className="text-[10px] text-zinc-500 uppercase block">Call Capture</span>
              <strong className="text-emerald-400 font-semibold">Low-Latency Mode</strong>
            </div>
          </div>
        </div>
      </section>

      {/* Bento KPI Metrics */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="glass-card rounded-2xl p-5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-zinc-400 uppercase tracking-wider font-mono">Total Audits</span>
            <Activity className="w-4 h-4 text-sky-400" />
          </div>
          <p className="text-2xl sm:text-3xl font-bold text-white font-mono">{kpis.total_analyses}</p>
          <p className="text-xs text-zinc-500">Completed &amp; indexed sessions</p>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-zinc-400 uppercase tracking-wider font-mono">Authentic Media</span>
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
          </div>
          <p className="text-2xl sm:text-3xl font-bold text-emerald-400 font-mono">{kpis.total_real}</p>
          <p className="text-xs text-zinc-500">Verified pristine captures</p>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-zinc-400 uppercase tracking-wider font-mono">Synthetic Flagged</span>
            <ShieldAlert className="w-4 h-4 text-rose-400" />
          </div>
          <p className="text-2xl sm:text-3xl font-bold text-rose-400 font-mono">{kpis.total_fake}</p>
          <p className="text-xs text-zinc-500">Deepfake or face manipulation</p>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-zinc-400 uppercase tracking-wider font-mono">Mean Certainty</span>
            <Layers className="w-4 h-4 text-zinc-300" />
          </div>
          <p className="text-2xl sm:text-3xl font-bold text-white font-mono">
            {kpis.avg_confidence ? `${(kpis.avg_confidence * 100).toFixed(1)}%` : '—'}
          </p>
          <p className="text-xs text-zinc-500">Calibrated verdict probability</p>
        </div>
      </section>

      {/* Architecture Flow */}
      <section className="glass-panel rounded-2xl p-5 sm:p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider font-mono">
            Multimodal Verification Stack
          </h2>
          <span className="text-[11px] text-zinc-500 font-mono">Independent Track Isolation</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
          {stages.map((st) => (
            <div key={st.title} className="bg-black/30 border border-white/[0.07] hover:border-white/[0.14] rounded-xl p-4 space-y-1.5 transition-colors">
              <div className="flex items-center justify-between">
                <span className={`text-[10px] font-semibold uppercase tracking-wider font-mono ${st.accent}`}>
                  {st.tag}
                </span>
                <span className="text-[10px] bg-white/[0.05] text-zinc-300 px-1.5 py-0.5 rounded font-mono">
                  {st.dim}
                </span>
              </div>
              <h3 className="font-semibold text-white text-sm font-heading">{st.title}</h3>
              <p className="text-zinc-400 text-[11px] leading-relaxed">{st.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Recent Forensic Audits */}
      <section className="glass-panel rounded-2xl p-5 sm:p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider font-mono">
            Recent Forensic Audits
          </h2>
          <Link to="/history" className="text-xs text-zinc-300 hover:text-white flex items-center space-x-1 font-medium transition-colors">
            <span>View All</span>
            <ArrowUpRight className="w-3.5 h-3.5 text-sky-400" />
          </Link>
        </div>

        {loading ? (
          <p className="text-xs text-zinc-500 py-4 font-mono">Loading audit entries...</p>
        ) : !data || data.items.length === 0 ? (
          <div className="text-center py-10 border border-dashed border-white/[0.08] rounded-xl">
            <Database className="w-7 h-7 text-zinc-600 mx-auto mb-2" />
            <p className="text-xs text-zinc-400">No media audits recorded yet.</p>
            <Link to="/analyze" className="text-xs text-sky-400 hover:text-sky-300 mt-1.5 inline-block font-medium">
              Inspect a video or live feed &rarr;
            </Link>
          </div>
        ) : (
          <div className="divide-y divide-white/[0.06]">
            {data.items.map((item) => (
              <div key={item.id} className="py-3 flex items-center justify-between gap-4 text-xs hover:bg-white/[0.025] px-2.5 rounded-xl transition-colors">
                <div className="flex items-center space-x-3 min-w-0">
                  <span className={`px-2 py-0.5 rounded-md font-semibold font-mono text-[10px] border shrink-0 ${
                    item.prediction === 'INSUFFICIENT_EVIDENCE'
                      ? 'bg-amber-500/10 text-amber-300 border-amber-500/25'
                      : item.prediction === 'FAKE'
                      ? 'bg-rose-500/10 text-rose-400 border-rose-500/25'
                      : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25'
                  }`}>
                    {item.prediction === 'INSUFFICIENT_EVIDENCE' ? 'INSUFFICIENT' : (item.prediction || item.status.toUpperCase())}
                  </span>
                  <div className="min-w-0">
                    <p className="font-medium text-zinc-100 truncate">{item.filename}</p>
                    <p className="text-[11px] text-zinc-500 font-mono">{item.id}</p>
                  </div>
                </div>

                <div className="flex items-center space-x-4 shrink-0">
                  {item.confidence !== null && item.confidence !== undefined && (
                    <span className="text-zinc-300 font-mono hidden sm:inline">
                      {(item.confidence * 100).toFixed(1)}%
                    </span>
                  )}
                  <Link
                    to={`/analyze?id=${item.id}`}
                    className="text-sky-400 hover:text-sky-300 font-medium"
                  >
                    Inspect &rarr;
                  </Link>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};
