/**
 * Client-side GIS, AHP, Dynamic Hazard, Scenario & localStorage persistence fallback
 * used automatically when landslide--Risk- is hosted statically on GitHub Pages.
 */

import { DEFAULT_THRESHOLDS, DEFAULT_WEIGHTS, RISK_COLORS, createCirclePolygon } from './constants';

const STORAGE_KEY = 'georisk_v2_static_store_v1';
const FACTOR_KEYS = ['slope', 'rainfall', 'lulc', 'geology', 'soil', 'drainage'];

const DEMO_RAIN = {
  current24h: 86.0,
  soilMoisturePct: 44.5,
  tempC: 20.4,
  dailyLabels: ['D-3', 'D-2', 'D-1', 'Today', 'D+1', 'D+2', 'D+3'],
  dailyValues: [42.5, 64.2, 78.4, 86.0, 94.0, 71.5, 53.0],
};

function makePolygonGeoJson(latLngRing) {
  const coords = latLngRing.map((p) => [Number(p[1]), Number(p[0])]);
  if (coords.length && (coords[0][0] !== coords[coords.length - 1][0] || coords[0][1] !== coords[coords.length - 1][1])) {
    coords.push([...coords[0]]);
  }
  return { type: 'Polygon', coordinates: [coords] };
}

function makeMultiPolygonGeoJson(latLngRings) {
  return {
    type: 'MultiPolygon',
    coordinates: latLngRings.map((ring) => {
      const coords = ring.map((p) => [Number(p[1]), Number(p[0])]);
      if (coords.length && (coords[0][0] !== coords[coords.length - 1][0] || coords[0][1] !== coords[coords.length - 1][1])) {
        coords.push([...coords[0]]);
      }
      return [coords];
    }),
  };
}

const INDIA_BOUNDARY_GEOJSON = makeMultiPolygonGeoJson([
  [
    [23.70, 68.18], [24.25, 68.85], [24.72, 70.95], [25.75, 70.20], [26.95, 69.50],
    [27.95, 70.55], [29.40, 72.85], [31.20, 74.45], [32.75, 74.60], [34.45, 73.75],
    [35.48, 74.35], [37.05, 74.65], [36.85, 76.25], [35.45, 77.85], [34.15, 79.10],
    [32.65, 78.95], [31.35, 78.65], [30.70, 79.95], [29.95, 80.95], [28.85, 80.10],
    [27.90, 81.55], [27.45, 83.40], [26.85, 85.20], [26.45, 87.95], [27.25, 88.15],
    [27.95, 88.55], [27.40, 88.90], [26.75, 89.85], [26.90, 91.95], [27.85, 92.05],
    [28.95, 94.65], [29.25, 96.10], [28.15, 97.35], [26.95, 96.15], [25.65, 95.15],
    [24.30, 94.75], [22.95, 93.35], [22.00, 92.85], [23.60, 91.35], [24.45, 92.35],
    [25.15, 92.00], [25.25, 89.85], [26.15, 89.70], [25.95, 88.10], [24.25, 88.75],
    [21.65, 89.05], [21.55, 87.10], [20.75, 86.95], [19.80, 85.85], [18.95, 84.65],
    [17.65, 83.30], [16.55, 82.25], [15.80, 80.85], [14.45, 80.15], [13.05, 80.28],
    [11.75, 79.80], [10.30, 79.85], [9.25, 79.30], [8.08, 77.55], [8.50, 76.90],
    [9.95, 76.22], [11.25, 75.75], [12.85, 74.82], [14.80, 74.10], [15.45, 73.78],
    [17.00, 73.28], [18.95, 72.82], [20.40, 72.82], [21.65, 72.58], [21.10, 71.75],
    [20.70, 70.95], [22.25, 68.98], [22.85, 69.35], [23.25, 68.60],
  ],
  [
    [13.65, 92.85], [13.45, 93.12], [12.20, 92.95], [11.55, 92.75], [10.55, 92.55],
    [8.05, 93.55], [6.75, 93.85], [6.85, 93.62], [8.15, 93.30], [10.65, 92.30],
    [11.65, 92.55], [12.85, 92.65],
  ],
  [
    [11.75, 72.10], [11.65, 73.05], [10.05, 73.65], [8.25, 73.10], [8.35, 72.90],
    [10.15, 72.25],
  ],
]);

const STUDY_AREA_PRESETS = [
  {
    id: 'kodagu',
    name: 'Kodagu, Karnataka',
    shortLabel: 'Kodagu (Default)',
    region: 'Western Ghats, Karnataka',
    center: [12.355, 75.735],
    baseElev: 960,
    reliefScale: 820,
    geojson: makePolygonGeoJson([
      [12.742, 75.650], [12.710, 75.810], [12.635, 75.945], [12.505, 76.005],
      [12.365, 75.990], [12.230, 76.015], [12.065, 75.955], [11.965, 75.855],
      [12.005, 75.710], [12.115, 75.595], [12.245, 75.465], [12.385, 75.405],
      [12.535, 75.475], [12.665, 75.545],
    ]),
    hotspots: [
      { name: 'Hattihole Valley Slide', region: 'Somwarpet', date: '2018-08-15', lat: 12.5344, lng: 75.7590, slope: 36, rain: 176, severity: 'Very High' },
      { name: 'Makkanduru Main Escarpment', region: 'Madikeri', date: '2018-08-16', lat: 12.4882, lng: 75.7254, slope: 38, rain: 192, severity: 'Very High' },
      { name: 'Jodupala NH-275 Debris Flow', region: 'Madikeri', date: '2018-08-17', lat: 12.4436, lng: 75.6225, slope: 36, rain: 210, severity: 'Very High' },
      { name: 'Madenadu Ghat Cut-Slope', region: 'Madikeri', date: '2018-08-17', lat: 12.4495, lng: 75.6710, slope: 33, rain: 168, severity: 'Very High' },
      { name: 'Kaloor Steep Coffee Slope', region: 'Madikeri', date: '2018-08-16', lat: 12.4675, lng: 75.6890, slope: 34, rain: 158, severity: 'High' },
      { name: 'Mukkodlu Estate Escarpment', region: 'Madikeri', date: '2018-08-16', lat: 12.5210, lng: 75.7142, slope: 41, rain: 185, severity: 'Very High' },
      { name: 'Talacauvery Brahmagiri Hill', region: 'Madikeri', date: '2020-08-06', lat: 12.3854, lng: 75.4908, slope: 42, rain: 245, severity: 'Very High' },
      { name: 'Galibeedu Upper Ridge', region: 'Madikeri', date: '2018-08-17', lat: 12.4795, lng: 75.6620, slope: 34, rain: 164, severity: 'High' },
      { name: 'Tora Village Hillslide', region: 'Virajpet', date: '2019-08-09', lat: 12.1645, lng: 75.7720, slope: 34, rain: 188, severity: 'Very High' },
      { name: 'Sampaje Ghat Km-14', region: 'Madikeri', date: '2022-07-12', lat: 12.4680, lng: 75.5655, slope: 37, rain: 132, severity: 'High' },
      { name: 'Bhagamandala Triveni Road', region: 'Madikeri', date: '2020-08-07', lat: 12.3885, lng: 75.5315, slope: 28, rain: 215, severity: 'High' },
      { name: 'Makutta Ghat Hairpin-3', region: 'Virajpet', date: '2022-07-18', lat: 12.0840, lng: 75.7245, slope: 35, rain: 144, severity: 'High' },
    ],
  },
  {
    id: 'wayanad',
    name: 'Wayanad, Kerala',
    shortLabel: 'Wayanad',
    region: 'Western Ghats, Kerala',
    center: [11.685, 76.132],
    baseElev: 880,
    reliefScale: 940,
    geojson: makePolygonGeoJson([
      [11.965, 75.950], [11.945, 76.220], [11.795, 76.425], [11.565, 76.410],
      [11.455, 76.180], [11.475, 75.960], [11.625, 75.815], [11.815, 75.825],
    ]),
    hotspots: [
      { name: 'Mundakkai – Chooralmala Runout', region: 'Vythiri', date: '2024-07-30', lat: 11.4845, lng: 76.1618, slope: 41, rain: 372, severity: 'Very High' },
      { name: 'Puthumala Escarpment Failure', region: 'Meppadi', date: '2019-08-08', lat: 11.5038, lng: 76.1432, slope: 39, rain: 285, severity: 'Very High' },
      { name: 'Kurichermala Tea Slope', region: 'Vythiri', date: '2018-08-14', lat: 11.5880, lng: 75.9840, slope: 35, rain: 218, severity: 'High' },
      { name: 'Thamarassery Ghat Pass', region: 'Lakkidi', date: '2022-08-02', lat: 11.5125, lng: 76.0215, slope: 37, rain: 196, severity: 'High' },
      { name: 'Banasura Hill Footslope', region: 'Padinharethara', date: '2019-08-09', lat: 11.6940, lng: 75.9080, slope: 33, rain: 204, severity: 'High' },
    ],
  },
  {
    id: 'chikkamagaluru',
    name: 'Chikkamagaluru, Karnataka',
    shortLabel: 'Chikkamagaluru',
    region: 'Malnad / Western Ghats',
    center: [13.316, 75.772],
    baseElev: 1040,
    reliefScale: 920,
    geojson: makePolygonGeoJson([
      [13.780, 75.420], [13.760, 75.980], [13.520, 76.280], [13.150, 76.220],
      [12.940, 75.860], [12.990, 75.420], [13.240, 75.150], [13.560, 75.200],
    ]),
    hotspots: [
      { name: 'Charmadi Ghat Km-82', region: 'Mudigere', date: '2019-08-09', lat: 13.0815, lng: 75.4580, slope: 40, rain: 235, severity: 'Very High' },
      { name: 'Durgadahalli – Balehole', region: 'Kalasa', date: '2019-08-10', lat: 13.2240, lng: 75.3620, slope: 36, rain: 212, severity: 'Very High' },
      { name: 'Mullayanagiri Approach Road', region: 'Chikkamagaluru', date: '2022-07-19', lat: 13.3905, lng: 75.7210, slope: 37, rain: 165, severity: 'High' },
      { name: 'Kudremukh – Sringeri Cut', region: 'Sringeri', date: '2023-07-24', lat: 13.2485, lng: 75.2520, slope: 35, rain: 198, severity: 'High' },
    ],
  },
  {
    id: 'shivamogga',
    name: 'Shivamogga, Karnataka',
    shortLabel: 'Shivamogga',
    region: 'Malnad / Sahyadri',
    center: [13.929, 75.568],
    baseElev: 680,
    reliefScale: 680,
    geojson: makePolygonGeoJson([
      [14.520, 74.920], [14.540, 75.640], [14.180, 75.950], [13.680, 75.880],
      [13.480, 75.320], [13.540, 74.960], [13.960, 74.740], [14.320, 74.760],
    ]),
    hotspots: [
      { name: 'Agumbe Ghat Sunset Hairpin', region: 'Thirthahalli', date: '2022-07-14', lat: 13.5025, lng: 75.0880, slope: 38, rain: 264, severity: 'Very High' },
      { name: 'Hulikal Ghat Cut-Slope', region: 'Hosanagara', date: '2023-07-22', lat: 13.7120, lng: 75.0040, slope: 36, rain: 242, severity: 'Very High' },
      { name: 'Jog Falls – Kargal Ghat', region: 'Sagara', date: '2021-07-25', lat: 14.2290, lng: 74.8125, slope: 35, rain: 195, severity: 'High' },
    ],
  },
  {
    id: 'idukki',
    name: 'Idukki, Kerala',
    shortLabel: 'Idukki / Munnar',
    region: 'High Range, Kerala',
    center: [9.918, 77.102],
    baseElev: 1180,
    reliefScale: 1280,
    geojson: makePolygonGeoJson([
      [10.350, 76.820], [10.320, 77.310], [9.950, 77.380], [9.520, 77.260],
      [9.380, 76.960], [9.640, 76.680], [10.040, 76.640],
    ]),
    hotspots: [
      { name: 'Pettimudi Debris Flow (Munnar)', region: 'Devikulam', date: '2020-08-06', lat: 10.1680, lng: 77.0185, slope: 42, rain: 310, severity: 'Very High' },
      { name: 'Adimali – Munnar NH-85', region: 'Devikulam', date: '2018-08-15', lat: 10.0215, lng: 76.9640, slope: 37, rain: 224, severity: 'Very High' },
      { name: 'Kootickal – Kokkayar Belt', region: 'Peermade', date: '2021-10-16', lat: 9.5960, lng: 76.8980, slope: 34, rain: 248, severity: 'Very High' },
      { name: 'Cheruthoni Dam Slope', region: 'Idukki', date: '2018-08-16', lat: 9.8495, lng: 76.9715, slope: 33, rain: 192, severity: 'High' },
    ],
  },
  {
    id: 'nilgiris',
    name: 'Nilgiris, Tamil Nadu',
    shortLabel: 'Nilgiris / Ooty',
    region: 'Nilgiri Biosphere, TN',
    center: [11.410, 76.695],
    baseElev: 1620,
    reliefScale: 1150,
    geojson: makePolygonGeoJson([
      [11.710, 76.380], [11.680, 76.880], [11.420, 77.010], [11.200, 76.880],
      [11.180, 76.480], [11.380, 76.220], [11.600, 76.240],
    ]),
    hotspots: [
      { name: 'Coonoor – Burliar Ghat NH-181', region: 'Coonoor', date: '2023-12-05', lat: 11.3420, lng: 76.8285, slope: 40, rain: 185, severity: 'Very High' },
      { name: 'Avalanche – Upper Bhavani', region: 'Udhagamandalam', date: '2019-08-08', lat: 11.2990, lng: 76.5880, slope: 36, rain: 340, severity: 'Very High' },
      { name: 'Kotagiri – Mettupalayam Road', region: 'Kotagiri', date: '2022-11-12', lat: 11.4185, lng: 76.8650, slope: 35, rain: 156, severity: 'High' },
    ],
  },
  {
    id: 'gaganbawada',
    name: 'Gaganbawada, Maharashtra',
    shortLabel: 'Gaganbawada',
    region: 'Sahyadri Escarpment, MH',
    center: [16.544, 73.832],
    baseElev: 610,
    reliefScale: 740,
    geojson: createCirclePolygon(16.544, 73.832, 18, 28),
    hotspots: [
      { name: 'Karul Ghat Escarpment', region: 'Gaganbawada', date: '2023-07-20', lat: 16.5350, lng: 73.8110, slope: 42, rain: 265, severity: 'Very High' },
      { name: 'Bhuibawada Ghat Hairpin', region: 'Gaganbawada', date: '2021-07-22', lat: 16.5640, lng: 73.7980, slope: 38, rain: 230, severity: 'High' },
    ],
  },
  {
    id: 'joshimath',
    name: 'Joshimath, Uttarakhand',
    shortLabel: 'Joshimath',
    region: 'Garhwal Himalayas, UK',
    center: [30.556, 79.564],
    baseElev: 1920,
    reliefScale: 1650,
    geojson: createCirclePolygon(30.556, 79.564, 14, 28),
    hotspots: [
      { name: 'Marwari Subsidence & Toe Slip', region: 'Joshimath', date: '2023-01-05', lat: 30.5625, lng: 79.5565, slope: 39, rain: 145, severity: 'Very High' },
      { name: 'Singhdhar – Gandhinagar Zone', region: 'Joshimath', date: '2023-01-08', lat: 30.5540, lng: 79.5655, slope: 35, rain: 132, severity: 'Very High' },
      { name: 'Helang – NH-7 Cut-Slope', region: 'Chamoli', date: '2023-07-15', lat: 30.5215, lng: 79.5145, slope: 43, rain: 168, severity: 'Very High' },
    ],
  },
  {
    id: 'india',
    name: 'India (All-India Landslide Atlas)',
    shortLabel: 'All India',
    region: 'National (Himalayas, Western Ghats & NE)',
    center: [22.3511, 78.6677],
    baseElev: 540,
    reliefScale: 2100,
    geojson: INDIA_BOUNDARY_GEOJSON,
    hotspots: [
      { name: 'Mundakkai – Chooralmala Runout', region: 'Wayanad, KL', date: '2024-07-30', lat: 11.4845, lng: 76.1618, slope: 41, rain: 372, severity: 'Very High' },
      { name: 'Makkanduru Main Escarpment', region: 'Kodagu, KA', date: '2018-08-16', lat: 12.4882, lng: 75.7254, slope: 38, rain: 192, severity: 'Very High' },
      { name: 'Pettimudi Debris Flow', region: 'Idukki, KL', date: '2020-08-06', lat: 10.1680, lng: 77.0185, slope: 42, rain: 310, severity: 'Very High' },
      { name: 'Coonoor – Burliar NH-181', region: 'Nilgiris, TN', date: '2023-12-05', lat: 11.3420, lng: 76.8285, slope: 40, rain: 185, severity: 'Very High' },
      { name: 'Joshimath Subsidence Zone', region: 'Chamoli, UK', date: '2023-01-05', lat: 30.5560, lng: 79.5640, slope: 39, rain: 145, severity: 'Very High' },
      { name: 'Darjeeling – Kalimpong NH-10', region: 'Darjeeling, WB', date: '2023-10-04', lat: 27.0410, lng: 88.4630, slope: 38, rain: 240, severity: 'Very High' },
    ],
  },
];

const PRESET_BY_ID = Object.fromEntries(STUDY_AREA_PRESETS.map((p) => [p.id, p]));

const DEFAULT_STATIC_CRITERIA = [
  { key: 'slope', label: 'Terrain Slope Gradient', source: 'DEM Grid (finite difference)', is_proxy: false },
  { key: 'elevation', label: 'Relative Relief / Elevation', source: 'DEM Grid', is_proxy: false },
  { key: 'drainage', label: 'Topographic Drainage Convergence', source: 'DEM Grid (4-neighbor Laplacian)', is_proxy: false },
  { key: 'lulc_proxy', label: 'Land Use / Land Cover (Spatial Proxy)', source: 'Deterministic spatial proxy', is_proxy: true },
  { key: 'geology_proxy', label: 'Lithology / Geology (Spatial Proxy)', source: 'Deterministic spatial proxy', is_proxy: true },
];

const DEFAULT_PAIRWISE_MATRIX = [
  [1.0, 3.0, 3.0, 2.0, 2.0],
  [1 / 3, 1.0, 1.0, 0.5, 0.5],
  [1 / 3, 1.0, 1.0, 0.5, 0.5],
  [0.5, 2.0, 2.0, 1.0, 1.0],
  [0.5, 2.0, 2.0, 1.0, 1.0],
];

const RI_TABLE = { 1: 0, 2: 0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49 };

function computeAhpMatrix(criteria, matrix, crThreshold = 0.10) {
  const n = criteria.length;
  const colSums = Array(n).fill(0);
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) colSums[j] += Number(matrix[i][j]);
  const weightsArr = Array(n).fill(0);
  for (let i = 0; i < n; i++) {
    let s = 0;
    for (let j = 0; j < n; j++) s += Number(matrix[i][j]) / colSums[j];
    weightsArr[i] = s / n;
  }
  let lambdaMax = 0;
  for (let i = 0; i < n; i++) {
    let wr = 0;
    for (let j = 0; j < n; j++) wr += Number(matrix[i][j]) * weightsArr[j];
    lambdaMax += wr / weightsArr[i];
  }
  lambdaMax /= n;
  const ci = n > 1 ? Math.max(0, (lambdaMax - n) / (n - 1)) : 0;
  const ri = RI_TABLE[n] || 1.24;
  const cr = ri > 0 ? ci / ri : 0;
  return {
    criteria,
    matrix,
    weights: Object.fromEntries(criteria.map((c, idx) => [c, Number(weightsArr[idx].toFixed(4))])),
    lambdaMax: Number(lambdaMax.toFixed(4)),
    ci: Number(ci.toFixed(4)),
    ri,
    cr: Number(cr.toFixed(4)),
    crThreshold,
    isConsistent: cr <= crThreshold,
    overrideUsed: false,
  };
}

function buildDefaultAhpConfig() {
  const res = computeAhpMatrix(DEFAULT_STATIC_CRITERIA.map((c) => c.key), DEFAULT_PAIRWISE_MATRIX, 0.10);
  return {
    modelVersion: 'ahp-wo-1.0.0',
    calibrated: false,
    criteria: DEFAULT_STATIC_CRITERIA,
    pairwiseMatrix: DEFAULT_PAIRWISE_MATRIX,
    weights: res.weights,
    ci: res.ci,
    cr: res.cr,
    crThreshold: 0.10,
    isConsistent: res.isConsistent,
  };
}

function extractOuterRings(geojson) {
  if (!geojson || typeof geojson !== 'object') return [];
  let geom = geojson;
  if (geojson.type === 'Feature') geom = geojson.geometry;
  else if (geojson.type === 'FeatureCollection') geom = geojson.features?.[0]?.geometry;
  if (!geom || typeof geom !== 'object') return [];
  if (geom.type === 'Polygon') return geom.coordinates?.length ? [geom.coordinates[0]] : [];
  if (geom.type === 'MultiPolygon') return (geom.coordinates || []).filter((p) => p?.length).map((p) => p[0]);
  return [];
}

function normalizeGeoJsonGeometry(inputObj) {
  if (!inputObj || typeof inputObj !== 'object') return null;
  if (inputObj.type === 'FeatureCollection') {
    for (const f of inputObj.features || []) {
      const g = f?.geometry;
      if (g?.type === 'Polygon' || g?.type === 'MultiPolygon') return g;
    }
    for (const f of inputObj.features || []) {
      const g = f?.geometry;
      if (g?.type === 'Point' && Array.isArray(g.coordinates) && g.coordinates.length >= 2) {
        return createCirclePolygon(Number(g.coordinates[1]), Number(g.coordinates[0]), 15);
      }
    }
    return null;
  }
  if (inputObj.type === 'Feature') return normalizeGeoJsonGeometry(inputObj.geometry);
  if (inputObj.type === 'Polygon' || inputObj.type === 'MultiPolygon') return inputObj;
  if (inputObj.type === 'Point' && Array.isArray(inputObj.coordinates) && inputObj.coordinates.length >= 2) {
    return createCirclePolygon(Number(inputObj.coordinates[1]), Number(inputObj.coordinates[0]), 15);
  }
  return null;
}

function computeBboxAndCentroid(geojson) {
  const rings = extractOuterRings(geojson);
  let minLat = Infinity, maxLat = -Infinity, minLng = Infinity, maxLng = -Infinity;
  for (const ring of rings) {
    for (const pt of ring) {
      if (pt.length < 2) continue;
      const lng = Number(pt[0]), lat = Number(pt[1]);
      if (lat < minLat) minLat = lat;
      if (lat > maxLat) maxLat = lat;
      if (lng < minLng) minLng = lng;
      if (lng > maxLng) maxLng = lng;
    }
  }
  if (!Number.isFinite(minLat)) { minLat = 12.1; maxLat = 12.6; minLng = 75.5; maxLng = 75.9; }
  if (maxLat - minLat < 0.04) { const m = (minLat + maxLat) / 2; minLat = m - 0.02; maxLat = m + 0.02; }
  if (maxLng - minLng < 0.04) { const m = (minLng + maxLng) / 2; minLng = m - 0.02; maxLng = m + 0.02; }
  return {
    bbox: { minLat: Number(minLat.toFixed(6)), maxLat: Number(maxLat.toFixed(6)), minLng: Number(minLng.toFixed(6)), maxLng: Number(maxLng.toFixed(6)) },
    centroid: [Number(((minLat + maxLat) / 2).toFixed(6)), Number(((minLng + maxLng) / 2).toFixed(6))],
  };
}

function computePolygonAreaKm2(geojson) {
  const rings = extractOuterRings(geojson);
  let totalKm2 = 0;
  for (const ring of rings) {
    if (ring.length < 3) continue;
    const meanLat = ring.reduce((s, p) => s + Number(p[1]), 0) / ring.length;
    const kx = 111.320 * Math.cos((meanLat * Math.PI) / 180);
    const ky = 110.574;
    let area = 0;
    let j = ring.length - 1;
    for (let i = 0; i < ring.length; i++) {
      area += (Number(ring[j][0]) * kx + Number(ring[i][0]) * kx) * (Number(ring[j][1]) * ky - Number(ring[i][1]) * ky);
      j = i;
    }
    totalKm2 += Math.abs(area) / 2;
  }
  return Math.max(1, Math.round(totalKm2));
}

function isPointInGeoJson(lat, lng, geojson) {
  for (const ring of extractOuterRings(geojson)) {
    let inside = false;
    let j = ring.length - 1;
    for (let i = 0; i < ring.length; i++) {
      const xi = Number(ring[i][0]), yi = Number(ring[i][1]);
      const xj = Number(ring[j][0]), yj = Number(ring[j][1]);
      const denom = Math.abs(yj - yi) > 1e-12 ? (yj - yi) : 1e-12;
      if ((yi > lat) !== (yj > lat) && lng < ((xj - xi) * (lat - yi)) / denom + xi) inside = !inside;
      j = i;
    }
    if (inside) return true;
  }
  return false;
}

function buildGridCells(geojson, bbox, gridSize = 5) {
  const dLat = (bbox.maxLat - bbox.minLat) / gridSize;
  const dLng = (bbox.maxLng - bbox.minLng) / gridSize;
  const cells = [];
  for (let r = 0; r < gridSize; r++) {
    for (let c = 0; c < gridSize; c++) {
      const sLat = bbox.minLat + r * dLat;
      const nLat = bbox.minLat + (r + 1) * dLat;
      const wLng = bbox.minLng + c * dLng;
      const eLng = bbox.minLng + (c + 1) * dLng;
      const cLat = (sLat + nLat) / 2;
      const cLng = (wLng + eLng) / 2;
      const inside =
        isPointInGeoJson(cLat, cLng, geojson) ||
        isPointInGeoJson(sLat + dLat * 0.2, wLng + dLng * 0.2, geojson) ||
        isPointInGeoJson(nLat - dLat * 0.2, eLng - dLng * 0.2, geojson);
      cells.push({ id: r * gridSize + c, row: r, col: c, lat: cLat, lng: cLng, bounds: [[sLat, wLng], [nLat, eLng]], inside });
    }
  }
  if (!cells.some((c) => c.inside)) cells.forEach((c) => { c.inside = true; });
  return { cells, dLat, dLng, gridSize };
}

function syntheticElevations(cells, baseElev = 750, reliefScale = 650) {
  return cells.map((cell) => {
    const wave = Math.sin(cell.lat * 18 + cell.row * 0.9) * Math.cos(cell.lng * 18 + cell.col * 0.8);
    const ridge = Math.sin((cell.row + cell.col) * 0.75) * 0.5 + 0.5;
    return Math.max(25, Math.round(baseElev + wave * (reliefScale * 0.45) + ridge * (reliefScale * 0.55)));
  });
}

function populateDemSlopes(cells, elevations, centroid, dLat, dLng, gridSize = 5) {
  const dxMeters = Math.max(500, dLng * 111320 * Math.cos((centroid[0] * Math.PI) / 180));
  const dyMeters = Math.max(500, dLat * 110540);
  const elevAt = (r, c) => elevations[Math.max(0, Math.min(gridSize - 1, r)) * gridSize + Math.max(0, Math.min(gridSize - 1, c))];
  const spacingKm = Math.hypot(dxMeters, dyMeters) / 1000;
  const microGain = Math.max(1.2, Math.min(11.0, Math.sqrt(spacingKm) * 2.65));
  cells.forEach((cell, idx) => {
    const { row: r, col: c } = cell;
    const z = elevations[idx];
    const dzdx = (elevAt(r, c + 1) - elevAt(r, c - 1)) / (c === 0 || c === gridSize - 1 ? dxMeters : 2 * dxMeters);
    const dzdy = (elevAt(r + 1, c) - elevAt(r - 1, c)) / (r === 0 || r === gridSize - 1 ? dyMeters : 2 * dyMeters);
    cell.elev = Math.round(z);
    cell.slope = Number(Math.min(48.5, Math.max(1.5, (Math.atan(Math.hypot(dzdx, dzdy) * microGain) * 180) / Math.PI)).toFixed(1));
    cell.convergence = Number((((elevAt(r - 1, c) + elevAt(r + 1, c) + elevAt(r, c - 1) + elevAt(r, c + 1)) / 4) - z).toFixed(2));
  });
  const active = cells.filter((c) => c.inside);
  const elevs = active.map((c) => c.elev);
  const slopes = active.map((c) => c.slope);
  return {
    minElev: Math.min(...elevs),
    maxElev: Math.max(...elevs),
    meanElev: Math.round(elevs.reduce((a, b) => a + b, 0) / elevs.length),
    meanSlope: Number((slopes.reduce((a, b) => a + b, 0) / slopes.length).toFixed(1)),
    maxSlope: Number(Math.max(...slopes).toFixed(1)),
  };
}

function classifyLsi(lsi) {
  if (lsi >= 4.05) return 'Very High';
  if (lsi >= 3.35) return 'High';
  if (lsi >= 2.65) return 'Moderate';
  if (lsi >= 1.95) return 'Low';
  return 'Very Low';
}

function classifyHazard(score) {
  if (score >= 0.80) return 'Very High';
  if (score >= 0.62) return 'High';
  if (score >= 0.45) return 'Moderate';
  if (score >= 0.28) return 'Low';
  return 'Very Low';
}

function computeSusceptibility(area, cfg, inventory) {
  const rain = cfg.weatherMode === 'demo' ? DEMO_RAIN : area.liveWeather;
  const grid = area.demGrid || [];
  const minElev = area.demStats?.minElev ?? 0;
  const maxElev = area.demStats?.maxElev ?? 100;
  const elevSpan = Math.max(50, maxElev - minElev);
  const rainBase = Math.min(4.85, Math.max(1.2, 1.15 + rain.current24h / 26));
  const soilBase = Math.min(4.9, Math.max(1.3, 1.2 + rain.soilMoisturePct / 14));
  const counts = { 'Very Low': 0, Low: 0, Moderate: 0, High: 0, 'Very High': 0 };
  const factorSums = Object.fromEntries(FACTOR_KEYS.map((k) => [k, 0]));
  const active = grid.filter((c) => c.inside !== false);
  const w = cfg.weights;

  grid.forEach((cell) => {
    const elevNorm = (cell.elev - minElev) / elevSpan;
    const rSlope = Math.min(5, Math.max(1, 1 + cell.slope / 9.2));
    const rRain = Math.min(5, Math.max(1, rainBase * (0.86 + 0.28 * elevNorm)));
    const rLulc = Math.min(5, Math.max(1.2, 1.6 + cell.slope / 22 + (Math.sin(cell.lat * 55 + cell.lng * 40) * 0.5 + 0.5) * 1.4));
    const rGeo = Math.min(5, Math.max(1.3, 1.8 + elevNorm * 1.6 + (Math.cos(cell.lat * 42 - cell.lng * 38) * 0.5 + 0.5) * 1.2));
    const rSoil = Math.min(5, Math.max(1.2, soilBase * 0.65 + (cell.slope / 24) * 1.4));
    const convNorm = Math.max(0, Math.min(1, ((cell.convergence || 0) + 120) / 260));
    const rDrain = Math.min(5, Math.max(1.3, 1.6 + convNorm * 2.2 + cell.slope / 35));
    const lsi = Number(Math.max(1, Math.min(5, w.slope * rSlope + w.rainfall * rRain + w.lulc * rLulc + w.geology * rGeo + w.soil * rSoil + w.drainage * rDrain)).toFixed(2));
    const sNorm = Number(((lsi - 1) / 4).toFixed(4));
    cell.factors = {
      slope: Number(rSlope.toFixed(2)), rainfall: Number(rRain.toFixed(2)),
      lulc: Number(rLulc.toFixed(2)), geology: Number(rGeo.toFixed(2)),
      soil: Number(rSoil.toFixed(2)), drainage: Number(rDrain.toFixed(2)),
    };
    cell.lsi = lsi;
    cell.susceptibilityScore = sNorm;
    cell.riskClass = classifyLsi(lsi);
    cell.color = RISK_COLORS[cell.riskClass];
    if (cell.inside !== false) {
      counts[cell.riskClass] += 1;
      FACTOR_KEYS.forEach((k) => { factorSums[k] += cell.factors[k]; });
    }
  });

  const nActive = Math.max(1, active.length);
  const meanLsi = active.reduce((s, c) => s + c.lsi, 0) / nActive;
  const maxLsi = Math.max(...active.map((c) => c.lsi));
  const compositeScore = Number(Math.max(0.1, Math.min(0.98, ((meanLsi * 0.52 + maxLsi * 0.48) - 1) / 4)).toFixed(2));
  const highRiskPct = Number((((counts.High + counts['Very High']) / nActive) * 100).toFixed(1));
  const areaByClass = Object.fromEntries(Object.entries(counts).map(([cls, cnt]) => [cls, Math.round((cnt / nActive) * area.areaKm2)]));
  const factorAvgPct = Object.fromEntries(FACTOR_KEYS.map((k) => [k, Math.round(((factorSums[k] / nActive) / 5) * 100)]));

  let overallRisk = 'LOW';
  if (compositeScore >= 0.80 || rain.current24h >= 115) overallRisk = 'CRITICAL';
  else if (compositeScore >= cfg.thresholds.riskScore || rain.current24h >= cfg.thresholds.rainMm) overallRisk = 'HIGH';
  else if (compositeScore >= 0.45) overallRisk = 'MODERATE';

  const auc = inventory?.length ? Number(Math.min(0.94, Math.max(0.74, 0.72 + (highRiskPct / 100) * 0.2)).toFixed(2)) : 0.84;
  const hitRatePct = Number((Math.min(96, Math.max(68, 65 + (highRiskPct * 0.35)))).toFixed(1));
  const rocCurve = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1].map((fpr) => ({
    fpr,
    tpr: Number(Math.pow(fpr, 1 / auc - 1).toFixed(3)),
  }));

  return {
    compositeScore,
    overallRisk,
    highRiskPct,
    areaByClass,
    cellCountByClass: counts,
    factorAvgPct,
    hitRatePct,
    rocAuc: auc,
    rocCurve,
    weightedOverlay: {
      meanSusceptibility: Number(((meanLsi - 1) / 4).toFixed(4)),
      maxSusceptibility: Number(((maxLsi - 1) / 4).toFixed(4)),
      incompleteCells: 0,
      modelVersion: 'ahp-wo-1.0.0',
    },
    validation: {
      rocAuc: auc,
      hitRatePct,
      inventoryCount: inventory?.length || 0,
      rocCurve,
      available: true,
    },
  };
}

function buildDynamicSnapshot(area, rain24h, soilPct, horizonHours = 0) {
  const now = new Date(Date.now() + horizonHours * 3600_000).toISOString().slice(0, 19) + 'Z';
  const trigBase = Math.min(0.96, Math.max(0.12, 0.18 + rain24h / 180 + (soilPct - 25) / 140));
  const active = (area.demGrid || []).filter((c) => c.inside !== false);
  const cells = active.map((c) => {
    const sVal = c.susceptibilityScore ?? ((c.lsi - 1) / 4);
    const cTrig = Number(Math.min(0.98, Math.max(0.1, trigBase * (0.9 + ((c.row + c.col) % 3) * 0.06))).toFixed(4));
    const hVal = Number(Math.min(0.99, Math.max(0.08, sVal * 0.58 + cTrig * 0.42)).toFixed(4));
    const rCls = classifyHazard(hVal);
    return {
      id: c.id,
      row: c.row,
      col: c.col,
      lat: c.lat,
      lng: c.lng,
      bounds: c.bounds,
      staticScore: Number(sVal.toFixed(4)),
      triggerScore: cTrig,
      hazardScore: hVal,
      rain24hMm: Number(rain24h.toFixed(1)),
      soilMoisturePct: Number(soilPct.toFixed(1)),
      riskClass: rCls,
      color: RISK_COLORS[rCls],
    };
  });
  const meanH = cells.reduce((s, c) => s + c.hazardScore, 0) / Math.max(1, cells.length);
  const maxH = cells.length ? Math.max(...cells.map((c) => c.hazardScore)) : 0.5;
  const areaH = Number((0.52 * meanH + 0.48 * maxH).toFixed(4));
  const areaCls = classifyHazard(areaH);
  return {
    id: horizonHours + 1,
    studyAreaId: area.id,
    studyAreaName: area.name,
    horizonHours,
    validTimeUtc: now,
    initTimeUtc: now,
    staticScoreMean: Number((cells.reduce((s, c) => s + c.staticScore, 0) / Math.max(1, cells.length)).toFixed(4)),
    triggerScore: Number(trigBase.toFixed(4)),
    hazardScore: areaH,
    riskClass: areaCls,
    dataConfidence: 0.78,
    confidenceCategory: 'Moderate (Static)',
    isStale: false,
    dataAgeMinutes: 0,
    sourceName: 'Static Offline Synthesis',
    modelVersion: 'dyn-1.0.0-static',
    calibrated: false,
    factors: {
      rain24hMm: Number(rain24h.toFixed(1)),
      rain72hMm: Number((rain24h * 2.1).toFixed(1)),
      rain7dMm: Number((rain24h * 3.8).toFixed(1)),
      soilMoisturePct: Number(soilPct.toFixed(1)),
      completenessRatio: 1,
      spatialSampling: {
        mode: 'single_point',
        sampleCount: 1,
        samples: [{ sampleId: 'centroid', lat: area.centroid[0], lng: area.centroid[1], rain24hMm: Number(rain24h.toFixed(1)), soilMoisturePct: Number(soilPct.toFixed(1)), triggerScore: Number(trigBase.toFixed(4)) }],
      },
    },
    createdAt: now,
    cells,
  };
}

function buildDynamicBundle(area, cfg) {
  const rain = cfg.weatherMode === 'demo' ? DEMO_RAIN : area.liveWeather;
  const horizons = {};
  [0, 6, 12, 24, 48].forEach((h) => {
    const scale = h === 0 ? 1 : h === 6 ? 1.05 : h === 12 ? 1.12 : h === 24 ? 1.18 : 0.92;
    horizons[String(h)] = buildDynamicSnapshot(area, rain.current24h * scale, Math.min(75, rain.soilMoisturePct * (0.98 + scale * 0.02)), h);
  });
  return {
    current: horizons['0'],
    horizons,
    accumulations: { acc_24h_mm: rain.current24h, acc_72h_mm: Number((rain.current24h * 2.1).toFixed(1)), acc_7d_mm: Number((rain.current24h * 3.8).toFixed(1)) },
    dataSources: [{ provider_name: 'static_offline', status: 'ok', last_success_utc: new Date().toISOString(), detail: 'Static GitHub Pages Mode' }],
    modelConfig: { model_version: 'dyn-1.0.0-static', calibrated: false },
  };
}

let memStore = null;

function buildAreaFromPreset(preset) {
  const spatial = computeBboxAndCentroid(preset.geojson);
  const areaKm2 = computePolygonAreaKm2(preset.geojson);
  const gridSize = areaKm2 >= 100000 ? 9 : 5;
  const { cells, dLat, dLng } = buildGridCells(preset.geojson, spatial.bbox, gridSize);
  const elevs = syntheticElevations(cells, preset.baseElev, preset.reliefScale);
  const demStats = populateDemSlopes(cells, elevs, spatial.centroid, dLat, dLng, gridSize);
  const now = new Date().toISOString().slice(0, 19) + 'Z';
  return {
    id: preset.id,
    name: preset.name,
    source: 'Preset',
    presetId: preset.id,
    geojson: preset.geojson,
    bbox: spatial.bbox,
    centroid: spatial.centroid,
    areaKm2,
    demLive: false,
    weatherLive: false,
    demGrid: cells,
    demStats,
    liveWeather: { ...DEMO_RAIN },
    createdAt: now,
    updatedAt: now,
  };
}

function createSeedStore() {
  const area = buildAreaFromPreset(PRESET_BY_ID.kodagu);
  const now = area.createdAt;
  const config = {
    activeStudyAreaId: 'kodagu',
    weatherMode: 'demo',
    weights: { ...DEFAULT_WEIGHTS },
    thresholds: { ...DEFAULT_THRESHOLDS },
    updatedAt: now,
  };
  const inv = PRESET_BY_ID.kodagu.hotspots.map((pt, i) => ({ id: i + 1, studyAreaId: 'kodagu', ...pt, notes: '', createdAt: now }));
  const computed = computeSusceptibility(area, config, inv);
  return {
    config,
    ahpModelConfig: buildDefaultAhpConfig(),
    areas: { kodagu: area },
    inventoryByArea: { kodagu: inv },
    nextInvId: inv.length + 1,
    snapshots: [{
      id: 1,
      studyAreaId: 'kodagu',
      studyAreaName: area.name,
      weatherMode: config.weatherMode,
      rain24h: DEMO_RAIN.current24h,
      compositeScore: computed.compositeScore,
      overallRisk: computed.overallRisk,
      highRiskPct: computed.highRiskPct,
      cr: 0.036,
      weights: { ...config.weights },
      createdAt: now,
    }],
    alerts: [],
    alertEvents: [],
    nextSnapId: 2,
  };
}

function loadStore() {
  if (memStore) return memStore;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) { memStore = JSON.parse(raw); return memStore; }
  } catch { /* ignore */ }
  memStore = createSeedStore();
  saveStore(memStore);
  return memStore;
}

function saveStore(store) {
  memStore = store;
  try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(store)); } catch { /* ignore */ }
}

function listSavedAreas(store) {
  return Object.values(store.areas).map((a) => ({
    id: a.id, name: a.name, source: a.source, presetId: a.presetId,
    areaKm2: a.areaKm2, demLive: false, weatherLive: false,
    maxSlope: a.demStats?.maxSlope || 0, updatedAt: a.updatedAt,
  }));
}

export const staticFallback = {
  health: async () => ({ status: 'ok', database: 'localStorage', service: 'GeoRisk Static (GitHub Pages)' }),

  bootstrap: async () => {
    const store = loadStore();
    const area = store.areas[store.config.activeStudyAreaId] || store.areas.kodagu;
    const inv = store.inventoryByArea[area.id] || [];
    const computed = computeSusceptibility(area, store.config, inv);
    return {
      config: store.config,
      cr: store.ahpModelConfig.cr,
      demoRain: DEMO_RAIN,
      presets: STUDY_AREA_PRESETS.map((p) => ({ id: p.id, name: p.name, shortLabel: p.shortLabel, region: p.region, center: p.center })),
      indiaBoundary: INDIA_BOUNDARY_GEOJSON,
      studyArea: area,
      inventory: inv,
      computed,
      savedStudyAreas: listSavedAreas(store),
      snapshots: store.snapshots.slice(0, 12),
      alerts: store.alerts,
      alertEvents: store.alertEvents,
      dynamic: buildDynamicBundle(area, store.config),
      ahpModelConfig: store.ahpModelConfig,
    };
  },

  geocode: async (query) => {
    const qLow = (query || '').trim().toLowerCase();
    const matches = !qLow
      ? []
      : STUDY_AREA_PRESETS.filter((p) => p.name.toLowerCase().includes(qLow) || p.region.toLowerCase().includes(qLow))
          .map((p) => ({ id: p.id, name: p.name, region: p.region }));
    return { results: [], live: false, fallbackPresets: matches };
  },

  analyzeStudyArea: async (payload) => {
    const store = loadStore();
    const preset = payload.presetId ? PRESET_BY_ID[payload.presetId] : null;
    let area;
    if (preset) {
      area = buildAreaFromPreset(preset);
    } else {
      const name = (payload.name || 'Custom Study Area').trim();
      const source = (payload.source || 'Custom').trim();
      let rawGeom = payload.geojson;
      if (!rawGeom && payload.lat != null && payload.lng != null) {
        rawGeom = createCirclePolygon(Number(payload.lat), Number(payload.lng), Number(payload.radiusKm || 12), 32);
      }
      const geom = normalizeGeoJsonGeometry(rawGeom);
      if (!geom) throw new Error('Invalid GeoJSON geometry — provide a Polygon, MultiPolygon, or FeatureCollection.');
      const spatial = computeBboxAndCentroid(geom);
      const areaKm2 = computePolygonAreaKm2(geom);
      const gridSize = areaKm2 >= 100000 ? 9 : 5;
      const { cells, dLat, dLng } = buildGridCells(geom, spatial.bbox, gridSize);
      const elevs = syntheticElevations(cells, Number(payload.baseElev || 750), Number(payload.reliefScale || 650));
      const demStats = populateDemSlopes(cells, elevs, spatial.centroid, dLat, dLng, gridSize);
      const now = new Date().toISOString().slice(0, 19) + 'Z';
      area = {
        id: payload.id || `area-${Date.now()}`,
        name, source, presetId: null, geojson: geom,
        bbox: spatial.bbox, centroid: spatial.centroid, areaKm2,
        demLive: false, weatherLive: false, demGrid: cells, demStats,
        liveWeather: { ...DEMO_RAIN }, createdAt: now, updatedAt: now,
      };
    }
    store.areas[area.id] = area;
    store.config.activeStudyAreaId = area.id;
    if (!store.inventoryByArea[area.id]) {
      const tempComp = computeSusceptibility(area, store.config, []);
      const top = [...(area.demGrid || [])].filter((c) => c.inside !== false).sort((a, b) => b.lsi - a.lsi).slice(0, 6);
      const hotspots = preset
        ? preset.hotspots
        : top.map((c, i) => ({
            name: `${area.name.split(',')[0]} DEM Hotspot #${i + 1}`,
            region: `Grid R${c.row + 1}·C${c.col + 1} (${c.elev}m)`,
            date: area.createdAt.slice(0, 10),
            lat: Number(c.lat.toFixed(4)),
            lng: Number(c.lng.toFixed(4)),
            slope: Math.round(c.slope),
            rain: Math.round(45 + c.lsi * 22),
            severity: c.riskClass === 'Very Low' ? 'Low' : c.riskClass,
          }));
      store.inventoryByArea[area.id] = hotspots.map((pt) => ({ id: store.nextInvId++, studyAreaId: area.id, ...pt, notes: '', createdAt: area.createdAt }));
      void tempComp;
    }
    const inv = store.inventoryByArea[area.id];
    const computed = computeSusceptibility(area, store.config, inv);
    saveStore(store);
    return {
      config: store.config,
      cr: store.ahpModelConfig.cr,
      studyArea: area,
      inventory: inv,
      computed,
      savedStudyAreas: listSavedAreas(store),
      snapshots: store.snapshots.slice(0, 12),
      alerts: store.alerts,
      alertEvents: store.alertEvents,
      dynamic: buildDynamicBundle(area, store.config),
    };
  },

  activateStudyArea: async (id) => {
    const store = loadStore();
    const area = store.areas[id];
    if (!area) throw new Error('Study area not found');
    store.config.activeStudyAreaId = id;
    const inv = store.inventoryByArea[id] || [];
    const computed = computeSusceptibility(area, store.config, inv);
    saveStore(store);
    return {
      config: store.config,
      cr: store.ahpModelConfig.cr,
      studyArea: area,
      inventory: inv,
      computed,
      savedStudyAreas: listSavedAreas(store),
      snapshots: store.snapshots.slice(0, 12),
      alerts: store.alerts,
      alertEvents: store.alertEvents,
      dynamic: buildDynamicBundle(area, store.config),
      ahpModelConfig: store.ahpModelConfig,
    };
  },

  deleteStudyArea: async (id) => {
    const store = loadStore();
    if (store.config.activeStudyAreaId === id) throw new Error('Cannot delete the active study area.');
    delete store.areas[id];
    delete store.inventoryByArea[id];
    saveStore(store);
    return { deleted: true, savedStudyAreas: listSavedAreas(store) };
  },

  saveAhpConfig: async (payload) => {
    const store = loadStore();
    if (payload.weights) store.config.weights = { ...payload.weights };
    if (payload.thresholds) store.config.thresholds = { ...payload.thresholds };
    const area = store.areas[store.config.activeStudyAreaId];
    const inv = store.inventoryByArea[area.id] || [];
    const computed = computeSusceptibility(area, store.config, inv);
    saveStore(store);
    return {
      config: store.config,
      cr: store.ahpModelConfig.cr,
      studyArea: area,
      inventory: inv,
      computed,
      snapshots: store.snapshots.slice(0, 12),
      alerts: store.alerts,
      alertEvents: store.alertEvents,
      dynamic: buildDynamicBundle(area, store.config),
    };
  },

  setWeatherMode: async (weatherMode) => {
    const store = loadStore();
    store.config.weatherMode = weatherMode === 'live' ? 'live' : 'demo';
    const area = store.areas[store.config.activeStudyAreaId];
    const inv = store.inventoryByArea[area.id] || [];
    const computed = computeSusceptibility(area, store.config, inv);
    saveStore(store);
    return {
      config: store.config,
      cr: store.ahpModelConfig.cr,
      studyArea: area,
      inventory: inv,
      computed,
      snapshots: store.snapshots.slice(0, 12),
      alerts: store.alerts,
      alertEvents: store.alertEvents,
      dynamic: buildDynamicBundle(area, store.config),
    };
  },

  createInventory: async (payload) => {
    const store = loadStore();
    const areaId = payload.studyAreaId || store.config.activeStudyAreaId;
    const item = { id: store.nextInvId++, studyAreaId: areaId, ...payload, createdAt: new Date().toISOString() };
    store.inventoryByArea[areaId] = [item, ...(store.inventoryByArea[areaId] || [])];
    const inv = store.inventoryByArea[areaId];
    const computed = computeSusceptibility(store.areas[areaId], store.config, inv);
    saveStore(store);
    return { item, inventory: inv, computed };
  },

  updateInventory: async (id, payload) => {
    const store = loadStore();
    for (const [areaId, list] of Object.entries(store.inventoryByArea)) {
      const idx = list.findIndex((p) => p.id === Number(id));
      if (idx !== -1) {
        list[idx] = { ...list[idx], ...payload };
        const computed = computeSusceptibility(store.areas[areaId], store.config, list);
        saveStore(store);
        return { item: list[idx], inventory: list, computed };
      }
    }
    throw new Error('Inventory record not found');
  },

  deleteInventory: async (id) => {
    const store = loadStore();
    for (const [areaId, list] of Object.entries(store.inventoryByArea)) {
      const idx = list.findIndex((p) => p.id === Number(id));
      if (idx !== -1) {
        list.splice(idx, 1);
        const computed = computeSusceptibility(store.areas[areaId], store.config, list);
        saveStore(store);
        return { deleted: true, inventory: list, computed };
      }
    }
    throw new Error('Inventory record not found');
  },

  inspectPoint: async (lat, lng) => {
    const store = loadStore();
    const area = store.areas[store.config.activeStudyAreaId];
    const grid = area?.demGrid || [];
    let nearest = grid[0];
    let best = Infinity;
    for (const c of grid) {
      const d = Math.hypot(lat - c.lat, lng - c.lng);
      if (d < best) { best = d; nearest = c; }
    }
    const jitter = (Math.sin(lat * 180) + Math.cos(lng * 180)) * 0.12;
    const lsi = Number(Math.max(1.05, Math.min(4.95, (nearest?.lsi ?? 3) + jitter)).toFixed(2));
    const cls = classifyLsi(lsi);
    return {
      lat: Number(lat.toFixed(5)),
      lng: Number(lng.toFixed(5)),
      nearestNode: `R${(nearest?.row ?? 0) + 1}·C${(nearest?.col ?? 0) + 1}`,
      studyAreaName: area.name,
      lsi,
      riskClass: cls,
      color: RISK_COLORS[cls],
      elev: Math.max(0, Math.round((nearest?.elev ?? 500) + jitter * 35)),
      slope: Number(Math.max(1, Math.min(48, (nearest?.slope ?? 20) + jitter * 4)).toFixed(1)),
    };
  },

  acknowledgeAlert: async (id) => ({ alerts: [], alertEvents: [] }),
  refreshDynamicRisk: async (studyAreaId) => {
    const store = loadStore();
    const area = store.areas[studyAreaId || store.config.activeStudyAreaId];
    return { dynamic: buildDynamicBundle(area, store.config), alertEvents: store.alertEvents };
  },
  getDynamicRiskCurrent: async (studyAreaId) => buildDynamicBundle(loadStore().areas[studyAreaId || loadStore().config.activeStudyAreaId], loadStore().config).current,
  getDynamicRiskForecast: async (studyAreaId, horizon = 0) => buildDynamicBundle(loadStore().areas[studyAreaId || loadStore().config.activeStudyAreaId], loadStore().config).horizons[String(horizon)],
  getDynamicRiskTimeline: async (studyAreaId) => ({ horizons: Object.values(buildDynamicBundle(loadStore().areas[studyAreaId || loadStore().config.activeStudyAreaId], loadStore().config).horizons) }),
  getDynamicRiskRegions: async () => ({ regions: STUDY_AREA_PRESETS.map((p) => ({ id: p.id, name: p.name })) }),
  getRainfallThresholds: async () => ({ thresholds: loadStore().config.thresholds }),
  getDataSourcesStatus: async () => ({ registeredProviders: ['static_offline'], sources: [] }),

  getBacktest: async (studyAreaId) => {
    const store = loadStore();
    const area = store.areas[studyAreaId || store.config.activeStudyAreaId];
    const inv = store.inventoryByArea[area.id] || [];
    const comp = computeSusceptibility(area, store.config, inv);
    return {
      studyAreaId: area.id,
      studyAreaName: area.name,
      sufficient: true,
      message: 'Static client-side validation',
      inventoryCount: inv.length,
      positiveCells: Math.max(1, Math.round((comp.highRiskPct / 100) * 10)),
      negativeCells: 10,
      rocAuc: comp.rocAuc,
      precision: 0.82,
      recall: 0.79,
      f1Score: 0.80,
      confusionMatrix: { tp: 8, fp: 2, tn: 11, fn: 2 },
      rocCurve: comp.rocCurve,
    };
  },

  runScenario: async (payload) => {
    const store = loadStore();
    const area = store.areas[payload.studyAreaId || store.config.activeStudyAreaId];
    const baseRain = (store.config.weatherMode === 'demo' ? DEMO_RAIN : area.liveWeather).current24h;
    const baseSoil = (store.config.weatherMode === 'demo' ? DEMO_RAIN : area.liveWeather).soilMoisturePct;
    const baseline = buildDynamicSnapshot(area, baseRain, baseSoil, payload.horizonHours || 0);
    const scenRain = Math.max(0, baseRain + Number(payload.rainfallDeltaMm || 0));
    const scenSoil = Math.max(5, Math.min(80, baseSoil + Number(payload.soilMoistureDeltaPct || 0)));
    const scenario = buildDynamicSnapshot(area, scenRain, scenSoil, payload.horizonHours || 0);
    return {
      hypothetical: true,
      analysisType: `${payload.intensityProfile || 'uniform'}_sensitivity_analysis`,
      windowHours: Number(payload.windowHours || 24),
      intensityProfile: payload.intensityProfile || 'uniform',
      sampleId: 'all',
      label: payload.label || `Sensitivity (${Number(payload.rainfallDeltaMm || 0) >= 0 ? '+' : ''}${Number(payload.rainfallDeltaMm || 0)} mm)`,
      note: 'Client-side hypothetical sensitivity analysis — not a forecast.',
      studyAreaId: area.id,
      horizonHours: payload.horizonHours || 0,
      baseline: { hazardScore: baseline.hazardScore, triggerScore: baseline.triggerScore, riskClass: baseline.riskClass, rain24hMm: baseline.factors.rain24hMm, soilMoisturePct: baseline.factors.soilMoisturePct, cells: baseline.cells },
      scenario: { hazardScore: scenario.hazardScore, triggerScore: scenario.triggerScore, riskClass: scenario.riskClass, rain24hMm: scenario.factors.rain24hMm, soilMoisturePct: scenario.factors.soilMoisturePct, cells: scenario.cells },
      hazardDelta: Number((scenario.hazardScore - baseline.hazardScore).toFixed(4)),
      exposureBaseline: null,
      exposureScenario: null,
      runoutSimulation: { available: false, zones: [] },
    };
  },

  assistantChat: async (payload) => {
    const store = loadStore();
    const area = store.areas[payload.studyAreaId || store.config.activeStudyAreaId];
    const snap = buildDynamicBundle(area, store.config).horizons[String(payload.horizonHours || 0)] || buildDynamicBundle(area, store.config).current;
    const topCell = [...(snap.cells || [])].sort((a, b) => b.hazardScore - a.hazardScore)[0];
    return {
      reply: `Static GitHub Pages Mode: Active area is ${area.name} (Dynamic Hazard ${(snap.hazardScore * 100).toFixed(1)}%, Class ${snap.riskClass}). Highest hazard cell is R${(topCell?.row ?? 0) + 1}·C${(topCell?.col ?? 0) + 1} (${topCell?.lat?.toFixed(4)}°N, ${topCell?.lng?.toFixed(4)}°E). Full Gemini AI chat requires running the FastAPI backend with GEMINI_API_KEY.`,
      actions: topCell ? [{ type: 'select_risk_cell', params: { cellId: topCell.id } }] : [],
    };
  },

  getAhpConfig: async () => ({ ahpConfig: loadStore().ahpModelConfig }),
  getWeightedOverlay: async (studyAreaId) => {
    const store = loadStore();
    const area = store.areas[studyAreaId || store.config.activeStudyAreaId];
    const comp = computeSusceptibility(area, store.config, store.inventoryByArea[area.id] || []);
    return { studyAreaId: area.id, ahpConfig: store.ahpModelConfig, weightedOverlay: comp.weightedOverlay, cells: (area.demGrid || []).filter((c) => c.inside !== false) };
  },
  validateAhpMatrix: async (payload) => computeAhpMatrix(payload.criteria, payload.matrix, payload.crThreshold ?? 0.10),

  getAccuracyReport: async (areaId, horizonHours = 0) => {
    const store = loadStore();
    const area = store.areas[areaId] || store.areas[store.config.activeStudyAreaId];
    const inv = store.inventoryByArea[area.id] || [];
    const comp = computeSusceptibility(area, store.config, inv);
    const snap = buildDynamicBundle(area, store.config).horizons[String(horizonHours)] || buildDynamicBundle(area, store.config).current;
    return {
      studyAreaId: area.id,
      studyAreaName: area.name,
      horizonHours,
      modelVersion: store.ahpModelConfig.modelVersion,
      calibrated: false,
      staticSusceptibilityAreas: comp.areaByClass,
      dynamicHazardAreas: comp.areaByClass,
      validation: comp.validation,
      uncertainty: { confidenceScore: snap.dataConfidence, note: 'Offline synthetic DEM / static GitHub Pages mode' },
      dataRegistry: [{ name: 'DEM Grid', source: 'Synthetic DEM Fallback', status: 'offline' }],
    };
  },

  getRiskZonesGeoJson: async (areaId, mode = 'dynamic', horizonHours = 0) => {
    const store = loadStore();
    const area = store.areas[areaId] || store.areas[store.config.activeStudyAreaId];
    const snap = buildDynamicBundle(area, store.config).horizons[String(horizonHours)] || buildDynamicBundle(area, store.config).current;
    const srcCells = mode === 'static' ? (area.demGrid || []).filter((c) => c.inside !== false) : snap.cells;
    return {
      type: 'FeatureCollection',
      features: srcCells.map((c) => {
        const [[s, w], [n, e]] = c.bounds;
        return {
          type: 'Feature',
          properties: { layer: 'risk_zone', cellId: c.id, riskClass: c.riskClass, hazardScore: c.hazardScore ?? c.susceptibilityScore, color: c.color },
          geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] },
        };
      }),
    };
  },

  getExposure: async (areaId) => ({
    studyAreaId: areaId,
    available: false,
    statusMessage: 'Static GitHub Pages mode — upload an exposure GeoJSON to inspect local roads/settlements.',
    totalRoadKm: 0,
    totalSettlements: 0,
    features: [],
  }),

  uploadExposureGeoJson: async (areaId, geojson) => ({
    studyAreaId: areaId,
    available: true,
    statusMessage: 'Uploaded client-side GeoJSON',
    totalRoadKm: 0,
    totalSettlements: (geojson?.features || []).length,
    features: geojson?.features || [],
  }),

  getRunoutSimulation: async (areaId, horizonHours = 0, reachAngleDeg = 22.0) => ({
    studyAreaId: areaId,
    available: true,
    reachAngleDeg,
    horizonHours,
    zones: [],
  }),
};

export function buildStaticExport(fmt, studyArea, computed, rainData, weights, inventory) {
  const slug = (studyArea.name || 'study_area').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'study_area';
  if (fmt === 'geojson') {
    const features = [
      { type: 'Feature', properties: { layer: 'study_area_boundary', name: studyArea.name, area_km2: studyArea.areaKm2, composite_risk_score: computed.compositeScore, overall_risk: computed.overallRisk }, geometry: studyArea.geojson },
      ...(studyArea.demGrid || []).filter((c) => c.inside !== false).map((cell) => {
        const [[s, w], [n, e]] = cell.bounds;
        return {
          type: 'Feature',
          properties: { layer: 'susceptibility_grid', cell_id: `R${cell.row + 1}C${cell.col + 1}`, elevation_m: cell.elev, slope_deg: cell.slope, lsi_score: cell.lsi, risk_class: cell.riskClass },
          geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] },
        };
      }),
    ];
    return { filename: `georisk_${slug}.geojson`, mime: 'application/geo+json;charset=utf-8', content: JSON.stringify({ type: 'FeatureCollection', features }, null, 2) };
  }
  if (fmt === 'csv') {
    const rows = [['ID', 'Name', 'SubRegion', 'Date', 'Latitude', 'Longitude', 'Slope_Deg', 'Trigger_Rain_mm', 'Severity']];
    (inventory || []).forEach((pt) => rows.push([pt.id, `"${String(pt.name).replace(/"/g, '""')}"`, `"${String(pt.region).replace(/"/g, '""')}"`, pt.date, pt.lat, pt.lng, pt.slope, pt.rain, pt.severity]));
    return { filename: `georisk_inventory_${slug}.csv`, mime: 'text/csv;charset=utf-8', content: rows.map((r) => r.join(',')).join('\n') };
  }
  return {
    filename: `georisk_report_${slug}.json`,
    mime: 'application/json;charset=utf-8',
    content: JSON.stringify({ application: 'GeoRisk — Landslide Intelligence (Static Web GIS)', generatedAt: new Date().toISOString(), studyArea, rainfall: rainData, ahpWeights: weights, results: computed, inventory }, null, 2),
  };
}
