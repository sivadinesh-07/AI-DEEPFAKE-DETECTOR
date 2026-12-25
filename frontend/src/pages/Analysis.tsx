import React, { useState, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { VideoUploader } from '../components/VideoUploader';
import { ProcessingProgress } from '../components/ProcessingProgress';
import { PredictionCard } from '../components/PredictionCard';
import { AnalysisCard } from '../components/AnalysisCard';
import { MultiFaceTrackPanel } from '../components/MultiFaceTrackPanel';
import { TimelineChart } from '../components/TimelineChart';
import { HeatmapViewer } from '../components/HeatmapViewer';
import { FrameGallery } from '../components/FrameGallery';
import { WebcamMonitor } from '../components/WebcamMonitor';
import { api } from '../services/api';
import type { AnalysisResult } from '../types/analysis';
import { AlertTriangle, RefreshCw, WifiOff, UploadCloud, Camera } from 'lucide-react';
import { useBackendStatus } from '../context/BackendStatusContext';

export const Analysis: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const queryId = searchParams.get('id');
  const queryMode = searchParams.get('mode');

  const [mode, setMode] = useState<'upload' | 'webcam'>(
    queryMode === 'webcam' && !queryId ? 'webcam' : 'upload'
  );
  const [analysisId, setAnalysisId] = useState<string | null>(queryId);
  const { isOnline, checkHealth } = useBackendStatus();
  const [status, setStatus] = useState<string>('idle');
  const [stage, setStage] = useState<string>('initializing');
  const [progress, setProgress] = useState<number>(0);
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [selectedTrackId, setSelectedTrackId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Poll status when job is active
  useEffect(() => {
    if (!analysisId || status === 'completed' || status === 'failed') return;

    const interval = setInterval(async () => {
      try {
        const job = await api.getStatus(analysisId);
        setStatus(job.status);
        setStage(job.stage);
        setProgress(job.progress);

        if (job.status === 'completed') {
          clearInterval(interval);
          const finalRes = await api.getResult(analysisId);
          setResult(finalRes);
          setSelectedTrackId(finalRes.multi_face?.primary_track_id ?? finalRes.tracks?.[0]?.track_id ?? null);
        } else if (job.status === 'failed') {
          clearInterval(interval);
          setError(job.error_message || 'Pipeline execution failed.');
        }
      } catch (err: unknown) {
        console.error('Polling error:', err);
      }
    }, 1200);

    return () => clearInterval(interval);
  }, [analysisId, status]);

  // Load existing analysis if ID in URL
  useEffect(() => {
    if (queryId) {
      setMode('upload');
      setAnalysisId(queryId);
      api.getResult(queryId)
        .then((res) => {
          setResult(res);
          setStatus(res.status);
          setSelectedTrackId(res.multi_face?.primary_track_id ?? res.tracks?.[0]?.track_id ?? null);
        })
        .catch((err) => {
          console.error(err);
          setError('Could not load analysis with specified ID.');
        });
    }
  }, [queryId]);

  const handleStartAnalysis = async (file: File) => {
    setError(null);
    setResult(null);
    setSelectedTrackId(null);
    setStatus('uploading');
    setStage('uploading');
    setProgress(5);

    try {
      const res = await api.uploadVideo(file, (percent) => {
        setProgress(Math.min(percent, 20));
      });
      setAnalysisId(res.analysis_id);
      setStatus('processing');
    } catch (err: unknown) {
      setStatus('failed');
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || 'Failed to upload video.');
    }
  };

  const handleReset = () => {
    setAnalysisId(null);
    setStatus('idle');
    setStage('initializing');
    setProgress(0);
    setResult(null);
    setSelectedTrackId(null);
    setError(null);
    if (queryId) {
      setSearchParams({});
    }
  };

  const handleModeChange = (nextMode: 'upload' | 'webcam') => {
    if (nextMode === mode) return;
    setMode(nextMode);
    if (nextMode === 'webcam' && queryId) {
      handleReset();
    }
  };

  return (
    <div className="space-y-6 animate-fadeIn">
      {/* Workspace Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2.5">
            <h1 className="text-2xl font-bold text-white tracking-tight font-heading">
              Forensic Analysis Workspace
            </h1>
            <span className="px-2 py-0.5 rounded-md text-[10px] font-mono font-medium bg-white/[0.06] text-zinc-300 border border-white/[0.08]">
              MULTIMODAL v2
            </span>
          </div>
          <p className="text-xs text-zinc-400 mt-1">
            Deepfake video audit, multi-face tracking &amp; low-latency live call verification
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Upload / Webcam Mode Switcher */}
          <div className="flex items-center bg-[#111115] p-1 rounded-xl border border-white/[0.08] text-xs font-mono">
            <button
              type="button"
              onClick={() => handleModeChange('upload')}
              className={`px-3.5 py-2 rounded-lg font-medium transition-colors flex items-center space-x-1.5 cursor-pointer ${
                mode === 'upload'
                  ? 'bg-zinc-100 text-zinc-950 font-semibold shadow-xs'
                  : 'text-zinc-400 hover:text-white'
              }`}
            >
              <UploadCloud className="w-3.5 h-3.5" />
              <span>Upload Video</span>
            </button>
            <button
              type="button"
              onClick={() => handleModeChange('webcam')}
              className={`px-3.5 py-2 rounded-lg font-medium transition-colors flex items-center space-x-1.5 cursor-pointer ${
                mode === 'webcam'
                  ? 'bg-zinc-100 text-zinc-950 font-semibold shadow-xs'
                  : 'text-zinc-400 hover:text-white'
              }`}
            >
              <Camera className="w-3.5 h-3.5" />
              <span>Live Call / Webcam</span>
            </button>
          </div>

          {mode === 'upload' && result && (
            <button
              onClick={handleReset}
              className="px-4 py-2 bg-white/[0.05] hover:bg-white/[0.1] text-zinc-200 hover:text-white rounded-xl text-xs font-medium flex items-center space-x-2 transition-colors border border-white/[0.09] cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5 text-sky-400" />
              <span>Audit Another Video</span>
            </button>
          )}
        </div>
      </div>

      {error && mode === 'upload' && (
        <div className="bg-rose-500/10 border border-rose-500/25 text-rose-200 p-4 rounded-xl flex items-center space-x-3 text-xs">
          <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Offline Alert when trying to analyze */}
      {!isOnline && ((mode === 'upload' && status === 'idle' && !result) || mode === 'webcam') && (
        <div className="glass-panel border-rose-500/25 text-zinc-200 p-4 rounded-2xl flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 text-xs">
          <div className="flex items-center space-x-3">
            <div className="p-2 bg-rose-500/15 rounded-xl text-rose-400 shrink-0">
              <WifiOff className="w-4 h-4" />
            </div>
            <div>
              <p className="font-semibold text-white text-sm">Backend Engine Offline</p>
              <p className="text-zinc-400 text-[11px] mt-0.5">Video uploads and live call checks require the FastAPI engine.</p>
            </div>
          </div>
          <button
            onClick={() => checkHealth()}
            className="px-3.5 py-2 bg-rose-500 hover:bg-rose-400 text-white font-semibold rounded-xl shrink-0 transition-colors cursor-pointer"
          >
            Ping Server
          </button>
        </div>
      )}

      {/* Live Webcam View */}
      {mode === 'webcam' && <WebcamMonitor disabled={!isOnline} />}

      {/* Upload View */}
      {mode === 'upload' && status === 'idle' && !result && (
        <VideoUploader onAnalyze={handleStartAnalysis} disabled={!isOnline} />
      )}

      {/* Live Processing View */}
      {mode === 'upload' && (status === 'uploading' || status === 'processing') && (
        <ProcessingProgress stage={stage} progress={progress} />
      )}

      {/* Results View */}
      {mode === 'upload' && result && (() => {
        const tracks = result.tracks || [];
        const activeTrack = tracks.find((t) => t.track_id === selectedTrackId) || null;
        const useTrackScope = activeTrack !== null;

        const scopedResult: AnalysisResult = useTrackScope && activeTrack.status === 'evaluated'
          ? {
              ...result,
              spatial: { score: activeTrack.spatial.score ?? result.spatial.score },
              temporal: { score: activeTrack.temporal.score ?? result.temporal.score },
              facial_behavior: activeTrack.facial_behavior || result.facial_behavior,
              timeline: activeTrack.timeline,
              heatmaps: activeTrack.heatmaps,
              all_frames: activeTrack.all_frames,
              suspicious_frames: activeTrack.suspicious_frames,
            }
          : result;

        const rawAllFrames = useTrackScope ? activeTrack.all_frames : result.all_frames;
        const rawHeatmaps = useTrackScope ? activeTrack.heatmaps : result.heatmaps;
        const rawTimeline = useTrackScope ? activeTrack.timeline : result.timeline;
        const rawSuspicious = useTrackScope ? activeTrack.suspicious_frames : result.suspicious_frames;

        const allFrames = (rawAllFrames && rawAllFrames.length > 0)
          ? rawAllFrames
          : (rawHeatmaps || []).map((h) => ({
              frame: h.frame,
              timestamp: h.timestamp,
              anomaly_score: h.anomaly_score,
              is_suspicious: h.anomaly_score >= 0.45,
              status: h.anomaly_score >= 0.45 ? 'Suspicious' : 'Normal',
              frame_url: h.image_url,
              heatmap_url: h.image_url,
            }));

        const activePrediction = useTrackScope ? activeTrack.prediction : result.prediction;
        const thresholdSuspicious = allFrames.filter((f) => f.is_suspicious || f.anomaly_score >= 0.45);
        const suspiciousFrames = (rawSuspicious && rawSuspicious.length > 0)
          ? rawSuspicious
          : (thresholdSuspicious.length > 0
              ? thresholdSuspicious
              : (activePrediction === 'FAKE'
                  ? [...allFrames]
                      .sort((a, b) => (b.heatmap_url ? 1 : 0) - (a.heatmap_url ? 1 : 0) || b.anomaly_score - a.anomaly_score)
                      .slice(0, 3)
                  : []));

        return (
          <div className="space-y-8 animate-fadeIn">
            {/* Verdict Card */}
            <PredictionCard result={result} />

            {/* Multi-Face Track Selector & Breakdown */}
            {tracks.length > 0 && (
              <MultiFaceTrackPanel
                tracks={tracks}
                multiFace={result.multi_face}
                sceneCuts={result.scene_cuts}
                selectedTrackId={selectedTrackId}
                onSelectTrack={setSelectedTrackId}
              />
            )}

            {/* Insufficient Evidence Notice for selected short/low-quality track */}
            {activeTrack && activeTrack.status === 'insufficient_evidence' && (
              <div className="bg-amber-500/10 border border-amber-500/30 rounded-2xl p-4 text-xs text-amber-200 flex items-start space-x-3">
                <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold text-amber-300">
                    Track #{activeTrack.track_id}: Insufficient evidence
                  </p>
                  <p className="mt-0.5 text-amber-200/90">
                    {activeTrack.insufficient_reason || 'Track did not meet minimum valid frame or quality requirements for temporal scoring.'}
                  </p>
                </div>
              </div>
            )}

            {/* Multimodal Radar & Sub-Score Cards */}
            {(!activeTrack || activeTrack.status === 'evaluated') && (
              <AnalysisCard result={scopedResult} />
            )}

            {/* Suspicious Frame Localization Gallery */}
            <FrameGallery
              frames={allFrames}
              suspiciousFrames={suspiciousFrames}
            />

            {/* Temporal Anomaly Timeline */}
            {rawTimeline && rawTimeline.length > 0 && (
              <TimelineChart timeline={rawTimeline} />
            )}

            {/* Grad-CAM Heatmap Viewer */}
            {rawHeatmaps && rawHeatmaps.length > 0 && (
              <HeatmapViewer heatmaps={rawHeatmaps} />
            )}
          </div>
        );
      })()}
    </div>
  );
};
