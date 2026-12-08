import * as Cesium from 'cesium';

/**
 * Custom Cesium TerrainProvider backed by AWS Open Data Terrarium 30m/90m elevation tiles
 * (https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png),
 * with graceful fallback to the project's Copernicus/DEM grid elevation when offline or unavailable.
 */
export class TerrariumTerrainProvider {
  constructor({ demGrid = [], onTileSuccess = null, onTileError = null } = {}) {
    this._tilingScheme = new Cesium.WebMercatorTilingScheme();
    this._demGrid = Array.isArray(demGrid) ? demGrid : [];
    this._onTileSuccess = onTileSuccess;
    this._onTileError = onTileError;
    this._tileWidth = 65;
    this._tileHeight = 65;
    this._maxLevel = 13;
    this._availability = new Cesium.TileAvailability(this._tilingScheme, this._maxLevel);
    this._availability.addAvailableTileRange(0, 0, 0, 0, 0);
    // Mark all levels up to _maxLevel as potentially available
    for (let z = 0; z <= this._maxLevel; z += 1) {
      const n = Math.pow(2, z) - 1;
      this._availability.addAvailableTileRange(z, 0, 0, n, n);
    }
    this._errorEvent = new Cesium.Event();
    this._credit = new Cesium.Credit('Mapzen / AWS Open Data Terrarium DEM');
    this._hasReportedSuccess = false;
    this._consecutiveErrors = 0;
  }

  get errorEvent() {
    return this._errorEvent;
  }

  get credit() {
    return this._credit;
  }

  get tilingScheme() {
    return this._tilingScheme;
  }

  get ready() {
    return true;
  }

  get hasWaterMask() {
    return false;
  }

  get hasVertexNormals() {
    return false;
  }

  get availability() {
    return this._availability;
  }

  setDemGrid(demGrid) {
    this._demGrid = Array.isArray(demGrid) ? demGrid : [];
  }

  getLevelMaximumGeometricError(level) {
    const earthCircumference = 2 * Math.PI * 6378137.0;
    return earthCircumference / (256 * Math.pow(2, level));
  }

  getTileDataAvailable(x, y, level) {
    return level <= this._maxLevel;
  }

  loadTileDataAvailability() {
    return undefined;
  }

  _sampleDemGrid(latDeg, lngDeg) {
    if (!this._demGrid || this._demGrid.length === 0) return 0;
    let num = 0;
    let den = 0;
    for (let i = 0; i < this._demGrid.length; i += 1) {
      const c = this._demGrid[i];
      if (!Number.isFinite(c.elevM)) continue;
      const dLat = latDeg - c.lat;
      const dLng = lngDeg - c.lng;
      const d2 = dLat * dLat + dLng * dLng;
      if (d2 < 1e-9) return c.elevM;
      const w = 1.0 / d2;
      num += w * c.elevM;
      den += w;
    }
    return den > 0 ? num / den : 0;
  }

  _buildDemFallbackTile(x, y, level) {
    const rect = this._tilingScheme.tileXYToRectangle(x, y, level);
    const w = this._tileWidth;
    const h = this._tileHeight;
    const buffer = new Float32Array(w * h);

    for (let row = 0; row < h; row += 1) {
      const v = row / (h - 1);
      const lat = Cesium.Math.toDegrees(Cesium.Math.lerp(rect.north, rect.south, v));
      for (let col = 0; col < w; col += 1) {
        const u = col / (w - 1);
        const lng = Cesium.Math.toDegrees(Cesium.Math.lerp(rect.west, rect.east, u));
        buffer[row * w + col] = this._sampleDemGrid(lat, lng);
      }
    }

    return new Cesium.HeightmapTerrainData({
      buffer,
      width: w,
      height: h,
      childTileMask: level < this._maxLevel ? 15 : 0,
    });
  }

  async requestTileGeometry(x, y, level) {
    if (level > this._maxLevel) return undefined;

    const url = `https://s3.amazonaws.com/elevation-tiles-prod/terrarium/${level}/${x}/${y}.png`;
    try {
      const img = await Cesium.Resource.fetchImage({ url });
      const canvas = document.createElement('canvas');
      canvas.width = img.width;
      canvas.height = img.height;
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(img, 0, 0);
      const pixels = ctx.getImageData(0, 0, img.width, img.height).data;

      const w = this._tileWidth;
      const h = this._tileHeight;
      const buffer = new Float32Array(w * h);
      const imgW = img.width;
      const imgH = img.height;

      for (let row = 0; row < h; row += 1) {
        const py = Math.min(imgH - 1, Math.round((row / (h - 1)) * (imgH - 1)));
        for (let col = 0; col < w; col += 1) {
          const px = Math.min(imgW - 1, Math.round((col / (w - 1)) * (imgW - 1)));
          const idx = (py * imgW + px) * 4;
          const r = pixels[idx];
          const g = pixels[idx + 1];
          const b = pixels[idx + 2];
          // Terrarium encoding: (R * 256 + G + B / 256) - 32768
          const elev = r * 256.0 + g + b / 256.0 - 32768.0;
          buffer[row * w + col] = Number.isFinite(elev) && elev > -1000 && elev < 9000 ? elev : 0;
        }
      }

      this._consecutiveErrors = 0;
      if (!this._hasReportedSuccess) {
        this._hasReportedSuccess = true;
        this._onTileSuccess?.();
      }

      return new Cesium.HeightmapTerrainData({
        buffer,
        width: w,
        height: h,
        childTileMask: level < this._maxLevel ? 15 : 0,
      });
    } catch {
      this._consecutiveErrors += 1;
      if (this._consecutiveErrors >= 6) {
        this._onTileError?.();
      }
      if (this._demGrid && this._demGrid.length > 0) {
        return this._buildDemFallbackTile(x, y, level);
      }
      return undefined;
    }
  }
}

// Continuous GIS color stops (Green -> Yellow -> Orange -> Red)
const RISK_STOPS = [
  { t: 0.0, rgb: [21, 128, 61] },   // #15803d Very Low
  { t: 0.25, rgb: [132, 204, 22] }, // #84cc16 Low
  { t: 0.48, rgb: [234, 179, 8] },  // #eab308 Moderate
  { t: 0.72, rgb: [249, 115, 22] }, // #f97316 High
  { t: 1.0, rgb: [220, 38, 38] },   // #dc2626 Very High
];

const RAIN_STOPS = [
  { t: 0.0, rgb: [20, 184, 166] },  // #14b8a6
  { t: 0.25, rgb: [14, 165, 233] }, // #0ea5e9
  { t: 0.5, rgb: [234, 179, 8] },   // #eab308
  { t: 0.75, rgb: [249, 115, 22] }, // #f97316
  { t: 1.0, rgb: [220, 38, 38] },   // #dc2626
];

const SOIL_STOPS = [
  { t: 0.0, rgb: [13, 148, 136] },  // #0d9488
  { t: 0.45, rgb: [234, 179, 8] },  // #eab308
  { t: 0.72, rgb: [249, 115, 22] }, // #f97316
  { t: 1.0, rgb: [220, 38, 38] },   // #dc2626
];

function sampleColorRamp(t, stops) {
  const clamped = Math.max(0, Math.min(1, t));
  for (let i = 0; i < stops.length - 1; i += 1) {
    const a = stops[i];
    const b = stops[i + 1];
    if (clamped >= a.t && clamped <= b.t) {
      const f = (clamped - a.t) / Math.max(1e-6, b.t - a.t);
      return [
        Math.round(a.rgb[0] + (b.rgb[0] - a.rgb[0]) * f),
        Math.round(a.rgb[1] + (b.rgb[1] - a.rgb[1]) * f),
        Math.round(a.rgb[2] + (b.rgb[2] - a.rgb[2]) * f),
      ];
    }
  }
  return stops[stops.length - 1].rgb;
}

function tracePolygonMask(ctx, geojson, minLng, maxLng, minLat, maxLat, width, height) {
  if (!geojson?.coordinates) return false;
  const polys =
    geojson.type === 'MultiPolygon'
      ? geojson.coordinates
      : geojson.type === 'Polygon'
      ? [geojson.coordinates]
      : [];
  if (polys.length === 0) return false;

  const lngSpan = Math.max(1e-6, maxLng - minLng);
  const latSpan = Math.max(1e-6, maxLat - minLat);

  ctx.beginPath();
  polys.forEach((poly) => {
    poly.forEach((ring) => {
      ring.forEach(([lng, lat], idx) => {
        const x = ((lng - minLng) / lngSpan) * width;
        const y = ((maxLat - lat) / latSpan) * height;
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.closePath();
    });
  });
  return true;
}

/**
 * Generates a georeferenced continuous PNG data URL from authoritative backend cell scores,
 * spatially interpolated (IDW) only for smooth visual draping and clipped to studyArea.geojson.
 */
export function buildRiskSurfaceDataUrl({
  studyArea,
  dynamicSnapshot,
  scenarioCells = null,
  layerMode = 'dynamic',
}) {
  if (!studyArea?.bbox || !Array.isArray(studyArea.demGrid)) return null;

  const { minLat, maxLat, minLng, maxLng } = studyArea.bbox;
  const latSpan = Math.max(1e-5, maxLat - minLat);
  const lngSpan = Math.max(1e-5, maxLng - minLng);

  const dynMap = new Map();
  const activeCellsSource = scenarioCells || dynamicSnapshot?.cells;
  if (activeCellsSource) {
    activeCellsSource.forEach((c) => dynMap.set(c.id, c));
  }
  const fallbackRain = dynamicSnapshot?.factors?.rain24hMm;
  const fallbackSoil = dynamicSnapshot?.factors?.soilMoisturePct;

  const points = [];
  const allInside = [];
  let sumDLat = 0;
  let sumDLng = 0;
  let spacingCount = 0;

  studyArea.demGrid
    .filter((c) => c.inside)
    .forEach((cell) => {
      const isExcluded = Boolean(cell.riskExcluded) || (Number.isFinite(cell.elev) && cell.elev <= 5);
      allInside.push({ lat: cell.lat, lng: cell.lng, excluded: isExcluded });

      if (isExcluded) {
        if (cell.bounds?.length === 2) {
          sumDLat += Math.abs(cell.bounds[1][0] - cell.bounds[0][0]);
          sumDLng += Math.abs(cell.bounds[1][1] - cell.bounds[0][1]);
          spacingCount += 1;
        }
        return;
      }

      const dynCell = dynMap.get(cell.id);
      let val = null;

      if (layerMode === 'dynamic') {
        if (dynCell && Number.isFinite(dynCell.hazardScore)) {
          val = dynCell.hazardScore;
        }
      } else if (layerMode === 'static') {
        if (Number.isFinite(cell.susceptibilityScore)) {
          val = cell.susceptibilityScore;
        } else if (!cell.incomplete && Number.isFinite(cell.lsi)) {
          val = Math.max(0, Math.min(1, (cell.lsi - 1.0) / 4.0));
        }
      } else if (layerMode === 'rainfall') {
        const r24 = dynCell?.rain24hMm ?? fallbackRain;
        if (Number.isFinite(r24)) val = Math.max(0, Math.min(1, r24 / 140));
      } else if (layerMode === 'soil') {
        const sm = dynCell?.soilMoisturePct ?? fallbackSoil;
        if (Number.isFinite(sm)) val = Math.max(0, Math.min(1, (sm - 10) / 45));
      }

      if (val != null) {
        points.push({ lat: cell.lat, lng: cell.lng, val });
      }
      if (cell.bounds?.length === 2) {
        sumDLat += Math.abs(cell.bounds[1][0] - cell.bounds[0][0]);
        sumDLng += Math.abs(cell.bounds[1][1] - cell.bounds[0][1]);
        spacingCount += 1;
      }
    });

  if (points.length === 0) return null;

  const aspect = lngSpan / latSpan;
  const maxDim = 320;
  const width = aspect >= 1 ? maxDim : Math.max(128, Math.round(maxDim * aspect));
  const height = aspect >= 1 ? Math.max(128, Math.round(maxDim / aspect)) : maxDim;

  const rawCanvas = document.createElement('canvas');
  rawCanvas.width = width;
  rawCanvas.height = height;
  const rawCtx = rawCanvas.getContext('2d');
  const imgData = rawCtx.createImageData(width, height);
  const data = imgData.data;

  const avgCellSpan =
    spacingCount > 0
      ? Math.max(sumDLat / spacingCount, sumDLng / spacingCount)
      : Math.max(latSpan, lngSpan) / 8;
  // Smoothing radius tied to grid spacing for smooth continuous surface without erasing local peaks
  const eps2 = Math.pow(avgCellSpan * 0.42, 2);

  const stops =
    layerMode === 'rainfall' ? RAIN_STOPS : layerMode === 'soil' ? SOIL_STOPS : RISK_STOPS;

  for (let py = 0; py < height; py += 1) {
    const lat = maxLat - ((py + 0.5) / height) * latSpan;
    for (let px = 0; px < width; px += 1) {
      const lng = minLng + ((px + 0.5) / width) * lngSpan;

      // Mask sea/ocean & <=5m areas as transparent (no risk calculated)
      let nearestDist2 = Infinity;
      let nearestExcluded = false;
      for (let i = 0; i < allInside.length; i += 1) {
        const c = allInside[i];
        const d2 = (lat - c.lat) * (lat - c.lat) + (lng - c.lng) * (lng - c.lng);
        if (d2 < nearestDist2) {
          nearestDist2 = d2;
          nearestExcluded = c.excluded;
        }
      }
      if (nearestExcluded) {
        const idx = (py * width + px) * 4;
        data[idx + 3] = 0;
        continue;
      }

      let wSum = 0;
      let vSum = 0;
      for (let i = 0; i < points.length; i += 1) {
        const pt = points[i];
        const dLat = lat - pt.lat;
        const dLng = lng - pt.lng;
        const d2 = dLat * dLat + dLng * dLng + eps2;
        const w = 1.0 / (d2 * d2); // IDW power=4 preserves cell peaks smoothly
        wSum += w;
        vSum += w * pt.val;
      }

      const normVal = wSum > 0 ? vSum / wSum : 0;
      const [r, g, b] = sampleColorRamp(normVal, stops);
      const idx = (py * width + px) * 4;
      data[idx] = r;
      data[idx + 1] = g;
      data[idx + 2] = b;
      data[idx + 3] = 255;
    }
  }
  rawCtx.putImageData(imgData, 0, 0);

  // Clip strictly to study area boundary so outside remains 100% transparent
  const outCanvas = document.createElement('canvas');
  outCanvas.width = width;
  outCanvas.height = height;
  const outCtx = outCanvas.getContext('2d');

  outCtx.save();
  const hasMask = tracePolygonMask(outCtx, studyArea.geojson, minLng, maxLng, minLat, maxLat, width, height);
  if (hasMask) {
    outCtx.clip('evenodd');
  }
  outCtx.drawImage(rawCanvas, 0, 0);
  outCtx.restore();

  return outCanvas.toDataURL('image/png');
}
