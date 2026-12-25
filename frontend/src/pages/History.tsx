import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Download, Trash2, Eye, Search, Database } from 'lucide-react';
import { api, resolveMediaUrl } from '../services/api';
import type { HistoryItem } from '../types/analysis';
import { useBackendStatus } from '../context/BackendStatusContext';

export const History: React.FC = () => {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [filterType, setFilterType] = useState<'all' | 'fake' | 'real'>('all');
  const { isOnline } = useBackendStatus();

  const loadHistory = () => {
    setLoading(true);
    api.getHistory(0, 100)
      .then((res) => setItems(res.items))
      .catch((err) => console.error(err))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (isOnline) {
      loadHistory();
    }
  }, [isOnline]);

  const handleDelete = async (id: string) => {
    if (window.confirm(`Are you sure you want to purge audit record ${id}?`)) {
      try {
        await api.deleteAnalysis(id);
        setItems((prev) => prev.filter((item) => item.id !== id));
      } catch (err) {
        console.error('Delete error:', err);
      }
    }
  };

  const filtered = items
    .filter((i) => {
      if (filterType === 'fake') return i.prediction === 'FAKE';
      if (filterType === 'real') return i.prediction === 'REAL';
      return true;
    })
    .filter((i) =>
      i.filename.toLowerCase().includes(search.toLowerCase()) ||
      i.id.toLowerCase().includes(search.toLowerCase())
    );

  return (
    <div className="space-y-6 animate-fadeIn">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white tracking-tight font-heading">
            Forensic Audit Ledger
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Indexed media verification logs, inference timings &amp; downloadable PDF dossiers
          </p>
        </div>

        {/* Search & Filter Controls */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search filename or ID..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9 pr-3.5 py-2 bg-[#111115] border border-white/[0.08] rounded-xl text-xs text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-sky-500/60 w-56 sm:w-64 transition-colors font-mono"
            />
          </div>

          <div className="flex items-center bg-[#111115] p-1 rounded-xl border border-white/[0.08] text-xs font-mono">
            <button
              onClick={() => setFilterType('all')}
              className={`px-3 py-1.5 rounded-lg font-medium transition-colors cursor-pointer ${
                filterType === 'all' ? 'bg-zinc-100 text-zinc-950 font-semibold' : 'text-zinc-400 hover:text-white'
              }`}
            >
              All
            </button>
            <button
              onClick={() => setFilterType('fake')}
              className={`px-3 py-1.5 rounded-lg font-medium transition-colors cursor-pointer ${
                filterType === 'fake' ? 'bg-rose-500 text-white' : 'text-zinc-400 hover:text-white'
              }`}
            >
              Fake
            </button>
            <button
              onClick={() => setFilterType('real')}
              className={`px-3 py-1.5 rounded-lg font-medium transition-colors cursor-pointer ${
                filterType === 'real' ? 'bg-emerald-500 text-zinc-950 font-semibold' : 'text-zinc-400 hover:text-white'
              }`}
            >
              Real
            </button>
          </div>
        </div>
      </div>

      <div className="glass-panel rounded-2xl overflow-hidden">
        {loading ? (
          <div className="p-10 text-center text-xs text-zinc-400 font-mono">
            Loading forensic ledger...
          </div>
        ) : filtered.length === 0 ? (
          <div className="p-12 text-center text-xs text-zinc-400">
            <Database className="w-8 h-8 text-zinc-600 mx-auto mb-2" />
            <p className="text-zinc-300">No media audit records match your query.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-black/30 border-b border-white/[0.07] text-zinc-500 uppercase tracking-wider font-semibold text-[10px] font-mono">
                <tr>
                  <th className="px-5 py-3.5">Audit ID</th>
                  <th className="px-5 py-3.5">Media Filename</th>
                  <th className="px-5 py-3.5">Verdict</th>
                  <th className="px-5 py-3.5">Certainty</th>
                  <th className="px-5 py-3.5">Duration</th>
                  <th className="px-5 py-3.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06]">
                {filtered.map((item) => {
                  const isFake = item.prediction === 'FAKE';
                  const isInsufficient = item.prediction === 'INSUFFICIENT_EVIDENCE';
                  return (
                    <tr key={item.id} className="hover:bg-white/[0.025] transition-colors">
                      <td className="px-5 py-3.5 font-mono font-medium text-sky-400">{item.id}</td>
                      <td className="px-5 py-3.5 font-medium text-zinc-100 truncate max-w-xs">{item.filename}</td>
                      <td className="px-5 py-3.5">
                        <span className={`px-2 py-0.5 rounded-md text-[10px] font-semibold font-mono border ${
                          isInsufficient
                            ? 'bg-amber-500/10 text-amber-300 border-amber-500/25'
                            : isFake
                            ? 'bg-rose-500/10 text-rose-400 border-rose-500/25'
                            : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25'
                        }`}>
                          {isInsufficient ? 'INSUFFICIENT EVIDENCE' : (item.prediction || item.status.toUpperCase())}
                        </span>
                      </td>
                      <td className="px-5 py-3.5 font-mono font-medium text-zinc-200">
                        {item.confidence !== null && item.confidence !== undefined ? `${(item.confidence * 100).toFixed(1)}%` : '—'}
                      </td>
                      <td className="px-5 py-3.5 text-zinc-400 font-mono">
                        {item.processing_time ? `${item.processing_time}s` : '—'}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="flex items-center justify-end space-x-1.5">
                          <Link
                            to={`/analyze?id=${item.id}`}
                            className="p-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.1] text-zinc-300 hover:text-white border border-white/[0.08] transition-colors cursor-pointer"
                            title="Inspect Analysis"
                          >
                            <Eye className="w-3.5 h-3.5" />
                          </Link>
                          {item.report_url && (
                            <a
                              href={resolveMediaUrl(item.report_url)}
                              target="_blank"
                              rel="noreferrer"
                              className="p-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.1] text-sky-400 border border-white/[0.08] transition-colors"
                              title="Download PDF Dossier"
                            >
                              <Download className="w-3.5 h-3.5" />
                            </a>
                          )}
                          <button
                            onClick={() => handleDelete(item.id)}
                            className="p-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/20 transition-colors cursor-pointer"
                            title="Purge Record"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
