import { useEffect, useRef } from 'react';
import L from 'leaflet';
import { RISK_COLORS, escapeHtml } from '../constants';

function getBasemapConfig(type) {
  if (type === 'satellite') {
    return {
      url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      attr: 'Tiles &copy; Esri World Imagery',
    };
  }
  if (type === 'terrain') {
    return {
      url: 'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png',
      attr: '&copy; OpenStreetMap &copy; OpenTopoMap (SRTM)',
    };
  }
  return {
    url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    attr: '&copy; OpenStreetMap contributors',
  };
}

function getRainfallColor(mm) {
  if (mm == null) return '#94a3b8';
  if (mm >= 120) return '#dc2626';
  if (mm >= 65) return '#f97316';
  if (mm >= 30) return '#eab308';
  if (mm >= 10) return '#0ea5e9';
  return '#14b8a6';
}

function getSoilColor(pct) {
  if (pct == null) return '#94a3b8';
  if (pct >= 45) return '#dc2626';
  if (pct >= 35) return '#f97316';
  if (pct >= 25) return '#eab308';
  return '#0d9488';
}

export default function RiskMap({
  id,
  className = '',
  studyArea,
  inventory = [],
  indiaBoundary = null,
  presets = [],
  basemap = 'terrain',
  layers = { boundary: true, zones: true, demPoints: false, hotspots: true, indiaOutline: true, zoneOpacity: 0.55 },
  dynamicLayerMode = 'static', // 'static' | 'dynamic' | 'rainfall' | 'soil'
  dynamicSnapshot = null,
  visible = true,
  fitTrigger = 0,
  drawingActive = false,
  drawingVertices = [],
  flyToId = null,
  onMapClick = null,
  onSelectPreset = null,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const groupsRef = useRef(null);
  const basemapLayerRef = useRef(null);
  const tempDrawLayerRef = useRef(null);
  const inspectorMarkerRef = useRef(null);
  const onMapClickRef = useRef(onMapClick);
  const onSelectPresetRef = useRef(onSelectPreset);
  const drawingActiveRef = useRef(drawingActive);

  onMapClickRef.current = onMapClick;
  onSelectPresetRef.current = onSelectPreset;
  drawingActiveRef.current = drawingActive;

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      center: [12.355, 75.735],
      zoom: 9,
      zoomControl: false,
    });
    L.control.zoom({ position: 'topright' }).addTo(map);

    groupsRef.current = {
      indiaOutline: L.layerGroup().addTo(map),
      boundary: L.layerGroup().addTo(map),
      zones: L.layerGroup().addTo(map),
      demPoints: L.layerGroup(),
      hotspots: L.layerGroup().addTo(map),
    };

    map.on('click', (e) => {
      if (onMapClickRef.current) {
        if (!drawingActiveRef.current) {
          if (inspectorMarkerRef.current) map.removeLayer(inspectorMarkerRef.current);
          inspectorMarkerRef.current = L.circleMarker([e.latlng.lat, e.latlng.lng], {
            radius: 8,
            color: '#0f172a',
            weight: 2.5,
            fillColor: '#10b981',
            fillOpacity: 0.9,
          }).addTo(map);
        }
        onMapClickRef.current(e.latlng.lat, e.latlng.lng);
      }
    });

    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
      groupsRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const cfg = getBasemapConfig(basemap);
    if (basemapLayerRef.current) map.removeLayer(basemapLayerRef.current);
    basemapLayerRef.current = L.tileLayer(cfg.url, { attribution: cfg.attr, maxZoom: 17 }).addTo(map);
    basemapLayerRef.current.bringToBack();
  }, [basemap]);

  useEffect(() => {
    const map = mapRef.current;
    const groups = groupsRef.current;
    if (!map || !groups) return;
    ['indiaOutline', 'boundary', 'zones', 'demPoints', 'hotspots'].forEach((key) => {
      const grp = groups[key];
      if (!grp) return;
      const show = key === 'indiaOutline' ? layers[key] !== false : Boolean(layers[key]);
      if (show && !map.hasLayer(grp)) grp.addTo(map);
      if (!show && map.hasLayer(grp)) map.removeLayer(grp);
    });
  }, [layers.indiaOutline, layers.boundary, layers.zones, layers.demPoints, layers.hotspots]);

  useEffect(() => {
    const groups = groupsRef.current;
    if (!groups?.indiaOutline) return;
    groups.indiaOutline.clearLayers();

    if (indiaBoundary) {
      L.geoJSON(indiaBoundary, {
        interactive: false,
        style: {
          color: '#334155',
          weight: 1.5,
          opacity: 0.55,
          dashArray: '4 4',
          fillColor: '#0f766e',
          fillOpacity: 0.02,
        },
      }).addTo(groups.indiaOutline);
    }

    (presets || [])
      .filter((p) => p.id !== 'india' && Array.isArray(p.center))
      .forEach((p) => {
        const isCurrent = studyArea?.id === p.id;
        const hub = L.circleMarker(p.center, {
          radius: isCurrent ? 7 : 5,
          color: '#0f1f1c',
          weight: 1.5,
          fillColor: isCurrent ? '#10b981' : '#f59e0b',
          fillOpacity: 0.9,
        });
        hub.bindTooltip(`${p.shortLabel} (${p.region}) — Click to analyze`, { direction: 'top' });
        hub.on('click', (e) => {
          L.DomEvent.stopPropagation(e);
          if (onSelectPresetRef.current) onSelectPresetRef.current(p.id);
        });
        hub.addTo(groups.indiaOutline);
      });
  }, [indiaBoundary, presets, studyArea?.id]);

  // Render study area GeoJSON, static OR dynamic grid cells, DEM nodes, and inventory markers
  useEffect(() => {
    const groups = groupsRef.current;
    if (!groups || !studyArea?.geojson) return;
    ['boundary', 'zones', 'demPoints', 'hotspots'].forEach((k) => groups[k]?.clearLayers());

    L.geoJSON(studyArea.geojson, {
      style: {
        color: '#0f766e',
        weight: 2.8,
        dashArray: '6 4',
        fillColor: '#10b981',
        fillOpacity: 0.05,
      },
    }).addTo(groups.boundary);

    const dynById = new Map();
    if (dynamicSnapshot?.cells) {
      dynamicSnapshot.cells.forEach((dc) => dynById.set(dc.id, dc));
    }
    const fallbackRain24 = dynamicSnapshot?.factors?.rain24hMm;
    const fallbackSoilPct = dynamicSnapshot?.factors?.soilMoisturePct;

    (studyArea.demGrid || [])
      .filter((c) => c.inside)
      .forEach((cell) => {
        const isExcluded = Boolean(cell.riskExcluded) || (cell.elev != null && Number(cell.elev) <= 5);
        if (isExcluded) {
          const rect = L.rectangle(cell.bounds, {
            color: 'transparent',
            weight: 0,
            fillColor: 'transparent',
            fillOpacity: 0,
          });
          rect.bindPopup(`
            <div style="min-width:220px">
              <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;">
                <span style="font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase;">Grid Cell R${cell.row + 1}·C${cell.col + 1}</span>
                <span style="font-size:10px;font-weight:800;color:#fff;background:#475569;padding:2px 8px;border-radius:999px;">No Risk</span>
              </div>
              <div style="font-size:12px;font-weight:700;color:#0f172a;margin-bottom:6px;">${escapeHtml(cell.excludedReason || 'Sea / Ocean or Elevation <= 5m')}</div>
              <div style="font-size:11px;color:#475569;line-height:1.65;">
                <div><strong>DEM Elevation:</strong> ${cell.elev} m ASL</div>
                <div><strong>Terrain Slope:</strong> ${cell.slope}°</div>
                <div><strong>Center:</strong> ${cell.lat.toFixed(4)}°N, ${cell.lng.toFixed(4)}°E</div>
              </div>
            </div>
          `);
          rect.addTo(groups.zones);
          return;
        }
        const dynCell = dynById.get(cell.id);
        const cellRain24 = dynCell?.rain24hMm ?? fallbackRain24;
        const cellSoilPct = dynCell?.soilMoisturePct ?? fallbackSoilPct;
        let fillColor = cell.color;
        let badgeText = cell.riskClass;
        let extraPopup = '';

        if (dynamicLayerMode === 'dynamic' && dynCell) {
          fillColor = dynCell.color;
          badgeText = dynCell.riskClass;
          extraPopup = `
            <div><strong>Dynamic Hazard H(x,t):</strong> ${dynCell.hazardScore.toFixed(2)} (uncalibrated)</div>
            <div><strong>Static S(x) / Trigger T:</strong> ${dynCell.staticScore.toFixed(2)} / ${dynCell.triggerScore.toFixed(2)}</div>
          `;
        } else if (dynamicLayerMode === 'rainfall') {
          fillColor = getRainfallColor(cellRain24);
          badgeText = cellRain24 != null ? `${cellRain24} mm` : 'No Data';
          extraPopup = `<div><strong>24h Rainfall (IDW):</strong> ${cellRain24 != null ? `${cellRain24} mm` : 'Unavailable'}</div>`;
        } else if (dynamicLayerMode === 'soil') {
          fillColor = getSoilColor(cellSoilPct);
          badgeText = cellSoilPct != null ? `${cellSoilPct}%` : 'No Data';
          extraPopup = `<div><strong>Soil Moisture (0-7cm):</strong> ${cellSoilPct != null ? `${cellSoilPct}%` : 'Unavailable'}</div>`;
        }

        const rect = L.rectangle(cell.bounds, {
          color: fillColor,
          weight: 1.2,
          fillColor,
          fillOpacity: layers.zoneOpacity ?? 0.55,
        });
        rect.bindPopup(`
          <div style="min-width:220px">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;">
              <span style="font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase;">Grid Cell R${cell.row + 1}·C${cell.col + 1}</span>
              <span style="font-size:10px;font-weight:800;color:#fff;background:${fillColor};padding:2px 8px;border-radius:999px;">${escapeHtml(badgeText)}</span>
            </div>
            <div style="font-size:13px;font-weight:800;color:#0f172a;margin-bottom:6px;">Static LSI: ${cell.lsi} / 5.00</div>
            <div style="font-size:11px;color:#475569;line-height:1.65;">
              ${extraPopup}
              <div><strong>DEM Elevation:</strong> ${cell.elev} m ASL</div>
              <div><strong>Terrain Slope:</strong> ${cell.slope}°</div>
              <div><strong>Center:</strong> ${cell.lat.toFixed(4)}°N, ${cell.lng.toFixed(4)}°E</div>
            </div>
          </div>
        `);
        rect.addTo(groups.zones);
      });

    (studyArea.demGrid || []).forEach((cell) => {
      L.circleMarker([cell.lat, cell.lng], {
        radius: 3.5,
        color: '#0f172a',
        weight: 1.5,
        fillColor: '#38bdf8',
        fillOpacity: 0.9,
      })
        .bindTooltip(`DEM: ${cell.elev} m | Slope: ${cell.slope}°`)
        .addTo(groups.demPoints);
    });

    (inventory || []).forEach((pt) => {
      const fill = RISK_COLORS[pt.severity] || '#dc2626';
      const marker = L.circleMarker([pt.lat, pt.lng], {
        radius: pt.severity === 'Very High' ? 6.5 : 5.5,
        color: '#ffffff',
        weight: 2,
        fillColor: fill,
        fillOpacity: 0.95,
      });
      marker.bindPopup(`
        <div style="min-width:200px">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;">
            <span style="font-size:10px;font-weight:700;color:#64748b;text-transform:uppercase;">${escapeHtml(pt.region)}</span>
            <span style="font-size:10px;font-weight:800;color:#fff;background:${fill};padding:2px 7px;border-radius:999px;">${escapeHtml(pt.severity)}</span>
          </div>
          <div style="font-size:13px;font-weight:800;color:#0f172a;margin-bottom:6px;">${escapeHtml(pt.name)}</div>
          <div style="font-size:11px;color:#475569;line-height:1.65;">
            <div><strong>Date:</strong> ${escapeHtml(pt.date)}</div>
            <div><strong>Coords:</strong> ${Number(pt.lat).toFixed(4)}°N, ${Number(pt.lng).toFixed(4)}°E</div>
            <div><strong>Slope:</strong> ${pt.slope}° &nbsp;|&nbsp; <strong>Trigger:</strong> ${pt.rain} mm</div>
          </div>
        </div>
      `);
      marker._inventoryId = pt.id;
      marker.addTo(groups.hotspots);
    });
  }, [studyArea, inventory, layers.zoneOpacity, dynamicLayerMode, dynamicSnapshot]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !visible || !studyArea?.bbox) return;
    const t = setTimeout(() => {
      map.invalidateSize();
      const { minLat, maxLat, minLng, maxLng } = studyArea.bbox;
      map.fitBounds(
        L.latLngBounds([
          [minLat, minLng],
          [maxLat, maxLng],
        ]),
        { padding: [28, 28], maxZoom: 13 }
      );
    }, 100);
    return () => clearTimeout(t);
  }, [visible, studyArea?.id, fitTrigger]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (tempDrawLayerRef.current) {
      map.removeLayer(tempDrawLayerRef.current);
      tempDrawLayerRef.current = null;
    }
    if (!drawingActive || drawingVertices.length === 0) return;

    const grp = L.layerGroup();
    drawingVertices.forEach((p) => {
      L.circleMarker(p, {
        radius: 5,
        color: '#0f1f1c',
        fillColor: '#10b981',
        fillOpacity: 1,
        weight: 2,
      }).addTo(grp);
    });
    if (drawingVertices.length >= 3) {
      L.polygon(drawingVertices, {
        color: '#10b981',
        weight: 2.5,
        dashArray: '5 5',
        fillColor: '#10b981',
        fillOpacity: 0.18,
      }).addTo(grp);
    } else if (drawingVertices.length === 2) {
      L.polyline(drawingVertices, { color: '#10b981', weight: 2.5, dashArray: '5 5' }).addTo(grp);
    }
    tempDrawLayerRef.current = grp.addTo(map);
  }, [drawingActive, drawingVertices]);

  useEffect(() => {
    const map = mapRef.current;
    const groups = groupsRef.current;
    if (!map || !groups || !flyToId) return;
    const pt = (inventory || []).find((i) => i.id === flyToId);
    if (!pt) return;
    const t = setTimeout(() => {
      map.invalidateSize();
      map.flyTo([pt.lat, pt.lng], 12, { duration: 0.85 });
      groups.hotspots.eachLayer((layer) => {
        if (layer._inventoryId === flyToId) layer.openPopup();
      });
    }, 220);
    return () => clearTimeout(t);
  }, [flyToId, inventory]);

  return (
    <div
      id={id}
      ref={containerRef}
      className={`${className} ${drawingActive ? 'drawing-cursor' : ''}`}
    />
  );
}
