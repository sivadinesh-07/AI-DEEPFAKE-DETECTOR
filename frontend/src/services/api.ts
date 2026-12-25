import axios from 'axios';
import type {
  AnalysisResult,
  HistoryResponse,
  JobStatus,
  LiveLatencyMode,
  SingleFrameResult,
  WebcamFrameResponse,
  WebcamSessionSnapshot,
  WebcamStartResponse,
} from '../types/analysis';

const rawEnvUrl = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '');

export const API_BASE_URL = rawEnvUrl ? `${rawEnvUrl}/api/v1` : '/api/v1';

export const getEndpointDisplayUrl = (): string => {
  if (rawEnvUrl) {
    return `${rawEnvUrl}/api/v1`;
  }
  return 'http://127.0.0.1:8000/api/v1';
};

export const isRemoteBackendConfigured = (): boolean => {
  return Boolean(rawEnvUrl);
};

export const resolveMediaUrl = (url?: string | null): string => {
  if (!url) return '';
  if (
    url.startsWith('http://') ||
    url.startsWith('https://') ||
    url.startsWith('blob:') ||
    url.startsWith('data:')
  ) {
    return url;
  }
  if (rawEnvUrl) {
    const cleanUrl = url.startsWith('/') ? url : `/${url}`;
    return `${rawEnvUrl}${cleanUrl}`;
  }
  return url;
};

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60000,
  headers: {
    'Accept': 'application/json',
  },
});

type StatusListener = (isOnline: boolean) => void;
const statusListeners = new Set<StatusListener>();

export const registerBackendStatusListener = (listener: StatusListener) => {
  statusListeners.add(listener);
  return () => {
    statusListeners.delete(listener);
  };
};

const notifyStatus = (isOnline: boolean) => {
  statusListeners.forEach((listener) => {
    try {
      listener(isOnline);
    } catch {
      // ignore
    }
  });
};

// Response interceptor to detect backend online / offline automatically
apiClient.interceptors.response.use(
  (response) => {
    notifyStatus(true);
    return response;
  },
  (error) => {
    if (!error.response || [502, 503, 504].includes(error.response?.status) || error.code === 'ERR_NETWORK') {
      notifyStatus(false);
    }
    return Promise.reject(error);
  }
);

export interface HealthCheckResponse {
  online: boolean;
  latencyMs?: number;
  data?: {
    status?: string;
    service?: string;
    version?: string;
  };
}

export const api = {
  // Check backend health status
  async checkHealth(): Promise<HealthCheckResponse> {
    const start = performance.now();
    try {
      const response = await axios.get(`${API_BASE_URL}/health`, {
        timeout: 5000,
        headers: { 'Cache-Control': 'no-cache' },
      });
      const latencyMs = Math.round(performance.now() - start);
      const isHealthy = response.status === 200 && response.data?.status === 'online';
      notifyStatus(isHealthy);
      return { online: isHealthy, latencyMs, data: response.data };
    } catch {
      notifyStatus(false);
      return { online: false };
    }
  },

  // Upload video
  async uploadVideo(file: File, onProgress?: (percent: number) => void): Promise<{ analysis_id: string; status: string; filename: string }> {
    const formData = new FormData();
    formData.append('file', file);

    const response = await apiClient.post('/analysis/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
      onUploadProgress: (progressEvent) => {
        if (progressEvent.total && onProgress) {
          const percent = Math.round((progressEvent.loaded * 100) / progressEvent.total);
          onProgress(percent);
        }
      },
    });
    return response.data;
  },

  // Get job status
  async getStatus(analysisId: string): Promise<JobStatus> {
    const response = await apiClient.get(`/analysis/${analysisId}`);
    return response.data;
  },

  // Get final result
  async getResult(analysisId: string): Promise<AnalysisResult> {
    const response = await apiClient.get(`/analysis/${analysisId}/result`);
    return response.data;
  },

  // Get audit history & KPIs
  async getHistory(skip = 0, limit = 50): Promise<HistoryResponse> {
    const response = await apiClient.get('/history', {
      params: { skip, limit },
    });
    return response.data;
  },

  // Delete analysis
  async deleteAnalysis(analysisId: string): Promise<{ message: string }> {
    const response = await apiClient.delete(`/history/${analysisId}`);
    return response.data;
  },

  // Download PDF Report
  getReportUrl(analysisId: string): string {
    return `${API_BASE_URL}/analysis/${analysisId}/report`;
  },

  // Single-frame multi-face check
  async analyzeSingleFrame(file: File): Promise<SingleFrameResult> {
    const formData = new FormData();
    formData.append('file', file);
    const response = await apiClient.post('/analysis/single-frame', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    });
    return response.data;
  },

  // Live Webcam / Video Call Session Endpoints
  async startWebcamSession(
    forceReplace = false,
    maxFaces = 6,
    latencyMode: LiveLatencyMode = 'low_latency',
    sourceType = 'webcam'
  ): Promise<WebcamStartResponse> {
    const response = await apiClient.post('/webcam/sessions', {
      force_replace: forceReplace,
      max_faces: maxFaces,
      latency_mode: latencyMode,
      source_type: sourceType,
    });
    return response.data;
  },

  async sendWebcamFrame(
    sessionId: string,
    frameBlob: Blob,
    frameIdx: number,
    timestampMs: number,
    signal?: AbortSignal
  ): Promise<WebcamFrameResponse> {
    const formData = new FormData();
    formData.append('frame', frameBlob, `frame_${frameIdx}.jpg`);
    formData.append('frame_idx', String(frameIdx));
    formData.append('timestamp_ms', String(timestampMs));

    const res = await fetch(`${API_BASE_URL}/webcam/sessions/${encodeURIComponent(sessionId)}/frame`, {
      method: 'POST',
      body: formData,
      signal,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        if (errJson?.detail) detail = String(errJson.detail);
      } catch {
        // ignore JSON parse error
      }
      const err = new Error(detail) as Error & { status?: number };
      err.status = res.status;
      throw err;
    }
    notifyStatus(true);
    return (await res.json()) as WebcamFrameResponse;
  },

  async sendWebcamFrameBinary(
    sessionId: string,
    frameBlob: Blob,
    frameIdx: number,
    timestampMs: number,
    signal?: AbortSignal
  ): Promise<WebcamFrameResponse> {
    const url = `${API_BASE_URL}/webcam/sessions/${encodeURIComponent(sessionId)}/frame-bin?frame_idx=${encodeURIComponent(String(frameIdx))}&timestamp_ms=${encodeURIComponent(timestampMs.toFixed(2))}`;
    const res = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/octet-stream',
      },
      body: frameBlob,
      signal,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        if (errJson?.detail) detail = String(errJson.detail);
      } catch {
        // ignore JSON parse error
      }
      const err = new Error(detail) as Error & { status?: number };
      err.status = res.status;
      throw err;
    }
    notifyStatus(true);
    return (await res.json()) as WebcamFrameResponse;
  },

  async getWebcamSession(sessionId: string): Promise<WebcamSessionSnapshot> {
    const response = await apiClient.get(`/webcam/sessions/${encodeURIComponent(sessionId)}`);
    return response.data;
  },

  async stopWebcamSession(sessionId: string): Promise<WebcamSessionSnapshot> {
    const response = await apiClient.post(`/webcam/sessions/${encodeURIComponent(sessionId)}/stop`);
    return response.data;
  },

  stopWebcamSessionKeepalive(sessionId: string): void {
    try {
      void fetch(`${API_BASE_URL}/webcam/sessions/${encodeURIComponent(sessionId)}/stop`, {
        method: 'POST',
        keepalive: true,
      });
    } catch {
      // best-effort unload cleanup
    }
  },

  async deleteWebcamSession(sessionId: string): Promise<{ message: string }> {
    const response = await apiClient.delete(`/webcam/sessions/${encodeURIComponent(sessionId)}`);
    return response.data;
  },
};
