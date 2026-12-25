import React, { useState } from 'react';
import { WifiOff, RefreshCw, Copy, Check, Terminal, ChevronDown, ChevronUp, AlertOctagon, CloudOff } from 'lucide-react';
import { useBackendStatus } from '../context/BackendStatusContext';
import { getEndpointDisplayUrl, isRemoteBackendConfigured } from '../services/api';

export const OfflineBanner: React.FC = () => {
  const { isOnline, isChecking, checkHealth } = useBackendStatus();
  const [copied, setCopied] = useState(false);
  const [minimized, setMinimized] = useState(false);

  if (isOnline) {
    return null;
  }

  const isRemote = isRemoteBackendConfigured();
  const startCmd = 'python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000';

  const handleCopy = () => {
    navigator.clipboard.writeText(startCmd);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <aside
      role="alert"
      aria-live="assertive"
      className="bg-[#140e12]/95 border-b border-rose-500/25 text-rose-100 px-4 sm:px-7 py-2.5 backdrop-blur-md sticky top-14 z-40 transition-all"
    >
      <div className="max-w-[1440px] mx-auto flex flex-col md:flex-row items-start md:items-center justify-between gap-3">
        <div className="flex items-start sm:items-center space-x-3">
          <div className="p-1.5 bg-rose-500/15 border border-rose-500/25 rounded-lg text-rose-400 shrink-0 mt-0.5 sm:mt-0">
            {isRemote ? <CloudOff className="w-4 h-4" /> : <WifiOff className="w-4 h-4" />}
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <span className="font-semibold text-white tracking-tight flex items-center gap-1.5 text-xs sm:text-sm font-heading">
                <AlertOctagon className="w-3.5 h-3.5 text-rose-400 inline" />
                Backend Inference Server Disconnected
              </span>
              <span className="bg-rose-500/15 text-rose-300 text-[10px] uppercase tracking-wider font-mono font-medium px-2 py-0.5 rounded-md border border-rose-500/25">
                {isRemote ? 'Remote Offline' : 'Port 8000 Inactive'}
              </span>
            </div>
            {!minimized && (
              <p className="text-[11px] text-zinc-300 mt-0.5 max-w-2xl leading-relaxed">
                {isRemote ? (
                  <>The inference endpoint at <code className="bg-black/40 px-1.5 py-0.5 rounded text-zinc-200 font-mono text-[10px] border border-white/10">{getEndpointDisplayUrl()}</code> is unreachable.</>
                ) : (
                  <>Start the FastAPI backend at <code className="bg-black/40 px-1.5 py-0.5 rounded text-zinc-200 font-mono text-[10px] border border-white/10">{getEndpointDisplayUrl()}</code> to run video audits or live call checks.</>
                )}
              </p>
            )}
          </div>
        </div>

        <div className="flex items-center space-x-2 self-stretch sm:self-auto justify-end">
          {!minimized && !isRemote && (
            <div className="hidden lg:flex items-center space-x-2 bg-black/40 border border-white/10 px-2.5 py-1 rounded-lg text-xs font-mono text-zinc-300">
              <Terminal className="w-3.5 h-3.5 text-sky-400" />
              <span className="truncate max-w-[260px] text-[11px]">{startCmd}</span>
              <button
                onClick={handleCopy}
                title="Copy launch command"
                className="p-1 hover:bg-white/10 text-zinc-400 hover:text-white rounded transition-colors cursor-pointer"
              >
                {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              </button>
            </div>
          )}

          <button
            onClick={() => checkHealth()}
            disabled={isChecking}
            className="px-3 py-1.5 bg-rose-500 hover:bg-rose-400 disabled:bg-rose-800 text-white rounded-lg text-xs font-semibold flex items-center space-x-1.5 transition-colors shrink-0 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isChecking ? 'animate-spin' : ''}`} />
            <span>{isChecking ? 'Checking...' : 'Retry'}</span>
          </button>

          <button
            onClick={() => setMinimized(!minimized)}
            title={minimized ? 'Expand details' : 'Collapse details'}
            className="p-1.5 text-zinc-400 hover:text-white hover:bg-white/10 rounded-lg transition-colors cursor-pointer"
          >
            {minimized ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
          </button>
        </div>
      </div>
    </aside>
  );
};
