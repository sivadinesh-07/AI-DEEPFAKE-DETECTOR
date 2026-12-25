import React from 'react';
import { NavLink } from 'react-router-dom';
import { ShieldCheck, Cpu, WifiOff, RefreshCw, LayoutDashboard, Video, History, FileText, Settings } from 'lucide-react';
import { useBackendStatus } from '../context/BackendStatusContext';
import { getEndpointDisplayUrl } from '../services/api';

export const Navbar: React.FC = () => {
  const { isOnline, isChecking, latencyMs, checkHealth } = useBackendStatus();

  const mobileLinks = [
    { to: '/', label: 'Overview', icon: LayoutDashboard },
    { to: '/analyze', label: 'Audit', icon: Video },
    { to: '/history', label: 'Ledger', icon: History },
    { to: '/reports', label: 'Reports', icon: FileText },
    { to: '/settings', label: 'System', icon: Settings },
  ];

  return (
    <header className="bg-[#09090b]/85 backdrop-blur-xl border-b border-white/[0.08] sticky top-0 z-50">
      <div className="px-4 sm:px-7 h-14 flex items-center justify-between gap-4">
        {/* Brand Mark */}
        <NavLink to="/" className="flex items-center space-x-3 group shrink-0">
          <div className="w-8 h-8 rounded-lg bg-zinc-100 text-zinc-950 flex items-center justify-center shadow-sm group-hover:bg-white transition-colors">
            <ShieldCheck className="w-4 h-4 stroke-[2.4]" />
          </div>
          <div className="flex items-center space-x-2.5">
            <span className="text-sm sm:text-base font-bold tracking-tight text-white font-heading">
              SpectralSense
            </span>
            <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-mono font-medium bg-white/[0.06] text-zinc-300 border border-white/[0.08]">
              Forensics Studio
            </span>
          </div>
        </NavLink>

        {/* Right Telemetry */}
        <div className="flex items-center space-x-2.5 text-xs">
          <div className="hidden lg:flex items-center space-x-2 bg-white/[0.03] px-3 py-1.5 rounded-lg border border-white/[0.07] text-zinc-400">
            <Cpu className="w-3.5 h-3.5 text-sky-400" />
            <span className="text-[11px] font-mono">PyTorch • XNNPACK</span>
          </div>

          {isChecking && !isOnline ? (
            <button
              onClick={() => checkHealth()}
              title="Attempting to establish handshake with inference server..."
              className="flex items-center space-x-2 bg-amber-500/10 text-amber-300 hover:bg-amber-500/15 px-3 py-1.5 rounded-lg border border-amber-500/25 transition-colors cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5 animate-spin text-amber-400" />
              <span className="font-medium text-[11px] font-mono">Connecting...</span>
            </button>
          ) : isOnline ? (
            <button
              onClick={() => checkHealth()}
              title={`Backend operational at ${getEndpointDisplayUrl()} (Round-trip: ${latencyMs ?? 0}ms). Click to ping.`}
              className="flex items-center space-x-2 bg-white/[0.04] hover:bg-white/[0.08] text-zinc-200 px-3 py-1.5 rounded-lg border border-white/[0.08] transition-colors cursor-pointer"
            >
              <span className="w-2 h-2 rounded-full bg-emerald-400" />
              <span className="font-medium text-[11px]">Engine Ready</span>
              {latencyMs !== null && (
                <span className="text-[10px] text-zinc-400 border-l border-white/10 pl-2 font-mono">
                  {latencyMs}ms
                </span>
              )}
            </button>
          ) : (
            <button
              onClick={() => checkHealth()}
              title="FastAPI server disconnected! Click to retry connection."
              className="flex items-center space-x-2 bg-rose-500/10 hover:bg-rose-500/15 text-rose-300 px-3 py-1.5 rounded-lg border border-rose-500/30 transition-colors cursor-pointer"
            >
              <WifiOff className="w-3.5 h-3.5 text-rose-400" />
              <span className="font-medium text-[11px]">Offline</span>
              <span className="text-[10px] text-rose-200 bg-rose-500/20 px-1.5 py-0.5 rounded font-mono">
                Retry
              </span>
            </button>
          )}
        </div>
      </div>

      {/* Responsive Compact Navigation for Mobile */}
      <nav className="flex md:hidden items-center gap-1 px-3 py-2 border-t border-white/[0.06] overflow-x-auto text-xs">
        {mobileLinks.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `flex items-center space-x-1.5 px-2.5 py-1.5 rounded-lg font-medium whitespace-nowrap transition-colors ${
                  isActive
                    ? 'bg-white/[0.1] text-white border border-white/[0.12]'
                    : 'text-zinc-400 hover:text-zinc-200'
                }`
              }
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>
    </header>
  );
};
