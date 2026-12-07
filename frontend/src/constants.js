export const RISK_COLORS = {
  'Very Low': '#15803d',
  'Low': '#84cc16',
  'Moderate': '#eab308',
  'High': '#f97316',
  'Very High': '#dc2626',
};

export const PAGE_META = {
  'dashboard': {
    title: 'Landslide Risk Dashboard',
    subtitle: 'Full-Stack Web GIS, Copernicus 90m DEM & Real-Time Rainfall Early Warning',
  },
  'study-area': {
    title: 'Study Area Manager',
    subtitle: 'Search global regions, upload QGIS GeoJSON, draw boundaries, or load saved SQLite areas',
  },
  'risk-map': {
    title: 'Full Risk Map Explorer',
    subtitle: 'Interactive susceptibility grid, custom polygon drawing & IDW point-click inspector',
  },
  '3d-explorer': {
    title: '3D Landslide Risk Explorer',
    subtitle: 'CesiumJS 3D terrain globe, forecast timeline, scenario simulation & Gemini AI Assistant',
  },
  'ahp-analysis': {
    title: 'AHP & Weighted Overlay Analysis',
    subtitle: 'Tune 6 civil engineering conditioning weights, validate Saaty CR & persist thresholds',
  },
  'analytics': {
    title: 'Terrain & Rainfall Analytics',
    subtitle: 'Susceptibility area share, 7-day Open-Meteo rainfall trend & empirical ROC-AUC',
  },
  'inventory': {
    title: 'Landslide Inventory & Hotspots',
    subtitle: 'SQLite-persisted disaster sites, DEM-detected critical cells & field observations',
  },
  'reports': {
    title: 'Reports & GIS Export',
    subtitle: 'Executive project summary with server-generated CSV, JSON, GeoJSON & audit logs',
  },
};

export const DEFAULT_WEIGHTS = {
  slope: 0.30,
  rainfall: 0.20,
  lulc: 0.15,
  geology: 0.15,
  soil: 0.10,
  drainage: 0.10,
};

export const DEFAULT_THRESHOLDS = {
  rainMm: 65,
  riskScore: 0.70,
};

export const FACTOR_META = [
  { key: 'slope', label: 'Slope Steepness (DEM)', short: 'Slope' },
  { key: 'rainfall', label: 'Rainfall Intensity', short: 'Rainfall' },
  { key: 'lulc', label: 'Land Use / Land Cover', short: 'Land Use / LULC' },
  { key: 'geology', label: 'Lithology & Geology', short: 'Geology' },
  { key: 'soil', label: 'Soil Stability & Moisture', short: 'Soil Stability' },
  { key: 'drainage', label: 'Drainage Convergence', short: 'Drainage' },
];

export function escapeHtml(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function createCirclePolygon(lat, lng, radiusKm, sides = 32) {
  const coords = [];
  const latRad = (lat * Math.PI) / 180;
  const dLat = radiusKm / 110.574;
  const dLng = radiusKm / (111.320 * Math.max(0.05, Math.cos(latRad)));
  for (let i = 0; i <= sides; i++) {
    const angle = (i / sides) * 2 * Math.PI;
    coords.push([
      Number((lng + dLng * Math.cos(angle)).toFixed(5)),
      Number((lat + dLat * Math.sin(angle)).toFixed(5)),
    ]);
  }
  return { type: 'Polygon', coordinates: [coords] };
}
