import React from 'react';
import { ResponsiveContainer, RadarChart, PolarGrid, PolarAngleAxis, Radar, Tooltip } from 'recharts';
import { Eye, Mic, Film, Sparkles, Smile } from 'lucide-react';
import type { AnalysisResult } from '../types/analysis';

interface AnalysisCardProps {
  result: AnalysisResult;
}

export const AnalysisCard: React.FC<AnalysisCardProps> = ({ result }) => {
  const radarData = [
    { subject: 'Spatial', score: Math.round(result.spatial.score * 100) },
    { subject: 'Temporal', score: Math.round(result.temporal.score * 100) },
    { subject: 'Audio', score: Math.round(result.audio.score * 100) },
    { subject: 'Lip-Sync', score: Math.round((1.0 - result.sync.score) * 100) },
    { subject: 'Behavior', score: Math.round(((result.facial_behavior.blink + result.facial_behavior.gaze + result.facial_behavior.lip) / 3) * 100) },
  ];

  const metrics = [
    {
      title: 'Spatial Texture',
      desc: 'EfficientNet-B4 + 2D FFT Azimuthal Spectrum',
      score: result.spatial.score,
      icon: Eye,
      status: result.spatial.score > 0.5 ? 'Anomalous' : 'Nominal',
      color: result.spatial.score > 0.5 ? 'text-rose-400' : 'text-sky-400',
      bgColor: result.spatial.score > 0.5 ? 'bg-rose-500' : 'bg-sky-400',
    },
    {
      title: 'Temporal Dynamics',
      desc: 'Bi-LSTM Inter-Frame Consistency & Jitter',
      score: result.temporal.score,
      icon: Film,
      status: result.temporal.score > 0.5 ? 'Anomalous' : 'Continuous',
      color: result.temporal.score > 0.5 ? 'text-rose-400' : 'text-sky-400',
      bgColor: result.temporal.score > 0.5 ? 'bg-rose-500' : 'bg-sky-400',
    },
    {
      title: 'Acoustic Phonetics',
      desc: 'Wav2Vec 2.0 Speech Representation',
      score: result.audio.score,
      icon: Mic,
      status: result.audio.score > 0.5 ? 'Anomalous' : 'Authentic',
      color: result.audio.score > 0.5 ? 'text-rose-400' : 'text-sky-400',
      bgColor: result.audio.score > 0.5 ? 'bg-rose-500' : 'bg-sky-400',
    },
    {
      title: 'Lip-Sync Alignment',
      desc: `Status: ${result.sync.status.replace('_', ' ')}`,
      score: result.sync.score,
      icon: Sparkles,
      status: result.sync.status === 'consistent' ? 'In-Sync' : 'Mismatch',
      color: result.sync.status === 'consistent' ? 'text-emerald-400' : 'text-rose-400',
      bgColor: result.sync.status === 'consistent' ? 'bg-emerald-400' : 'bg-rose-500',
    },
    {
      title: 'Facial Mesh Biometrics',
      desc: `EAR: ${result.facial_behavior.mean_ear.toFixed(2)} | MAR: ${result.facial_behavior.mean_mar.toFixed(2)}`,
      score: (result.facial_behavior.blink + result.facial_behavior.gaze + result.facial_behavior.lip) / 3,
      icon: Smile,
      status: '468 Mesh',
      color: 'text-zinc-300',
      bgColor: 'bg-zinc-300',
    },
  ];

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
      <div className="lg:col-span-2 grid grid-cols-1 sm:grid-cols-2 gap-3.5">
        {metrics.map((m, idx) => {
          const Icon = m.icon;
          const pct = Math.round(m.score * 100);

          return (
            <div key={idx} className="glass-card rounded-2xl p-4 sm:p-5 flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between mb-2">
                  <div className="flex items-center space-x-2.5">
                    <div className="p-2 rounded-lg bg-white/[0.04] border border-white/[0.08] text-sky-400">
                      <Icon className="w-4 h-4" />
                    </div>
                    <h3 className="text-xs font-semibold text-white font-heading">{m.title}</h3>
                  </div>
                  <span className={`text-[11px] font-semibold font-mono ${m.color}`}>{m.status}</span>
                </div>
                <p className="text-[11px] text-zinc-400 leading-relaxed font-mono">{m.desc}</p>
              </div>

              <div className="mt-4">
                <div className="flex items-center justify-between text-xs mb-1.5 font-mono">
                  <span className="text-zinc-500 text-[10px] uppercase">Index</span>
                  <span className="font-semibold text-zinc-200">{pct}%</span>
                </div>
                <div className="w-full bg-black/40 rounded-full h-1.5 overflow-hidden border border-white/[0.06]">
                  <div
                    className={`${m.bgColor} h-full rounded-full transition-all duration-500`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Anomaly Signature Chart */}
      <div className="glass-panel rounded-2xl p-5 flex flex-col items-center justify-center">
        <div className="self-start mb-1">
          <h3 className="text-xs font-semibold text-zinc-200 uppercase tracking-wider font-mono">
            Anomaly Signature
          </h3>
          <p className="text-[11px] text-zinc-500 font-mono mt-0.5">5-axis distribution</p>
        </div>

        <div className="w-full h-60">
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart cx="50%" cy="50%" outerRadius="70%" data={radarData}>
              <PolarGrid stroke="#27272a" />
              <PolarAngleAxis
                dataKey="subject"
                stroke="#52525b"
                tick={{ fill: '#a1a1aa', fontSize: 11, fontFamily: 'JetBrains Mono' }}
              />
              <Radar
                name="Anomaly %"
                dataKey="score"
                stroke="#38bdf8"
                fill="#38bdf8"
                fillOpacity={0.2}
                strokeWidth={2}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#111115',
                  border: '1px solid rgba(255, 255, 255, 0.12)',
                  borderRadius: '10px',
                  fontSize: '11px',
                  color: '#f4f4f5',
                  fontFamily: 'JetBrains Mono',
                }}
              />
            </RadarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
};
