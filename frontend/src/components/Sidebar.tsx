import React from 'react';
import { NavLink } from 'react-router-dom';
import { LayoutDashboard, Video, History, FileText, Settings, Layers } from 'lucide-react';

export const Sidebar: React.FC = () => {
  const navSections = [
    {
      title: 'Workspace',
      items: [
        { to: '/', label: 'Overview', icon: LayoutDashboard },
        { to: '/analyze', label: 'Inspect Media', icon: Video },
      ],
    },
    {
      title: 'Evidence',
      items: [
        { to: '/history', label: 'Audit Ledger', icon: History },
        { to: '/reports', label: 'PDF Dossiers', icon: FileText },
      ],
    },
    {
      title: 'System',
      items: [
        { to: '/settings', label: 'Models & Health', icon: Settings },
      ],
    },
  ];

  return (
    <aside className="hidden md:flex w-60 bg-[#0b0b0e] border-r border-white/[0.07] p-4 flex-col justify-between shrink-0 z-20">
      <div className="space-y-6">
        {navSections.map((section, sIdx) => (
          <div key={sIdx} className="space-y-1">
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-widest text-zinc-500 font-mono">
              {section.title}
            </div>
            {section.items.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `group flex items-center space-x-2.5 px-3 py-2 rounded-xl text-[13px] font-medium transition-colors border ${
                      isActive
                        ? 'bg-white/[0.08] text-white border-white/[0.1] shadow-xs'
                        : 'border-transparent text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.04]'
                    }`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon
                        className={`w-4 h-4 transition-colors ${
                          isActive ? 'text-sky-400' : 'text-zinc-500 group-hover:text-zinc-300'
                        }`}
                      />
                      <span className="truncate">{item.label}</span>
                    </>
                  )}
                </NavLink>
              );
            })}
          </div>
        ))}
      </div>

      {/* Minimalist Pipeline Spec Footer */}
      <div className="bg-white/[0.025] border border-white/[0.07] p-3.5 rounded-xl text-xs space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <Layers className="w-3.5 h-3.5 text-sky-400" />
            <span className="text-zinc-200 font-semibold text-xs">Forensic Stack</span>
          </div>
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
        </div>

        <p className="text-[11px] leading-relaxed text-zinc-400">
          EfficientNet-B4, 2D-FFT, Bi-LSTM, Wav2Vec 2.0 &amp; 468-pt Mesh
        </p>

        <div className="pt-2 border-t border-white/[0.07] flex items-center justify-between text-[10px] font-mono text-zinc-400">
          <span>Active Streams</span>
          <span className="text-zinc-200 font-semibold">5 Modalities</span>
        </div>
      </div>
    </aside>
  );
};
