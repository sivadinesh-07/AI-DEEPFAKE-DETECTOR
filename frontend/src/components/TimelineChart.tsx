import React from 'react';
import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, Tooltip, ReferenceLine } from 'recharts';
import type { TimelineItem } from '../types/analysis';
import { Activity } from 'lucide-react';

interface TimelineChartProps {
  timeline: TimelineItem[];
  onSeek?: (timestamp: number) => void;
  selectedTimestamp?: number;
}

export const TimelineChart: React.FC<TimelineChartProps> = ({ timeline, onSeek, selectedTimestamp }) => {
  const chartData = timeline.map((item) => ({
    frame: item.frame,
    timestamp: item.timestamp,
    timeLabel: `${item.timestamp.toFixed(2)}s`,
    anomaly: Math.round(item.anomaly_score * 100),
  }));

  const handleClick = (data: { activeTooltipIndex?: number | string | null }) => {
    if (!onSeek || data?.activeTooltipIndex === undefined || data.activeTooltipIndex === null) {
      return;
    }
    const idx = Number(data.activeTooltipIndex);
    if (!Number.isNaN(idx) && chartData[idx]) {
      onSeek(chartData[idx].timestamp);
    }
  };

  return (
    <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-white flex items-center space-x-2 font-heading">
            <Activity className="w-4 h-4 text-sky-400" />
            <span>Temporal Anomaly Sequence Timeline</span>
          </h3>
          <p className="text-xs text-zinc-400 mt-0.5">
            Inter-frame manipulation risk across sampled keyframes
          </p>
        </div>

        <div className="flex items-center space-x-4 text-xs font-mono">
          <div className="flex items-center space-x-1.5">
            <span className="w-2 h-2 rounded-full bg-rose-500" />
            <span className="text-zinc-400">Threshold (&gt;50%)</span>
          </div>
          <div className="flex items-center space-x-1.5">
            <span className="w-2 h-2 rounded-full bg-sky-400" />
            <span className="text-zinc-400">Anomaly %</span>
          </div>
        </div>
      </div>

      <div className="w-full h-56">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={chartData} onClick={handleClick} className="cursor-pointer">
            <defs>
              <linearGradient id="cyberAnomalyGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.32} />
                <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.0} />
              </linearGradient>
            </defs>
            <XAxis
              dataKey="timeLabel"
              stroke="#3f3f46"
              tick={{ fontSize: 11, fill: '#a1a1aa', fontFamily: 'JetBrains Mono' }}
            />
            <YAxis
              domain={[0, 100]}
              stroke="#3f3f46"
              tick={{ fontSize: 11, fill: '#a1a1aa', fontFamily: 'JetBrains Mono' }}
              unit="%"
            />
            <ReferenceLine y={50} stroke="#f43f5e" strokeDasharray="3 3" strokeWidth={1.5} />
            {selectedTimestamp !== undefined && (
              <ReferenceLine x={`${selectedTimestamp.toFixed(2)}s`} stroke="#38bdf8" strokeWidth={2} />
            )}
            <Tooltip
              contentStyle={{
                backgroundColor: '#111115',
                border: '1px solid rgba(255, 255, 255, 0.12)',
                borderRadius: '10px',
                fontSize: '11px',
                color: '#f4f4f5',
                fontFamily: 'JetBrains Mono',
              }}
              formatter={(val) => [`${val ?? 0}% Anomaly`, 'Residual']}
              labelFormatter={(label) => `Timestamp: ${String(label)}`}
            />
            <Area
              type="monotone"
              dataKey="anomaly"
              stroke="#38bdf8"
              strokeWidth={2}
              fillOpacity={1}
              fill="url(#cyberAnomalyGradient)"
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};
