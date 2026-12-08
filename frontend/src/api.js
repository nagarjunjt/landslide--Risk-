/** REST API client for the GeoRisk FastAPI/SQLite backend. */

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
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(extractErrorMessage(data, res.status));
  }
  return data;
}

export const api = {
  health: () => request('/api/health'),
  bootstrap: () => request('/api/bootstrap'),
  geocode: (query) => request(`/api/geocode?q=${encodeURIComponent(query)}`),
  analyzeStudyArea: (payload) =>
    request('/api/study-areas/analyze', { method: 'POST', body: JSON.stringify(payload) }),
  activateStudyArea: (id) =>
    request(`/api/study-areas/${encodeURIComponent(id)}/activate`, { method: 'POST' }),
  deleteStudyArea: (id) =>
    request(`/api/study-areas/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  saveAhpConfig: (payload) =>
    request('/api/config/ahp', { method: 'PUT', body: JSON.stringify(payload) }),
  setWeatherMode: (weatherMode) =>
    request('/api/config/weather-mode', { method: 'PUT', body: JSON.stringify({ weatherMode }) }),
  createInventory: (payload) =>
    request('/api/inventory', { method: 'POST', body: JSON.stringify(payload) }),
  updateInventory: (id, payload) =>
    request(`/api/inventory/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteInventory: (id) =>
    request(`/api/inventory/${id}`, { method: 'DELETE' }),
  inspectPoint: (lat, lng) =>
    request(`/api/point-inspect?lat=${encodeURIComponent(lat)}&lng=${encodeURIComponent(lng)}`),
  acknowledgeAlert: (id) =>
    request(`/api/alerts/${id}/ack`, { method: 'POST' }),

  // Dynamic risk, weather, rainfall, thresholds, backtest & provider status
  refreshDynamicRisk: (studyAreaId) =>
    request(`/api/risk/refresh${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`, {
      method: 'POST',
    }),
  getDynamicRiskCurrent: (studyAreaId) =>
    request(`/api/risk/current${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`),
  getDynamicRiskForecast: (studyAreaId, horizon) => {
    const params = new URLSearchParams();
    if (studyAreaId) params.set('study_area_id', studyAreaId);
    if (horizon != null) params.set('horizon', String(horizon));
    const q = params.toString();
    return request(`/api/risk/forecast${q ? `?${q}` : ''}`);
  },
  getDynamicRiskTimeline: (studyAreaId) =>
    request(`/api/risk/timeline${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`),
  getDynamicRiskRegions: () => request('/api/risk/regions'),
  getRainfallThresholds: (studyAreaId) =>
    request(`/api/rainfall/thresholds${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`),
  getDataSourcesStatus: () => request('/api/data-sources/status'),
  getBacktest: (studyAreaId) =>
    request(`/api/backtest${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`),
  runScenario: (payload) =>
    request('/api/risk/scenario', { method: 'POST', body: JSON.stringify(payload) }),
  assistantChat: (payload) =>
    request('/api/assistant/chat', { method: 'POST', body: JSON.stringify(payload) }),
  getAhpConfig: () => request('/api/ahp/config'),
  getWeightedOverlay: (studyAreaId) =>
    request(`/api/ahp/weighted-overlay${studyAreaId ? `?study_area_id=${encodeURIComponent(studyAreaId)}` : ''}`),
  validateAhpMatrix: (payload) =>
    request('/api/ahp/validate', { method: 'POST', body: JSON.stringify(payload) }),
  getAccuracyReport: (studyAreaId, horizonHours = 0) =>
    request(`/api/study-areas/${encodeURIComponent(studyAreaId)}/accuracy-report?horizon_hours=${horizonHours}`),
  getRiskZonesGeoJson: (studyAreaId, mode = 'dynamic', horizonHours = 0) =>
    request(`/api/study-areas/${encodeURIComponent(studyAreaId)}/risk-zones.geojson?mode=${encodeURIComponent(mode)}&horizon_hours=${horizonHours}`),
  getExposure: (studyAreaId, mode = 'dynamic', horizonHours = 0, refresh = false) =>
    request(`/api/study-areas/${encodeURIComponent(studyAreaId)}/exposure?mode=${encodeURIComponent(mode)}&horizon_hours=${horizonHours}&refresh=${refresh ? 'true' : 'false'}`),
  uploadExposureGeoJson: (studyAreaId, geojson) =>
    request(`/api/study-areas/${encodeURIComponent(studyAreaId)}/exposure/upload`, {
      method: 'POST',
      body: JSON.stringify(geojson),
    }),
  getRunoutSimulation: (studyAreaId, horizonHours = 0, reachAngleDeg = 22.0) =>
    request(`/api/study-areas/${encodeURIComponent(studyAreaId)}/runout-simulation?horizon_hours=${horizonHours}&reach_angle_deg=${reachAngleDeg}`),
};
