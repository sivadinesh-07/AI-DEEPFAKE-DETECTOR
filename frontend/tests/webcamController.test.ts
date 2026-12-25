import test from 'node:test';
import assert from 'node:assert/strict';
import {
  WebcamLifecycleController,
  formatTrackOverlayText,
  getCaptureWidthMax,
  mapCameraError,
  shouldDisplayTemporalScore,
  TEMPORAL_WINDOW_TARGET,
} from '../src/utils/webcamController.ts';
import type { WebcamTrackState } from '../src/types/analysis.ts';

test('mapCameraError explains denied permission and missing devices', () => {
  assert.match(mapCameraError({ name: 'NotAllowedError' }), /permission denied/i);
  assert.match(mapCameraError({ name: 'NotAllowedError' }, 'video_call'), /video call/i);
  assert.match(mapCameraError({ name: 'NotFoundError' }), /no camera/i);
  assert.match(mapCameraError({ name: 'NotReadableError' }), /busy/i);
  assert.equal(getCaptureWidthMax('video_call'), 960);
  assert.equal(getCaptureWidthMax('webcam'), 640);
});

test('temporal score is withheld until window reaches 20 valid frames', () => {
  const collecting: WebcamTrackState = {
    track_id: 1,
    temporary_id: true,
    status: 'collecting_frames',
    prediction: 'INSUFFICIENT_EVIDENCE',
    confidence: null,
    prob_fake: null,
    spatial_score: 0.42,
    spatial_preliminary: true,
    temporal_score: null,
    window_progress: 12,
    window_target: TEMPORAL_WINDOW_TARGET,
    valid_frames: 12,
    low_quality_frames: 0,
    start_timestamp: 0,
    last_timestamp: 2.1,
    insufficient_reason: 'Collecting frames (12/20)',
    suspicious_timestamps: [],
  };
  assert.equal(shouldDisplayTemporalScore(collecting), false);
  const overlayCollecting = formatTrackOverlayText(collecting);
  assert.match(overlayCollecting.title, /Collecting 12\/20/);
  assert.match(overlayCollecting.subtitle, /Temporal pending/);

  const ready: WebcamTrackState = {
    ...collecting,
    status: 'analyzing',
    prediction: 'FAKE',
    confidence: 0.87,
    temporal_score: 0.78,
    window_progress: 20,
    valid_frames: 20,
  };
  assert.equal(shouldDisplayTemporalScore(ready), true);
  const overlayReady = formatTrackOverlayText(ready);
  assert.match(overlayReady.title, /FAKE 87%/);
  assert.match(overlayReady.subtitle, /Temporal 78%/);
});

test('WebcamLifecycleController handles Start, duplicate guard, Stop, Restart, permission denial, and unmount cleanup', async () => {
  let trackStoppedCount = 0;
  let stopApiCalls: string[] = [];
  let keepaliveCalls: string[] = [];
  let sessionSeq = 0;

  const controller = new WebcamLifecycleController({
    getUserMedia: async () => ({
      getTracks: () => [
        {
          stop: () => {
            trackStoppedCount += 1;
          },
        },
      ],
    }),
    startSession: async () => {
      sessionSeq += 1;
      return {
        session_id: `CAM-${sessionSeq}`,
        state: 'ready',
        temporal_window: 20,
        max_faces: 6,
        temporary_ids_note: 'temp',
      };
    },
    stopSession: async (id) => {
      stopApiCalls.push(id);
      return {
        session_id: id,
        state: 'stopped',
        elapsed_seconds: 1.5,
        temporal_window: 20,
        max_faces: 6,
        tracks: [],
        finalized_tracks: [],
        evidence_events: [],
        scene_cuts: [],
        metrics: {
          processing_fps: 5.0,
          backend_latency_ms: 120,
          inference_ms: 110,
          detector_ms: 20,
          processed_frames: 10,
          dropped_frames: 0,
          dropped_queue_frames: 0,
          dropped_timestamp_frames: 0,
          elapsed_seconds: 1.5,
          resolution: '640x480',
        },
      };
    },
    stopSessionKeepalive: (id) => {
      keepaliveCalls.push(id);
    },
  });

  // Start
  const ok1 = await controller.start();
  assert.equal(ok1, true);
  assert.equal(controller.isActive, true);
  assert.equal(controller.sessionId, 'CAM-1');

  // Prevent duplicate start while active
  const dup = await controller.start();
  assert.equal(dup, false);
  assert.equal(sessionSeq, 1);

  // Stop releases tracks and stops backend session
  await controller.stop('stopped');
  assert.equal(controller.isActive, false);
  assert.equal(controller.state, 'stopped');
  assert.equal(trackStoppedCount, 1);
  assert.deepEqual(stopApiCalls, ['CAM-1']);

  // Clean restart
  const ok2 = await controller.start();
  assert.equal(ok2, true);
  assert.equal(controller.sessionId, 'CAM-2');

  // Unmount / unload cleanup releases camera tracks and invokes keepalive stop
  controller.cleanupOnUnload();
  assert.equal(trackStoppedCount, 2);
  assert.deepEqual(keepaliveCalls, ['CAM-2']);
  assert.equal(controller.isActive, false);

  // Denied camera permission sets error state cleanly
  const deniedCtrl = new WebcamLifecycleController({
    getUserMedia: async () => {
      const e = new Error('Permission denied');
      e.name = 'NotAllowedError';
      throw e;
    },
    startSession: async () => {
      throw new Error('Should not be called');
    },
    stopSession: async () => {
      throw new Error('Should not be called');
    },
  });
  const okDenied = await deniedCtrl.start();
  assert.equal(okDenied, false);
  assert.equal(deniedCtrl.state, 'error');
  assert.match(deniedCtrl.errorMessage || '', /permission denied/i);

  // Live Video Call (getDisplayMedia) start and stop
  let displayStopped = 0;
  let capturedSourceType = '';
  let capturedLatencyMode = '';
  const callCtrl = new WebcamLifecycleController({
    getDisplayMedia: async () => ({
      getTracks: () => [{ stop: () => { displayStopped += 1; } }],
    }),
    startSession: async (_force, _max, latencyMode, sourceType) => {
      capturedLatencyMode = latencyMode || '';
      capturedSourceType = sourceType || '';
      return {
        session_id: 'CAM-CALL-1',
        state: 'ready',
        temporal_window: 20,
        max_faces: 6,
        latency_mode: latencyMode,
        source_type: sourceType,
        temporary_ids_note: 'temp',
      };
    },
    stopSession: async (id) => ({
      session_id: id,
      state: 'stopped',
      elapsed_seconds: 1.0,
      temporal_window: 20,
      max_faces: 6,
      tracks: [],
      finalized_tracks: [],
      evidence_events: [],
      scene_cuts: [],
      metrics: {
        processing_fps: 25.0,
        tracking_fps: 25.0,
        feature_fps: 7.0,
        backend_latency_ms: 35,
        inference_ms: 32,
        detector_ms: 21,
        processed_frames: 25,
        feature_frames: 7,
        dropped_frames: 0,
        dropped_queue_frames: 0,
        dropped_timestamp_frames: 0,
        elapsed_seconds: 1.0,
        resolution: '960x540',
      },
    }),
  });
  const okCall = await callCtrl.start({ source: 'video_call', latencyMode: 'low_latency' });
  assert.equal(okCall, true);
  assert.equal(capturedSourceType, 'video_call');
  assert.equal(capturedLatencyMode, 'low_latency');
  await callCtrl.stop('stopped');
  assert.equal(displayStopped, 1);
});
