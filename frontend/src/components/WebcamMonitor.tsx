import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Camera,
  CameraOff,
  Monitor,
  Play,
  Square,
  RotateCcw,
  AlertTriangle,
  Activity,
  Clock,
  Users,
  Eye,
  Scissors,
  Info,
  Zap,
} from 'lucide-react';
import { api, resolveMediaUrl } from '../services/api';
import type {
  LiveInputSource,
  LiveLatencyMode,
  SceneCutEvent,
  WebcamEvidenceEvent,
  WebcamMetrics,
  WebcamSessionStateName,
  WebcamTrackState,
} from '../types/analysis';
import {
  formatTrackOverlayText,
  getCaptureWidthMax,
  mapCameraError,
  shouldDisplayTemporalScore,
  TEMPORAL_WINDOW_TARGET,
} from '../utils/webcamController';
import { HeatmapViewer } from './HeatmapViewer';

interface WebcamMonitorProps {
  disabled?: boolean;
}

const EMPTY_METRICS: WebcamMetrics = {
  processing_fps: null,
  tracking_fps: null,
  feature_fps: null,
  backend_latency_ms: null,
  inference_ms: null,
  detector_ms: null,
  processed_frames: 0,
  feature_frames: 0,
  dropped_frames: 0,
  dropped_queue_frames: 0,
  dropped_timestamp_frames: 0,
  elapsed_seconds: 0,
  resolution: null,
};

const STATE_BADGE_MAP: Record<WebcamSessionStateName, { label: string; className: string }> = {
  ready: {
    label: 'Ready',
    className: 'bg-white/[0.06] text-zinc-200 border-white/[0.1]',
  },
  collecting_frames: {
    label: 'Collecting frames',
    className: 'bg-amber-500/10 text-amber-300 border-amber-500/25',
  },
  analyzing: {
    label: 'Analyzing',
    className: 'bg-sky-500/10 text-sky-300 border-sky-500/30',
  },
  stopped: {
    label: 'Stopped',
    className: 'bg-white/[0.06] text-zinc-300 border-white/[0.1]',
  },
  error: {
    label: 'Error',
    className: 'bg-rose-500/10 text-rose-300 border-rose-500/30',
  },
};

export const WebcamMonitor: React.FC<WebcamMonitorProps> = ({ disabled }) => {
  const [inputSource, setInputSource] = useState<LiveInputSource>('video_call');
  const [latencyMode, setLatencyMode] = useState<LiveLatencyMode>('low_latency');
  const [videoDevices, setVideoDevices] = useState<MediaDeviceInfo[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');

  const [sessionState, setSessionState] = useState<WebcamSessionStateName>('ready');
  const [isActive, setIsActive] = useState(false);
  const [isTransitioning, setIsTransitioning] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [tracks, setTracks] = useState<WebcamTrackState[]>([]);
  const [finalizedTracks, setFinalizedTracks] = useState<WebcamTrackState[]>([]);
  const [evidenceEvents, setEvidenceEvents] = useState<WebcamEvidenceEvent[]>([]);
  const [sceneCuts, setSceneCuts] = useState<SceneCutEvent[]>([]);
  const [metrics, setMetrics] = useState<WebcamMetrics>(EMPTY_METRICS);
  const [e2eLatencyMs, setE2eLatencyMs] = useState<number | null>(null);
  const [clientSkippedFrames, setClientSkippedFrames] = useState(0);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const captureCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const streamRef = useRef<MediaStream | null>(null);
  const sessionIdRef = useRef<string | null>(null);
  const isRunningRef = useRef(false);
  const inFlightRef = useRef(false);
  const abortControllerRef = useRef<AbortController | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const frameIdxRef = useRef(0);
  const sessionStartPerfRef = useRef(0);
  const latestTracksRef = useRef<WebcamTrackState[]>([]);
  const activeSourceRef = useRef<LiveInputSource>('video_call');
  const trackEndedHandlerRef = useRef<(() => void) | null>(null);

  const refreshVideoDevices = useCallback(async () => {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const cams = devices.filter((d) => d.kind === 'videoinput');
      setVideoDevices(cams);
    } catch {
      // ignore enumeration errors
    }
  }, []);

  useEffect(() => {
    void refreshVideoDevices();
    if (!navigator.mediaDevices?.addEventListener) return;
    const onChange = () => void refreshVideoDevices();
    navigator.mediaDevices.addEventListener('devicechange', onChange);
    return () => {
      navigator.mediaDevices.removeEventListener('devicechange', onChange);
    };
  }, [refreshVideoDevices]);

  const releaseLocalMedia = useCallback(() => {
    if (rafIdRef.current !== null) {
      window.cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    inFlightRef.current = false;
    isRunningRef.current = false;

    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        try {
          if (trackEndedHandlerRef.current) {
            track.removeEventListener('ended', trackEndedHandlerRef.current);
          }
          track.stop();
        } catch {
          // ignore
        }
      }
      streamRef.current = null;
    }
    trackEndedHandlerRef.current = null;
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  const drawOverlay = useCallback((currentTracks: WebcamTrackState[]) => {
    const video = videoRef.current;
    const canvas = overlayCanvasRef.current;
    if (!video || !canvas) return;

    const vw = video.videoWidth || 640;
    const vh = video.videoHeight || 480;
    const cw = video.clientWidth || vw;
    const ch = video.clientHeight || vh;

    if (canvas.width !== cw || canvas.height !== ch) {
      canvas.width = cw;
      canvas.height = ch;
    }

    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, cw, ch);

    if (!isRunningRef.current || currentTracks.length === 0) return;

    const captureScale = Math.min(1.0, getCaptureWidthMax(activeSourceRef.current) / vw);
    const capW = Math.max(64, Math.round(vw * captureScale));
    const capH = Math.max(64, Math.round(vh * captureScale));

    // Map from captured frame coordinates -> object-contain rendered canvas coordinates
    const displayScale = Math.min(cw / capW, ch / capH);
    const renderW = capW * displayScale;
    const renderH = capH * displayScale;
    const offsetX = (cw - renderW) / 2;
    const offsetY = (ch - renderH) / 2;

    for (const tr of currentTracks) {
      if (!tr.bbox || tr.bbox.length < 4) continue;
      const [bx1, by1, bx2, by2] = tr.bbox;
      const x = offsetX + bx1 * displayScale;
      const y = offsetY + by1 * displayScale;
      const w = (bx2 - bx1) * displayScale;
      const h = (by2 - by1) * displayScale;

      const isFake = tr.prediction === 'FAKE';
      const isReal = tr.prediction === 'REAL';
      const strokeColor = isFake ? '#f43f5e' : isReal ? '#10b981' : '#f59e0b';

      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = 2.5;
      ctx.strokeRect(x, y, w, h);

      const { title: titleText, subtitle: subText } = formatTrackOverlayText(tr);

      ctx.font = 'bold 12px "JetBrains Mono", monospace';
      const textW = Math.max(ctx.measureText(titleText).width, ctx.measureText(subText).width) + 14;
      const labelH = 34;
      const labelY = Math.max(4, y - labelH - 4);

      ctx.fillStyle = 'rgba(8, 12, 20, 0.85)';
      ctx.fillRect(x, labelY, textW, labelH);
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = 1;
      ctx.strokeRect(x, labelY, textW, labelH);

      ctx.fillStyle = strokeColor;
      ctx.fillText(titleText, x + 7, labelY + 14);
      ctx.font = '11px "JetBrains Mono", monospace';
      ctx.fillStyle = '#e2e8f0';
      ctx.fillText(subText, x + 7, labelY + 28);
    }
  }, []);

  const stopSession = useCallback(
    async (targetState: WebcamSessionStateName = 'stopped', errMsg: string | null = null) => {
      setIsTransitioning(true);
      const activeId = sessionIdRef.current;
      sessionIdRef.current = null;
      releaseLocalMedia();
      latestTracksRef.current = [];
      setTracks([]);
      setIsActive(false);

      const canvas = overlayCanvasRef.current;
      if (canvas) {
        const ctx = canvas.getContext('2d');
        ctx?.clearRect(0, 0, canvas.width, canvas.height);
      }

      if (activeId) {
        try {
          const finalSnapshot = await api.stopWebcamSession(activeId);
          setFinalizedTracks(finalSnapshot.finalized_tracks || []);
          setEvidenceEvents(finalSnapshot.evidence_events || []);
          setSceneCuts(finalSnapshot.scene_cuts || []);
          setMetrics(finalSnapshot.metrics || EMPTY_METRICS);
        } catch {
          // Session might already be stopped or server offline
        }
      }

      setSessionState(targetState);
      if (errMsg) {
        setErrorMessage(errMsg);
      }
      setIsTransitioning(false);
    },
    [releaseLocalMedia]
  );

  useEffect(() => {
    const onResize = () => drawOverlay(latestTracksRef.current);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [drawOverlay]);

  useEffect(() => {
    const handleUnload = () => {
      const activeId = sessionIdRef.current;
      releaseLocalMedia();
      if (activeId) {
        sessionIdRef.current = null;
        api.stopWebcamSessionKeepalive(activeId);
      }
    };
    window.addEventListener('pagehide', handleUnload);
    window.addEventListener('beforeunload', handleUnload);

    return () => {
      window.removeEventListener('pagehide', handleUnload);
      window.removeEventListener('beforeunload', handleUnload);
      handleUnload();
    };
  }, [releaseLocalMedia]);

  const scheduleNextCapture = useCallback((fn: () => void) => {
    if (!isRunningRef.current) return;
    if (rafIdRef.current !== null) {
      window.cancelAnimationFrame(rafIdRef.current);
    }
    rafIdRef.current = window.requestAnimationFrame(() => {
      rafIdRef.current = null;
      fn();
    });
  }, []);

  const captureAndDispatchFrame = useCallback(async () => {
    if (!isRunningRef.current || !sessionIdRef.current) return;
    const video = videoRef.current;
    if (!video || video.readyState < 2 || video.videoWidth === 0 || video.videoHeight === 0) {
      scheduleNextCapture(() => void captureAndDispatchFrame());
      return;
    }

    if (inFlightRef.current) {
      setClientSkippedFrames((prev) => prev + 1);
      scheduleNextCapture(() => void captureAndDispatchFrame());
      return;
    }

    let captureCanvas = captureCanvasRef.current;
    if (!captureCanvas) {
      captureCanvas = document.createElement('canvas');
      captureCanvasRef.current = captureCanvas;
    }

    const maxWidth = getCaptureWidthMax(activeSourceRef.current);
    const scale = Math.min(1.0, maxWidth / video.videoWidth);
    const targetW = Math.max(64, Math.round(video.videoWidth * scale));
    const targetH = Math.max(64, Math.round(video.videoHeight * scale));
    if (captureCanvas.width !== targetW || captureCanvas.height !== targetH) {
      captureCanvas.width = targetW;
      captureCanvas.height = targetH;
    }

    const ctx = captureCanvas.getContext('2d');
    if (!ctx) {
      scheduleNextCapture(() => void captureAndDispatchFrame());
      return;
    }
    ctx.drawImage(video, 0, 0, targetW, targetH);

    inFlightRef.current = true;
    const frameIdx = frameIdxRef.current++;
    const sentPerf = performance.now();
    const timestampMs = Math.max(0, sentPerf - sessionStartPerfRef.current);
    const activeId = sessionIdRef.current;

    const blob = await new Promise<Blob | null>((resolve) => {
      captureCanvas?.toBlob((b) => resolve(b), 'image/jpeg', 0.78);
    });

    if (!blob || !isRunningRef.current || sessionIdRef.current !== activeId) {
      inFlightRef.current = false;
      return;
    }

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const resp = await api.sendWebcamFrameBinary(activeId, blob, frameIdx, timestampMs, controller.signal);
      if (!isRunningRef.current || sessionIdRef.current !== activeId) {
        return;
      }

      const rtt = Math.round(performance.now() - sentPerf);
      setE2eLatencyMs(rtt);
      setSessionState(resp.state);
      latestTracksRef.current = resp.tracks || [];
      setTracks(resp.tracks || []);
      if (resp.finalized_tracks) setFinalizedTracks(resp.finalized_tracks);
      if (resp.evidence_events) setEvidenceEvents(resp.evidence_events);
      if (resp.scene_cuts) setSceneCuts(resp.scene_cuts);
      if (resp.metrics) setMetrics(resp.metrics);
      drawOverlay(resp.tracks || []);
    } catch (err: unknown) {
      if ((err as { name?: string })?.name === 'AbortError') {
        return;
      }
      const msg = err instanceof Error ? err.message : 'Streaming frame error.';
      await stopSession('error', `Live analysis failed: ${msg}`);
      return;
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      inFlightRef.current = false;
    }

    // Zero-gap pipelining: immediately queue next capture right after response completes
    if (isRunningRef.current && sessionIdRef.current === activeId) {
      scheduleNextCapture(() => void captureAndDispatchFrame());
    }
  }, [drawOverlay, scheduleNextCapture, stopSession]);

  const startSession = useCallback(async () => {
    if (isTransitioning || isRunningRef.current || disabled) return;

    setIsTransitioning(true);
    setErrorMessage(null);
    setTracks([]);
    setFinalizedTracks([]);
    setEvidenceEvents([]);
    setSceneCuts([]);
    setMetrics(EMPTY_METRICS);
    setE2eLatencyMs(null);
    setClientSkippedFrames(0);
    frameIdxRef.current = 0;
    activeSourceRef.current = inputSource;

    if (inputSource === 'video_call' && (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia)) {
      setSessionState('error');
      setErrorMessage('Screen/Window capture (getDisplayMedia) is unavailable in this browser or insecure context.');
      setIsTransitioning(false);
      return;
    }

    if (inputSource === 'webcam' && (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)) {
      setSessionState('error');
      setErrorMessage('Camera API (navigator.mediaDevices.getUserMedia) is unavailable in this browser or context.');
      setIsTransitioning(false);
      return;
    }

    let acquiredStream: MediaStream | null = null;
    try {
      if (inputSource === 'video_call') {
        acquiredStream = await navigator.mediaDevices.getDisplayMedia({
          video: {
            width: { ideal: 1280 },
            height: { ideal: 720 },
            frameRate: { ideal: 30, max: 30 },
          },
          audio: false,
        });
      } else {
        const videoConstraints: MediaTrackConstraints = selectedDeviceId
          ? { deviceId: { exact: selectedDeviceId }, width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 } }
          : { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 }, facingMode: 'user' };
        acquiredStream = await navigator.mediaDevices.getUserMedia({
          video: videoConstraints,
          audio: false,
        });
        void refreshVideoDevices();
      }

      const startResp = await api.startWebcamSession(false, 6, latencyMode, inputSource);
      streamRef.current = acquiredStream;
      sessionIdRef.current = startResp.session_id;
      setSessionId(startResp.session_id);
      setSessionState(startResp.state);

      // Automatically stop session if the user stops screen/call sharing via browser UI
      const endedHandler = () => {
        if (isRunningRef.current) {
          void stopSession('stopped');
        }
      };
      trackEndedHandlerRef.current = endedHandler;
      for (const vt of acquiredStream.getVideoTracks()) {
        vt.addEventListener('ended', endedHandler);
      }

      if (videoRef.current) {
        videoRef.current.srcObject = acquiredStream;
        await videoRef.current.play();
      }

      sessionStartPerfRef.current = performance.now();
      isRunningRef.current = true;
      setIsActive(true);
      setSessionState('collecting_frames');

      scheduleNextCapture(() => void captureAndDispatchFrame());
    } catch (err: unknown) {
      if (acquiredStream) {
        for (const t of acquiredStream.getTracks()) {
          try {
            t.stop();
          } catch {
            // ignore
          }
        }
      }
      releaseLocalMedia();

      const axiosDetail = (err as { response?: { status?: number; data?: { detail?: string } } })?.response;
      if (axiosDetail?.status === 409) {
        setErrorMessage(axiosDetail.data?.detail || 'An active live session is already running.');
      } else if (axiosDetail?.data?.detail) {
        setErrorMessage(axiosDetail.data.detail);
      } else {
        setErrorMessage(mapCameraError(err, inputSource));
      }
      setSessionState('error');
      setIsActive(false);
    } finally {
      setIsTransitioning(false);
    }
  }, [
    captureAndDispatchFrame,
    disabled,
    inputSource,
    isTransitioning,
    latencyMode,
    refreshVideoDevices,
    releaseLocalMedia,
    scheduleNextCapture,
    selectedDeviceId,
    stopSession,
  ]);

  const badge = STATE_BADGE_MAP[sessionState];
  const totalDropped = metrics.dropped_frames + clientSkippedFrames;
  const maxCollectingProgress = tracks.reduce((acc, t) => Math.max(acc, t.window_progress ?? 0), 0);
  const hasCollectingTrack = tracks.some((t) => !shouldDisplayTemporalScore(t));
  const trackingFps = metrics.tracking_fps ?? metrics.processing_fps;
  const heatmapEvents = evidenceEvents.filter((ev) => Boolean(ev.heatmap_url));

  return (
    <div className="space-y-6">
      {/* Control Header */}
      <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start space-x-3">
            <div className="p-2.5 rounded-xl bg-white/[0.05] border border-white/[0.09] text-sky-400 shrink-0">
              {inputSource === 'video_call' ? <Monitor className="w-5 h-5" /> : <Camera className="w-5 h-5" />}
            </div>
            <div>
              <div className="flex items-center space-x-2.5">
                <h2 className="text-base font-semibold text-white font-heading">
                  Live Video Call &amp; Webcam Inspection
                </h2>
                <span className={`px-2.5 py-0.5 rounded-md text-[10px] font-mono font-medium border ${badge.className}`}>
                  {badge.label}
                </span>
              </div>
              <p className="text-xs text-zinc-400 mt-0.5">
                Low-latency live video call (Zoom, Meet, Teams tab/window) or camera input with multi-face tracking
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {!isActive ? (
              <button
                type="button"
                onClick={() => void startSession()}
                disabled={disabled || isTransitioning}
                className="px-4 py-2.5 bg-zinc-100 hover:bg-white disabled:opacity-50 text-zinc-950 font-semibold rounded-xl text-xs flex items-center space-x-2 cursor-pointer transition-colors"
              >
                {sessionState === 'stopped' || sessionState === 'error' ? (
                  <RotateCcw className="w-4 h-4" />
                ) : (
                  <Play className="w-4 h-4" />
                )}
                <span>
                  {isTransitioning
                    ? 'Connecting...'
                    : sessionState === 'stopped' || sessionState === 'error'
                    ? inputSource === 'video_call'
                      ? 'Restart Call Capture'
                      : 'Restart Camera'
                    : inputSource === 'video_call'
                    ? 'Select Call Window / Tab'
                    : 'Start Camera'}
                </span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void stopSession('stopped')}
                disabled={isTransitioning}
                className="px-4 py-2.5 bg-rose-500 hover:bg-rose-400 disabled:opacity-50 text-white font-semibold rounded-xl text-xs flex items-center space-x-2 cursor-pointer transition-colors"
              >
                <Square className="w-4 h-4" />
                <span>Stop Live Feed</span>
              </button>
            )}
          </div>
        </div>

        {/* Input Source & Low-Latency Controls */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 bg-black/30 border border-white/[0.07] rounded-xl p-3.5 text-xs">
          <div className="space-y-1.5">
            <span className="text-[10px] font-mono uppercase text-zinc-500 font-semibold block">
              Live Input Source
            </span>
            <div className="grid grid-cols-2 gap-1 bg-[#0b0b0e] p-1 rounded-lg border border-white/[0.08] font-mono">
              <button
                type="button"
                disabled={isActive || isTransitioning}
                onClick={() => setInputSource('video_call')}
                className={`px-2.5 py-1.5 rounded-md text-[11px] font-medium flex items-center justify-center space-x-1.5 transition-colors cursor-pointer disabled:opacity-60 ${
                  inputSource === 'video_call'
                    ? 'bg-zinc-100 text-zinc-950 font-semibold'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                <Monitor className="w-3.5 h-3.5" />
                <span>Video Call</span>
              </button>
              <button
                type="button"
                disabled={isActive || isTransitioning}
                onClick={() => setInputSource('webcam')}
                className={`px-2.5 py-1.5 rounded-md text-[11px] font-medium flex items-center justify-center space-x-1.5 transition-colors cursor-pointer disabled:opacity-60 ${
                  inputSource === 'webcam'
                    ? 'bg-zinc-100 text-zinc-950 font-semibold'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                <Camera className="w-3.5 h-3.5" />
                <span>Camera / VCam</span>
              </button>
            </div>
          </div>

          <div className="space-y-1.5">
            <span className="text-[10px] font-mono uppercase text-zinc-500 font-semibold block">
              Latency Profile
            </span>
            <div className="grid grid-cols-2 gap-1 bg-[#0b0b0e] p-1 rounded-lg border border-white/[0.08] font-mono">
              <button
                type="button"
                disabled={isActive || isTransitioning}
                onClick={() => setLatencyMode('low_latency')}
                className={`px-2.5 py-1.5 rounded-md text-[11px] font-medium flex items-center justify-center space-x-1 transition-colors cursor-pointer disabled:opacity-60 ${
                  latencyMode === 'low_latency'
                    ? 'bg-emerald-500 text-zinc-950 font-semibold'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                <Zap className="w-3.5 h-3.5" />
                <span>Low Latency</span>
              </button>
              <button
                type="button"
                disabled={isActive || isTransitioning}
                onClick={() => setLatencyMode('full')}
                className={`px-2.5 py-1.5 rounded-md text-[11px] font-medium flex items-center justify-center space-x-1 transition-colors cursor-pointer disabled:opacity-60 ${
                  latencyMode === 'full'
                    ? 'bg-zinc-100 text-zinc-950 font-semibold'
                    : 'text-zinc-400 hover:text-white'
                }`}
              >
                <span>Every Frame</span>
              </button>
            </div>
          </div>

          <div className="space-y-1.5">
            <span className="text-[10px] font-mono uppercase text-zinc-500 font-semibold block">
              {inputSource === 'video_call' ? 'Call Capture Guidance' : 'Camera / Virtual Camera Device'}
            </span>
            {inputSource === 'video_call' ? (
              <p className="text-[11px] text-zinc-400 leading-snug bg-[#0b0b0e] border border-white/[0.07] rounded-lg px-3 py-2">
                Share a Zoom, Meet, Teams, or WhatsApp call tab/window. Face boxes track continuously while neural scoring refreshes at ~7 Hz.
              </p>
            ) : (
              <select
                disabled={isActive || isTransitioning}
                value={selectedDeviceId}
                onChange={(e) => setSelectedDeviceId(e.target.value)}
                className="w-full bg-[#0b0b0e] border border-white/[0.08] rounded-lg px-3 py-2 text-[11px] font-mono text-zinc-200 focus:outline-none focus:border-sky-500/60 disabled:opacity-60"
              >
                <option value="">Default System Camera</option>
                {videoDevices.map((d, idx) => (
                  <option key={d.deviceId || idx} value={d.deviceId}>
                    {d.label || `Camera Device #${idx + 1}`}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {errorMessage && (
          <div
            role="alert"
            className="bg-rose-500/10 border border-rose-500/25 text-rose-200 px-4 py-3 rounded-xl flex items-start space-x-2.5 text-xs"
          >
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
            <span>{errorMessage}</span>
          </div>
        )}

        {/* Live Video & Overlay Canvas */}
        <div className="relative rounded-xl overflow-hidden border border-white/[0.09] bg-black aspect-video max-h-[460px] flex items-center justify-center">
          <video
            ref={videoRef}
            muted
            playsInline
            onLoadedMetadata={() => drawOverlay(latestTracksRef.current)}
            className={`w-full h-full object-contain ${isActive ? 'block' : 'hidden'}`}
          />
          <canvas
            ref={overlayCanvasRef}
            className="absolute inset-0 w-full h-full pointer-events-none"
          />

          {!isActive && (
            <div className="text-center p-8 space-y-2.5">
              <div className="w-12 h-12 mx-auto rounded-xl bg-white/[0.04] border border-white/[0.08] flex items-center justify-center text-zinc-400">
                {inputSource === 'video_call' ? <Monitor className="w-6 h-6" /> : <CameraOff className="w-6 h-6" />}
              </div>
              <p className="text-sm font-medium text-zinc-200">
                {sessionState === 'stopped'
                  ? 'Live inspection session stopped cleanly'
                  : sessionState === 'error'
                  ? 'Live video feed unavailable'
                  : inputSource === 'video_call'
                  ? 'Ready to capture live video call'
                  : 'Camera preview inactive'}
              </p>
              <p className="text-xs text-zinc-500 max-w-md mx-auto">
                {inputSource === 'video_call' ? (
                  <>
                    Click <strong>{sessionState === 'stopped' || sessionState === 'error' ? 'Restart Call Capture' : 'Select Call Window / Tab'}</strong> to attach a live Zoom, Google Meet, MS Teams, or browser call feed.
                  </>
                ) : (
                  <>
                    Click <strong>{sessionState === 'stopped' || sessionState === 'error' ? 'Restart Camera' : 'Start Camera'}</strong> to grant camera access or pick a virtual camera.
                  </>
                )}
              </p>
            </div>
          )}

          {isActive && sessionId && (
            <div className="absolute top-3 left-3 bg-black/75 backdrop-blur-md px-3 py-1 rounded-lg border border-white/10 text-[11px] font-mono text-zinc-200 flex items-center space-x-2">
              <span className="w-2 h-2 rounded-full bg-rose-500 animate-pulse" />
              <span>
                {inputSource === 'video_call' ? 'LIVE CALL' : 'LIVE CAM'} • {sessionId}
              </span>
            </div>
          )}
        </div>

        {/* Temporal Warm-up Progress Banner */}
        {isActive && hasCollectingTrack && (
          <div className="bg-amber-500/10 border border-amber-500/25 rounded-xl p-4 space-y-2">
            <div className="flex items-center justify-between text-xs font-mono">
              <span className="text-amber-300 font-semibold">
                Collecting temporal window ({maxCollectingProgress}/{TEMPORAL_WINDOW_TARGET} valid frames)
              </span>
              <span className="text-amber-200">
                {Math.round((maxCollectingProgress / TEMPORAL_WINDOW_TARGET) * 100)}%
              </span>
            </div>
            <div className="w-full h-1.5 bg-black/40 rounded-full overflow-hidden border border-white/[0.08]">
              <div
                className="h-full bg-amber-400 transition-all duration-200"
                style={{ width: `${Math.min(100, Math.round((maxCollectingProgress / TEMPORAL_WINDOW_TARGET) * 100))}%` }}
              />
            </div>
            <p className="text-[11px] text-amber-200/80">
              Temporal scores and final verdicts remain withheld until at least {TEMPORAL_WINDOW_TARGET} valid frames are collected for a tracked participant.
            </p>
          </div>
        )}

        {/* Measured Performance Metrics */}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs font-mono">
          <div
            className="glass-card p-3.5 rounded-xl"
            title="Live detection/tracking frames completed per second; feature_fps shows neural feature updates/sec."
          >
            <span className="text-[10px] text-zinc-500 uppercase block">Tracking FPS</span>
            <strong className="text-base text-sky-400">
              {trackingFps !== null && trackingFps !== undefined ? `${trackingFps.toFixed(1)} fps` : '—'}
            </strong>
            <span className="text-[10px] text-zinc-500 block mt-0.5">
              Model: {metrics.feature_fps !== null && metrics.feature_fps !== undefined ? `${metrics.feature_fps.toFixed(1)}/s` : '—'}
            </span>
          </div>

          <div
            className="glass-card p-3.5 rounded-xl"
            title="Round-trip latency from browser frame capture to response receipt."
          >
            <span className="text-[10px] text-zinc-500 uppercase block">End-to-End RTT</span>
            <strong className="text-base text-white">
              {e2eLatencyMs !== null ? `${e2eLatencyMs} ms` : '—'}
            </strong>
            <span className="text-[10px] text-zinc-500 block mt-0.5">Capture to overlay</span>
          </div>

          <div
            className="glass-card p-3.5 rounded-xl"
            title="Backend frame decode, detection, tracking, and model inference duration."
          >
            <span className="text-[10px] text-zinc-500 uppercase block">Server Latency</span>
            <strong className="text-base text-zinc-100">
              {metrics.inference_ms !== null ? `${Math.round(metrics.inference_ms)} ms` : '—'}
            </strong>
            <span className="text-[10px] text-zinc-500 block mt-0.5">
              Detector: {metrics.detector_ms !== null ? `${Math.round(metrics.detector_ms)} ms` : '—'}
            </span>
          </div>

          <div
            className="glass-card p-3.5 rounded-xl"
            title="Frames dropped due to capture backpressure or bounded server queue."
          >
            <span className="text-[10px] text-zinc-500 uppercase block">Dropped Frames</span>
            <strong className="text-base text-amber-300">{totalDropped}</strong>
            <span className="text-[10px] text-zinc-500 block mt-0.5">Processed: {metrics.processed_frames}</span>
          </div>

          <div className="glass-card p-3.5 rounded-xl">
            <span className="text-[10px] text-zinc-500 uppercase block">Elapsed Time</span>
            <strong className="text-base text-zinc-100">{metrics.elapsed_seconds.toFixed(1)}s</strong>
            <span className="text-[10px] text-zinc-500 block mt-0.5">
              {metrics.resolution || 'Resolution —'}
            </span>
          </div>
        </div>
      </div>

      {/* Tracked Faces Breakdown */}
      {(tracks.length > 0 || finalizedTracks.length > 0) && (
        <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-white flex items-center space-x-2 font-heading">
              <Users className="w-4 h-4 text-sky-400" />
              <span>Tracked Participants ({tracks.length} active, {finalizedTracks.length} finalized)</span>
            </h3>
            {sceneCuts.length > 0 && (
              <span className="text-[11px] font-mono text-zinc-300 flex items-center space-x-1">
                <Scissors className="w-3.5 h-3.5 text-sky-400" />
                <span>{sceneCuts.length} scene cut(s) detected</span>
              </span>
            )}
          </div>

          <div className="bg-black/30 border border-white/[0.07] rounded-xl px-3.5 py-2 text-[11px] text-zinc-300 flex items-start space-x-2">
            <Info className="w-4 h-4 text-sky-400 shrink-0 mt-0.5" />
            <span>
              Tracking IDs are temporary labels assigned within this session and may change after prolonged occlusion, speaker switching, frame exit, or scene cuts.
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
            {[...tracks, ...finalizedTracks].map((tr, idx) => {
              const isFake = tr.prediction === 'FAKE';
              const isReal = tr.prediction === 'REAL';
              const isCollecting = tr.status === 'collecting_frames';
              const badgeCls = isFake
                ? 'bg-rose-500/10 text-rose-300 border-rose-500/30'
                : isReal
                ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                : 'bg-amber-500/10 text-amber-300 border-amber-500/30';

              const labelText = isReal || isFake
                ? `${tr.prediction} (${tr.confidence !== null ? `${Math.round(tr.confidence * 100)}%` : '—'})`
                : isCollecting
                ? `Collecting ${tr.window_progress ?? tr.valid_frames}/${tr.window_target ?? TEMPORAL_WINDOW_TARGET}`
                : 'Insufficient evidence';

              return (
                <div
                  key={`${tr.track_id}-${tr.start_timestamp}-${idx}`}
                  className="glass-card rounded-xl p-4 space-y-2.5 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-zinc-100">
                      Track #{tr.track_id} {tr.end_reason ? '(Finalized)' : '(Live)'}
                    </span>
                    <span className={`px-2 py-0.5 rounded-md text-[10px] font-mono font-semibold border ${badgeCls}`}>
                      {labelText}
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-2 font-mono text-[11px]">
                    <div className="bg-black/35 rounded-lg px-2.5 py-1.5 border border-white/[0.06]">
                      <span className="text-[9px] text-zinc-500 block">SPATIAL</span>
                      <span className="text-zinc-100">
                        {tr.spatial_score !== null ? `${Math.round(tr.spatial_score * 100)}%` : '—'}
                        {tr.spatial_preliminary ? ' (prelim)' : ''}
                      </span>
                    </div>
                    <div className="bg-black/35 rounded-lg px-2.5 py-1.5 border border-white/[0.06]">
                      <span className="text-[9px] text-zinc-500 block">TEMPORAL</span>
                      <span className="text-zinc-100">
                        {tr.temporal_score !== null ? `${Math.round(tr.temporal_score * 100)}%` : 'Pending window'}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center justify-between text-[10px] font-mono text-zinc-500">
                    <span>Span: {tr.start_timestamp.toFixed(1)}s–{tr.last_timestamp.toFixed(1)}s</span>
                    <span>Valid: {tr.valid_frames}</span>
                  </div>

                  {tr.insufficient_reason && (
                    <p className="text-[11px] text-amber-300/90 leading-snug">{tr.insufficient_reason}</p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Suspicious Timestamps & Grad-CAM Evidence */}
      {evidenceEvents.length > 0 && (
        <div className="space-y-5">
          <div className="glass-panel rounded-2xl p-5 sm:p-6 space-y-4">
            <h3 className="text-sm font-semibold text-white flex items-center space-x-2 font-heading">
              <Activity className="w-4 h-4 text-rose-400" />
              <span>Suspicious Timestamps &amp; Evidence Snapshots ({evidenceEvents.length})</span>
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              {evidenceEvents.map((ev, idx) => (
                <div
                  key={`${ev.track_id}-${ev.frame}-${idx}`}
                  className="bg-black/35 border border-rose-500/25 rounded-xl overflow-hidden text-xs"
                >
                  <div className="aspect-square bg-black relative">
                    <img
                      src={resolveMediaUrl(ev.heatmap_url || ev.frame_url)}
                      alt={`Track ${ev.track_id} evidence at ${ev.timestamp.toFixed(2)}s`}
                      className="w-full h-full object-cover"
                    />
                    <span className="absolute top-2 left-2 px-2 py-0.5 rounded-md bg-black/75 border border-white/10 font-mono text-[10px] text-zinc-200">
                      Track #{ev.track_id}
                    </span>
                    <span className="absolute top-2 right-2 px-2 py-0.5 rounded-md bg-rose-500/20 border border-rose-500/35 font-mono text-[10px] font-semibold text-rose-300">
                      {Math.round(ev.anomaly_score * 100)}%
                    </span>
                  </div>
                  <div className="p-3 flex items-center justify-between font-mono text-[11px] text-zinc-300">
                    <span className="flex items-center space-x-1">
                      <Clock className="w-3 h-3 text-zinc-500" />
                      <span>+{ev.timestamp.toFixed(2)}s</span>
                    </span>
                    <span className="flex items-center space-x-1 text-rose-300 font-semibold">
                      <Eye className="w-3 h-3" />
                      <span>{ev.prediction}</span>
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {heatmapEvents.length > 0 && (
            <HeatmapViewer
              heatmaps={heatmapEvents.map((ev) => ({
                frame: ev.frame,
                timestamp: ev.timestamp,
                anomaly_score: ev.anomaly_score,
                image_url: ev.heatmap_url || ev.frame_url,
                track_id: ev.track_id,
              }))}
            />
          )}
        </div>
      )}
    </div>
  );
};
