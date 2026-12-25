export type PredictionLabel = 'REAL' | 'FAKE' | 'INSUFFICIENT_EVIDENCE';

export interface TimelineItem {
  frame: number;
  timestamp: number;
  anomaly_score: number;
}

export interface HeatmapItem {
  frame: number;
  timestamp: number;
  anomaly_score: number;
  image_url: string;
  track_id?: number;
}

export interface FrameItem {
  frame: number;
  timestamp: number;
  anomaly_score: number;
  is_suspicious: boolean;
  status: string;
  frame_url: string;
  heatmap_url?: string | null;
  ear?: number;
  mar?: number;
  track_id?: number;
}

export interface FacialBehaviorMetrics {
  blink: number;
  gaze: number;
  lip: number;
  mean_ear: number;
  mean_mar: number;
}

export interface FaceTrackResult {
  track_id: number;
  temporary_id: boolean;
  status: 'evaluated' | 'insufficient_evidence';
  prediction: PredictionLabel;
  confidence: number | null;
  prob_fake: number | null;
  insufficient_reason: string | null;
  start_timestamp: number;
  end_timestamp: number;
  duration_seconds: number;
  total_observations: number;
  valid_frames: number;
  low_quality_frames: number;
  end_reason?: string | null;
  bbox_latest?: number[];
  spatial: {
    score: number | null;
  };
  temporal: {
    score: number | null;
  };
  facial_behavior: FacialBehaviorMetrics | null;
  timeline: TimelineItem[];
  heatmaps: HeatmapItem[];
  all_frames: FrameItem[];
  suspicious_frames: FrameItem[];
}

export interface MultiFaceSummary {
  total_tracks: number;
  evaluated_tracks: number;
  insufficient_tracks: number;
  max_concurrent_faces: number;
  scene_cuts_count: number;
  primary_track_id: number | null;
  temporary_ids_note: string;
}

export interface SceneCutEvent {
  frame: number;
  timestamp: number;
  mad: number;
  hist_dist: number;
}

export interface AnalysisResult {
  analysis_id: string;
  status: 'queued' | 'processing' | 'completed' | 'failed';
  filename: string;
  prediction: PredictionLabel;
  confidence: number;
  processing_time: number;
  metadata: {
    resolution: string;
    duration: number;
    fps: number;
  };
  spatial: {
    score: number;
  };
  temporal: {
    score: number;
  };
  audio: {
    score: number;
    has_audio?: boolean;
    duration?: number;
  };
  sync: {
    score: number;
    status: 'consistent' | 'mild_mismatch' | 'significant_mismatch' | 'not_evaluated';
  };
  facial_behavior: FacialBehaviorMetrics;
  timeline: TimelineItem[];
  heatmaps: HeatmapItem[];
  all_frames?: FrameItem[];
  suspicious_frames?: FrameItem[];
  tracks?: FaceTrackResult[];
  multi_face?: MultiFaceSummary | null;
  scene_cuts?: SceneCutEvent[];
  report_url?: string;
  stage?: string;
  progress?: number;
  error_message?: string;
}

export interface JobStatus {
  analysis_id: string;
  status: 'queued' | 'processing' | 'completed' | 'failed';
  stage: string;
  progress: number;
  error_message?: string;
}

export interface HistoryItem {
  id: string;
  filename: string;
  status: string;
  prediction?: PredictionLabel;
  confidence?: number;
  processing_time?: number;
  created_at?: string;
  report_url?: string;
}

export interface HistoryResponse {
  total: number;
  kpis: {
    total_analyses: number;
    total_real: number;
    total_fake: number;
    avg_confidence: number;
  };
  items: HistoryItem[];
}

export type WebcamSessionStateName =
  | 'ready'
  | 'collecting_frames'
  | 'analyzing'
  | 'stopped'
  | 'error';

export type LiveInputSource = 'video_call' | 'webcam';
export type LiveLatencyMode = 'low_latency' | 'full';

export interface SingleFrameFaceItem {
  face_id: number;
  bbox: number[];
  prediction: PredictionLabel;
  confidence: number | null;
  spatial_score: number;
  spectral_score: number;
  ear: number;
  mar: number;
  crop_url: string;
  heatmap_url: string | null;
  insufficient_reason?: string | null;
}

export interface SingleFrameResult {
  frame_id: string;
  num_faces_detected: number;
  resolution: string;
  processing_time_ms: number;
  prediction: PredictionLabel;
  temporal_note: string;
  annotated_image_url: string;
  faces: SingleFrameFaceItem[];
  heatmaps: HeatmapItem[];
}

export interface WebcamTrackState {
  track_id: number;
  temporary_id: boolean;
  tracker_state?: string;
  status: 'collecting_frames' | 'analyzing' | 'low_quality' | 'evaluated' | 'insufficient_evidence';
  bbox?: number[];
  prediction: PredictionLabel;
  confidence: number | null;
  prob_fake: number | null;
  spatial_score: number | null;
  spatial_preliminary?: boolean;
  temporal_score: number | null;
  facial_behavior?: FacialBehaviorMetrics | null;
  window_progress?: number;
  window_target?: number;
  valid_frames: number;
  low_quality_frames: number;
  quality_score?: number;
  start_timestamp: number;
  last_timestamp: number;
  end_reason?: string | null;
  insufficient_reason: string | null;
  suspicious_timestamps: number[];
}

export interface WebcamEvidenceEvent {
  track_id: number;
  frame: number;
  timestamp: number;
  anomaly_score: number;
  prediction: PredictionLabel;
  confidence: number;
  frame_url: string;
  heatmap_url: string | null;
}

export interface WebcamMetrics {
  processing_fps: number | null;
  tracking_fps?: number | null;
  feature_fps?: number | null;
  backend_latency_ms: number | null;
  inference_ms: number | null;
  detector_ms: number | null;
  processed_frames: number;
  feature_frames?: number;
  dropped_frames: number;
  dropped_queue_frames: number;
  dropped_timestamp_frames: number;
  elapsed_seconds: number;
  resolution: string | null;
  latency_mode?: LiveLatencyMode;
  source_type?: string;
}

export interface WebcamStartResponse {
  session_id: string;
  state: WebcamSessionStateName;
  temporal_window: number;
  max_faces: number;
  latency_mode?: LiveLatencyMode;
  source_type?: string;
  temporary_ids_note: string;
}

export interface WebcamFrameResponse {
  session_id: string;
  state: WebcamSessionStateName;
  accepted: boolean;
  dropped: boolean;
  drop_reason: string | null;
  frame_idx: number;
  timestamp_ms: number;
  elapsed_seconds: number;
  scene_cut?: boolean;
  tracks: WebcamTrackState[];
  finalized_tracks?: WebcamTrackState[];
  evidence_events: WebcamEvidenceEvent[];
  scene_cuts: SceneCutEvent[];
  metrics: WebcamMetrics;
}

export interface WebcamSessionSnapshot {
  session_id: string;
  state: WebcamSessionStateName;
  error_message?: string | null;
  elapsed_seconds: number;
  temporal_window: number;
  max_faces: number;
  tracks: WebcamTrackState[];
  finalized_tracks: WebcamTrackState[];
  evidence_events: WebcamEvidenceEvent[];
  scene_cuts: SceneCutEvent[];
  metrics: WebcamMetrics;
}
