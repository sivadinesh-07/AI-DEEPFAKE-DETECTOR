import React, { useEffect, useState } from 'react';
import { FileText, Download } from 'lucide-react';
import { api } from '../services/api';
import type { HistoryItem } from '../types/analysis';
import { useBackendStatus } from '../context/BackendStatusContext';

export const Reports: React.FC = () => {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const { isOnline } = useBackendStatus();

  useEffect(() => {
    if (isOnline) {
      setLoading(true);
      api.getHistory(0, 50)
        .then((res) => setItems(res.items.filter((i) => i.status === 'completed')))
        .catch((err) => console.error(err))
        .finally(() => setLoading(false));
    }
  }, [isOnline]);

  return (
    <div className="space-y-6 animate-fadeIn">
      <div>
        <div className="flex items-center space-x-2.5">
          <h1 className="text-2xl font-bold text-white tracking-tight font-heading">
            Forensic Investigation Dossiers
          </h1>
          <span className="px-2 py-0.5 rounded-md text-[10px] font-mono font-medium bg-white/[0.06] text-zinc-300 border border-white/[0.08]">
            PDF EXPORT
          </span>
        </div>
        <p className="text-xs text-zinc-400 mt-1">
          Download compiled forensic reports containing Grad-CAM overlays, track verdicts, and suspicious frame logs
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {loading ? (
          <p className="text-xs text-zinc-400 py-6 font-mono">Loading dossiers...</p>
        ) : items.length === 0 ? (
          <div className="col-span-full text-center py-14 glass-panel border border-dashed border-white/[0.1] rounded-2xl">
            <FileText className="w-9 h-9 text-zinc-600 mx-auto mb-2" />
            <p className="text-xs text-zinc-300 font-medium">No completed dossiers yet.</p>
            <p className="text-[11px] text-zinc-500 mt-1">Run an analysis on any video to generate exportable PDF reports.</p>
          </div>
        ) : (
          items.map((item) => {
            const isFake = item.prediction === 'FAKE';
            const isInsufficient = item.prediction === 'INSUFFICIENT_EVIDENCE';
            return (
              <div
                key={item.id}
                className="glass-card rounded-2xl p-5 flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <span className="text-[11px] font-mono text-zinc-400 bg-black/40 px-2 py-0.5 rounded border border-white/[0.07]">
                      {item.id}
                    </span>
                    <span className={`px-2 py-0.5 rounded-md text-[10px] font-semibold font-mono border ${
                      isInsufficient
                        ? 'bg-amber-500/10 text-amber-300 border-amber-500/25'
                        : isFake
                        ? 'bg-rose-500/10 text-rose-400 border-rose-500/25'
                        : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25'
                    }`}>
                      {isInsufficient ? 'INSUFFICIENT' : item.prediction}
                    </span>
                  </div>

                  <h3 className="text-sm font-semibold text-white truncate mb-1 font-heading">{item.filename}</h3>
                  <p className="text-xs text-zinc-400 font-mono">
                    Certainty: <strong className="text-zinc-200">{item.confidence !== null && item.confidence !== undefined ? `${(item.confidence * 100).toFixed(1)}%` : '—'}</strong>
                  </p>
                </div>

                <div className="mt-5 pt-3.5 border-t border-white/[0.07]">
                  <a
                    href={api.getReportUrl(item.id)}
                    target="_blank"
                    rel="noreferrer"
                    className="w-full py-2 bg-zinc-100 hover:bg-white text-zinc-950 rounded-xl text-xs font-semibold flex items-center justify-center space-x-2 transition-colors cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Download PDF Dossier</span>
                  </a>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
