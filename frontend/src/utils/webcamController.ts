import type {
  LiveInputSource,
  LiveLatencyMode,
  WebcamSessionSnapshot,
  WebcamSessionStateName,
  WebcamStartResponse,
  WebcamTrackState,
} from '../types/analysis';

export const TEMPORAL_WINDOW_TARGET = 20;

export function mapCameraError(err: unknown, source: LiveInputSource = 'webcam'): string {
  if (!err || typeof err !== 'object') {
    return source === 'video_call'
      ? 'Unable to capture live video call screen or window.'
      : 'Unable to access webcam.';
  }
  const e = err as { name?: string; message?: string };
  switch (e.name) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
      return source === 'video_call'
        ? 'Screen/window capture cancelled or permission denied. Choose your video call tab or window to start live analysis.'
        : 'Camera permission denied. Allow camera access in your browser site settings and restart.';
    case 'NotFoundError':
    case 'DevicesNotFoundError':
      return source === 'video_call'
        ? 'No sharable screen or window source was found.'
        : 'No camera device detected. Connect a webcam or virtual camera and try again.';
    case 'NotReadableError':
    case 'TrackStartError':
      return source === 'video_call'
        ? 'Selected window or screen source could not be captured by the browser.'
        : 'Camera is busy or unreadable. Close any other application using the webcam.';
    case 'OverconstrainedError':
      return 'Selected video device does not support the requested constraints.';
    case 'AbortError':
      return source === 'video_call'
        ? 'Video call screen share selection was aborted.'
        : 'Camera startup was aborted.';
    case 'SecurityError':
      return 'Live media capture requires a secure context (HTTPS or localhost).';
    default:
      return e.message || 'Unexpected media capture error occurred.';
  }
}

export function getCaptureWidthMax(source: LiveInputSource): number {
  return source === 'video_call' ? 960 : 640;
}

export function shouldDisplayTemporalScore(
  track: Pick<WebcamTrackState, 'temporal_score' | 'window_progress' | 'valid_frames'>
): boolean {
  const progress = track.window_progress ?? track.valid_frames;
  return track.temporal_score !== null && progress >= TEMPORAL_WINDOW_TARGET;
}

export function formatTrackOverlayText(tr: WebcamTrackState): { title: string; subtitle: string } {
  const isFake = tr.prediction === 'FAKE';
  const isReal = tr.prediction === 'REAL';
  const prog = tr.window_progress ?? Math.min(tr.valid_frames, TEMPORAL_WINDOW_TARGET);
  const target = tr.window_target ?? TEMPORAL_WINDOW_TARGET;

  let title = `Track #${tr.track_id} • `;
  if (isReal || isFake) {
    const confPct = tr.confidence !== null ? `${Math.round(tr.confidence * 100)}%` : '';
    title += `${tr.prediction} ${confPct}`.trim();
  } else if (tr.status === 'low_quality') {
    title += 'Insufficient evidence';
  } else {
    title += `Collecting ${prog}/${target}`;
  }

  let subtitle = 'Awaiting valid face crop';
  if (shouldDisplayTemporalScore(tr) && tr.spatial_score !== null && tr.temporal_score !== null) {
    subtitle = `Spatial ${Math.round(tr.spatial_score * 100)}% | Temporal ${Math.round(tr.temporal_score * 100)}%`;
  } else if (tr.spatial_score !== null) {
    subtitle = `Spatial ${Math.round(tr.spatial_score * 100)}% (prelim) | Temporal pending`;
  }

  return { title, subtitle };
}

export interface MediaTrackLike {
  stop: () => void;
  addEventListener?: (type: string, listener: () => void) => void;
  removeEventListener?: (type: string, listener: () => void) => void;
}

export interface MediaStreamLike {
  getTracks: () => MediaTrackLike[];
  getVideoTracks?: () => MediaTrackLike[];
}

export interface WebcamTransportDeps {
  getUserMedia?: (constraints: MediaStreamConstraints) => Promise<MediaStreamLike>;
  getDisplayMedia?: (constraints: DisplayMediaStreamOptions) => Promise<MediaStreamLike>;
  startSession: (
    forceReplace?: boolean,
    maxFaces?: number,
    latencyMode?: LiveLatencyMode,
    sourceType?: string
  ) => Promise<WebcamStartResponse>;
  stopSession: (sessionId: string) => Promise<WebcamSessionSnapshot>;
  stopSessionKeepalive?: (sessionId: string) => void;
}

export interface StartCaptureOptions {
  source?: LiveInputSource;
  latencyMode?: LiveLatencyMode;
  deviceId?: string;
}

export class WebcamLifecycleController {
  private deps: WebcamTransportDeps;
  public state: WebcamSessionStateName = 'ready';
  public sessionId: string | null = null;
  public stream: MediaStreamLike | null = null;
  public isTransitioning = false;
  public isActive = false;
  public errorMessage: string | null = null;
  public activeSource: LiveInputSource = 'video_call';

  constructor(deps: WebcamTransportDeps) {
    this.deps = deps;
  }

  async start(options?: StartCaptureOptions): Promise<boolean> {
    if (this.isTransitioning || this.isActive) {
      return false;
    }

    const source: LiveInputSource = options?.source ?? 'webcam';
    const latencyMode: LiveLatencyMode = options?.latencyMode ?? 'low_latency';
    const deviceId = options?.deviceId;
    this.activeSource = source;
    this.isTransitioning = true;
    this.errorMessage = null;

    if (source === 'video_call' && !this.deps.getDisplayMedia) {
      this.state = 'error';
      this.errorMessage =
        'Screen/Window Capture API (navigator.mediaDevices.getDisplayMedia) is unavailable in this browser or context.';
      this.isTransitioning = false;
      return false;
    }

    if (source === 'webcam' && !this.deps.getUserMedia) {
      this.state = 'error';
      this.errorMessage = 'Camera API (navigator.mediaDevices.getUserMedia) is unavailable in this browser or context.';
      this.isTransitioning = false;
      return false;
    }

    let acquired: MediaStreamLike | null = null;
    try {
      if (source === 'video_call') {
        acquired = await this.deps.getDisplayMedia!({
          video: {
            width: { ideal: 1280 },
            height: { ideal: 720 },
            frameRate: { ideal: 30, max: 30 },
          },
          audio: false,
        });
      } else {
        const videoConstraints: MediaTrackConstraints = deviceId
          ? { deviceId: { exact: deviceId }, width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 } }
          : { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 }, facingMode: 'user' };
        acquired = await this.deps.getUserMedia!({
          video: videoConstraints,
          audio: false,
        });
      }

      const started = await this.deps.startSession(false, 6, latencyMode, source);
      this.stream = acquired;
      this.sessionId = started.session_id;
      this.state = started.state;
      this.isActive = true;
      return true;
    } catch (err: unknown) {
      if (acquired) {
        for (const t of acquired.getTracks()) {
          try {
            t.stop();
          } catch {
            // ignore
          }
        }
      }
      this.stream = null;
      this.sessionId = null;
      this.isActive = false;
      this.state = 'error';

      const axiosDetail = (err as { response?: { status?: number; data?: { detail?: string } } })?.response;
      if (axiosDetail?.data?.detail) {
        this.errorMessage = axiosDetail.data.detail;
      } else {
        this.errorMessage = mapCameraError(err, source);
      }
      return false;
    } finally {
      this.isTransitioning = false;
    }
  }

  releaseMediaOnly(): string | null {
    const activeId = this.sessionId;
    this.sessionId = null;
    this.isActive = false;

    if (this.stream) {
      for (const track of this.stream.getTracks()) {
        try {
          track.stop();
        } catch {
          // ignore
        }
      }
      this.stream = null;
    }
    return activeId;
  }

  async stop(targetState: WebcamSessionStateName = 'stopped', errMsg: string | null = null): Promise<WebcamSessionSnapshot | null> {
    this.isTransitioning = true;
    const activeId = this.releaseMediaOnly();
    let finalSnapshot: WebcamSessionSnapshot | null = null;

    if (activeId) {
      try {
        finalSnapshot = await this.deps.stopSession(activeId);
      } catch {
        // ignore network/already-stopped errors
      }
    }

    this.state = targetState;
    if (errMsg) {
      this.errorMessage = errMsg;
    }
    this.isTransitioning = false;
    return finalSnapshot;
  }

  cleanupOnUnload(): void {
    const activeId = this.releaseMediaOnly();
    if (activeId && this.deps.stopSessionKeepalive) {
      this.deps.stopSessionKeepalive(activeId);
    }
    this.state = 'stopped';
  }
}
