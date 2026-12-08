/**
 * REST API client for the GeoRisk FastAPI/SQLite backend,
 * with VITE_API_BASE support and automatic static fallback on GitHub Pages.
 */

import { staticFallback } from './staticFallback';

const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '');

let staticMode =
  !API_BASE &&
  typeof window !== 'undefined' &&
  (window.location.hostname.endsWith('github.io') || window.location.protocol === 'file:');

export function isStaticMode() {
  return staticMode;
}

function extractErrorMessage(data, status) {
  if (!data) return `HTTP ${status}`;
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail) && data.detail.length > 0) {
    return data.detail.map((d) => d.msg || JSON.stringify(d)).join('; ');
  }
  if (typeof data.error === 'string') return data.error;
  return `HTTP ${status}`;
}

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(extractErrorMessage(data, res.status));
  }
  return data;
}

async function call(staticFn, path, options) {
  if (staticMode) return staticFn();
  return request(path, options);
}

export const api = {
  health: () => call(() => staticFallback.health(), '/api/health'),
  bootstrap: async () => {
    if (staticMode) return staticFallback.bootstrap();
    try {
      const res = await fetch(`${API_BASE}/api/bootstrap`, { headers: { 'Content-Type': 'application/json' } });
      const ctype = res.headers.get('content-type') || '';
      if (!res.ok || !ctype.includes('application/json')) {
        staticMode = true;
        return staticFallback.bootstrap();
      }
      return await res.json();
    } catch {
      staticMode = true;
      return staticFallback.bootstrap();
    }
  },
  geocode: (query) =>
    call(() => staticFallback.geocode(query), `/api/geocode?q=${encodeURIComponent(query)}`),
  analyzeStudyArea: (payload) =>
    call(() => staticFallback.analyzeStudyArea(payload), '/api/study-areas/analyze', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  activateStudyArea: (id) =>
    call(
      () => staticFallback.activateStudyArea(id),
      `/api/study-areas/${encodeURIComponent(id)}/activate`,
      { method: 'POST' }
    ),
  deleteStudyArea: (id) =>
    call(() => staticFallback.deleteStudyArea(id), `/api/study-areas/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  saveAhpConfig: (payload) =>
    call(() => staticFallback.saveAhpConfig(payload), '/api/config/ahp', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  setWeatherMode: (weatherMode) =>
    call(() => staticFallback.setWeatherMode(weatherMode), '/api/config/weather-mode', {
      method: 'PUT',
      body: JSON.stringify({ weatherMode }),
    }),
  createInventory: (payload) =>
    call(() => staticFallback.createInventory(payload), '/api/inventory', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateInventory: (id, payload) =>
    call(() => staticFallback.updateInventory(id, payload), `/api/inventory/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteInventory: (id) =>
    call(() => staticFallback.deleteInventory(id), `/api/inventory/${id}`, { method: 'DELETE' }),
  inspectPoint: (lat, lng) =>
    call(
      () => staticFallback.inspectPoint(lat, lng),
      `/api/point-inspect?lat=${encodeURIComponent(lat)}&lng=${encodeURIComponent(lng)}`
    ),
  acknowledgeAlert: (id) =>
    call(() => staticFallback.acknowledgeAlert(id), `/api/alerts/${id}/ack`, { method: 'POST' }),

  refreshDynamicRisk: (studyAreaId) =>
    call(
      () => staticFallback.refreshDynamicRisk(studyAreaId),
      `/api/risk/refresh${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`,
      { method: 'POST' }
    ),
  getDynamicRiskCurrent: (studyAreaId) =>
    call(
      () => staticFallback.getDynamicRiskCurrent(studyAreaId),
      `/api/risk/current${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`
    ),
  getDynamicRiskForecast: (studyAreaId, horizon) => {
    const params = new URLSearchParams();
    if (studyAreaId) params.set('study_area_id', studyAreaId);
    if (horizon != null) params.set('horizon', String(horizon));
    const q = params.toString();
    return call(
      () => staticFallback.getDynamicRiskForecast(studyAreaId, horizon),
      `/api/risk/forecast${q ? `?${q}` : ''}`
    );
  },
  getDynamicRiskTimeline: (studyAreaId) =>
    call(
      () => staticFallback.getDynamicRiskTimeline(studyAreaId),
      `/api/risk/timeline${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`
    ),
  getDynamicRiskRegions: () =>
    call(() => staticFallback.getDynamicRiskRegions(), '/api/risk/regions'),
  getRainfallThresholds: (studyAreaId) =>
    call(
      () => staticFallback.getRainfallThresholds(studyAreaId),
      `/api/rainfall/thresholds${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`
    ),
  getDataSourcesStatus: () =>
    call(() => staticFallback.getDataSourcesStatus(), '/api/data-sources/status'),
  getBacktest: (studyAreaId) =>
    call(
      () => staticFallback.getBacktest(studyAreaId),
      `/api/backtest${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`
    ),
  runScenario: (payload) =>
    call(() => staticFallback.runScenario(payload), '/api/risk/scenario', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  assistantChat: (payload) =>
    call(() => staticFallback.assistantChat(payload), '/api/assistant/chat', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAhpConfig: () => call(() => staticFallback.getAhpConfig(), '/api/ahp/config'),
  getWeightedOverlay: (studyAreaId) =>
    call(
      () => staticFallback.getWeightedOverlay(studyAreaId),
      `/api/ahp/weighted-overlay${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`
    ),
  validateAhpMatrix: (payload) =>
    call(() => staticFallback.validateAhpMatrix(payload), '/api/ahp/validate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAccuracyReport: (studyAreaId, horizonHours = 0) =>
    call(
      () => staticFallback.getAccuracyReport(studyAreaId, horizonHours),
      `/api/study-areas/${encodeURIComponent(studyAreaId)}/accuracy-report?horizon_hours=${horizonHours}`
    ),
  getRiskZonesGeoJson: (studyAreaId, mode = 'dynamic', horizonHours = 0) =>
    call(
      () => staticFallback.getRiskZonesGeoJson(studyAreaId, mode, horizonHours),
      `/api/study-areas/${encodeURIComponent(studyAreaId)}/risk-zones.geojson?mode=${encodeURIComponent(mode)}&horizon_hours=${horizonHours}`
    ),
  getExposure: (studyAreaId, mode = 'dynamic', horizonHours = 0, refresh = false) =>
    call(
      () => staticFallback.getExposure(studyAreaId, mode, horizonHours, refresh),
      `/api/study-areas/${encodeURIComponent(studyAreaId)}/exposure?mode=${encodeURIComponent(mode)}&horizon_hours=${horizonHours}&refresh=${refresh ? 'true' : 'false'}`
    ),
  uploadExposureGeoJson: (studyAreaId, geojson) =>
    call(
      () => staticFallback.uploadExposureGeoJson(studyAreaId, geojson),
      `/api/study-areas/${encodeURIComponent(studyAreaId)}/exposure/upload`,
      { method: 'POST', body: JSON.stringify(geojson) }
    ),
  getRunoutSimulation: (studyAreaId, horizonHours = 0, reachAngleDeg = 22.0) =>
    call(
      () => staticFallback.getRunoutSimulation(studyAreaId, horizonHours, reachAngleDeg),
      `/api/study-areas/${encodeURIComponent(studyAreaId)}/runout-simulation?horizon_hours=${horizonHours}&reach_angle_deg=${reachAngleDeg}`
    ),
};
