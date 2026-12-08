import { useState } from 'react';
import { ArrowsClockwise, Check, Clock, Polygon, Warning, X } from '@phosphor-icons/react';
import RiskMap from '../components/RiskMap';
import { api } from '../api';

const LAYER_MODES = [
  { id: 'static', label: 'Static Susceptibility' },
  { id: 'dynamic', label: 'Dynamic Hazard' },
  { id: 'rainfall', label: 'Rainfall Accum.' },
  { id: 'soil', label: 'Soil Moisture' },
];

const HORIZONS = [
  { h: 0, label: 'Current' },
  { h: 6, label: '+6h' },
  { h: 12, label: '+12h' },
  { h: 24, label: '+24h' },
  { h: 48, label: '+48h' },
];

export default function RiskMapView({
  visible,
  studyArea,
  inventory,
  indiaBoundary,
  presets,
  dynamicData,
  basemap,
  layers,
  drawingActive,
  drawingVertices,
  flyToId,
  onSetBasemap,
  onToggleOverlay,
  onChangeOpacity,
  onToggleDrawMode,
  onAddDrawVertex,
  onFinishDraw,
  onSelectPreset,
  onRefreshDynamic,
  onOpen3D,
  onNotify,
}) {
  const [inspected, setInspected] = useState(null);
  const [layerMode, setLayerMode] = useState('static');
  const [horizon, setHorizon] = useState(0);
  const [refreshing, setRefreshing] = useState(false);

  const activeDynSnapshot = dynamicData?.horizons?.[String(horizon)] || dynamicData?.current || null;

  const handleMapClick = async (lat, lng) => {
    if (drawingActive) {
      onAddDrawVertex([lat, lng]);
      return;
    }
    try {
      const info = await api.inspectPoint(lat, lng);
      setInspected(info);
    } catch (err) {
      onNotify(`Point inspection failed: ${err.message}`, 'info');
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshDynamic();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <section className={visible ? 'space-y-4' : 'hidden'}>
      <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm overflow-hidden">
        {/* Top Toolbar */}
        <div className="px-5 py-3.5 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-bold text-slate-700 mr-1">Basemap:</span>
            {['terrain', 'satellite', 'streets'].map((b) => (
              <button
                key={b}
                onClick={() => onSetBasemap(b)}
                className={`px-2.5 py-1.5 rounded-lg border text-[11px] font-semibold capitalize cursor-pointer ${
                  basemap === b
                    ? 'bg-emerald-600 text-white border-emerald-600'
                    : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                }`}
              >
                {b}
              </button>
            ))}

            <span className="mx-1 h-4 w-px bg-slate-200 hidden sm:inline-block" />

            <div className="flex items-center gap-2 text-xs">
              <span className="font-semibold text-slate-600">Opacity</span>
              <input
                type="range"
                min="15"
                max="90"
                value={Math.round((layers.zoneOpacity ?? 0.55) * 100)}
                onChange={(e) => onChangeOpacity(Number(e.target.value))}
                className="w-20 cursor-pointer"
              />
              <span className="font-mono text-[11px] font-bold text-slate-700">
                {Math.round((layers.zoneOpacity ?? 0.55) * 100)}%
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {onOpen3D && (
              <button
                onClick={onOpen3D}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#0f1f1c] hover:bg-emerald-900 text-emerald-300 text-xs font-bold transition cursor-pointer"
              >
                3D Terrain
              </button>
            )}
            <button
              onClick={handleRefresh}
              disabled={refreshing}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-slate-700 text-xs font-bold transition cursor-pointer disabled:opacity-60"
            >
              <ArrowsClockwise size={14} weight="bold" className={refreshing ? 'animate-spin' : ''} />
              <span>{refreshing ? 'Refreshing...' : 'Refresh Live Weather'}</span>
            </button>

            <button
              onClick={() => onSelectPreset('india')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-bold transition cursor-pointer ${
                studyArea?.id === 'india'
                  ? 'bg-emerald-600 text-white border-emerald-600'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-emerald-50'
              }`}
            >
              All-India Atlas
            </button>

            {!drawingActive ? (
              <button
                onClick={() => onToggleDrawMode(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition cursor-pointer"
              >
                <Polygon size={15} weight="bold" />
                <span>Draw Polygon</span>
              </button>
            ) : (
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-emerald-700 bg-emerald-50 px-2.5 py-1 rounded-lg">
                  Vertices: <span>{drawingVertices.length}</span>
                </span>
                <button
                  onClick={onFinishDraw}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#0f1f1c] text-white text-xs font-bold cursor-pointer"
                >
                  <Check size={14} weight="bold" />
                  <span>Finish &amp; Analyze</span>
                </button>
                <button
                  onClick={() => onToggleDrawMode(false)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-slate-200 text-slate-600 text-xs font-semibold hover:bg-slate-50 cursor-pointer"
                >
                  <X size={14} weight="bold" />
                  <span>Cancel</span>
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Dynamic Layer & Forecast Horizon Bar */}
        <div className="px-5 py-2.5 bg-slate-50/80 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-bold text-slate-500 mr-1">Layer:</span>
            {LAYER_MODES.map((m) => (
              <button
                key={m.id}
                onClick={() => setLayerMode(m.id)}
                className={`px-2.5 py-1 rounded-lg font-semibold transition cursor-pointer ${
                  layerMode === m.id
                    ? 'bg-[#0f1f1c] text-white'
                    : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-100'
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <Clock size={14} className="text-slate-500" />
            <span className="font-bold text-slate-500 mr-1">Horizon:</span>
            {HORIZONS.map((hz) => {
              const available = Boolean(dynamicData?.horizons?.[String(hz.h)]);
              return (
                <button
                  key={hz.h}
                  onClick={() => {
                    setHorizon(hz.h);
                    if (layerMode === 'static') setLayerMode('dynamic');
                  }}
                  disabled={!available && hz.h > 0}
                  title={available || hz.h === 0 ? `View ${hz.label}` : 'No forecast data yet — click Refresh Live Weather'}
                  className={`px-2.5 py-1 rounded-lg font-mono font-bold transition cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                    horizon === hz.h
                      ? 'bg-emerald-600 text-white'
                      : 'bg-white text-slate-600 border border-slate-200 hover:bg-emerald-50'
                  }`}
                >
                  {hz.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Map + Point Inspector */}
        <div className="grid grid-cols-1 lg:grid-cols-12">
          <div className="lg:col-span-9 relative min-h-[540px]">
            <RiskMap
              id="explorerMap"
              className="w-full h-full min-h-[540px]"
              studyArea={studyArea}
              inventory={inventory}
              indiaBoundary={indiaBoundary}
              presets={presets}
              basemap={basemap}
              layers={layers}
              dynamicLayerMode={layerMode}
              dynamicSnapshot={activeDynSnapshot}
              visible={visible}
              drawingActive={drawingActive}
              drawingVertices={drawingVertices}
              flyToId={flyToId}
              onMapClick={handleMapClick}
              onSelectPreset={onSelectPreset}
            />

            {/* Layer-Accurate Legend & Coarse Overview Notice */}
            <div className="absolute bottom-3 left-3 z-[400] bg-white/95 backdrop-blur-sm rounded-xl border border-slate-200/80 px-3 py-2 shadow-sm max-w-md">
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">
                {layerMode === 'static' && 'Static Susceptibility (AHP LSI)'}
                {layerMode === 'dynamic' && `Dynamic Hazard H(x,t) · ${horizon === 0 ? 'Current' : `+${horizon}h`} (Uncalibrated)`}
                {layerMode === 'rainfall' && '24h Rainfall Accumulation (mm)'}
                {layerMode === 'soil' && 'Soil Moisture 0–7cm (%)'}
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold text-slate-700">
                {(layerMode === 'static' || layerMode === 'dynamic') &&
                  [
                    ['Very Low', '#15803d'],
                    ['Low', '#84cc16'],
                    ['Moderate', '#eab308'],
                    ['High', '#f97316'],
                    ['Very High', '#dc2626'],
                  ].map(([lbl, clr]) => (
                    <span key={lbl} className="flex items-center gap-1">
                      <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: clr }} />
                      {lbl}
                    </span>
                  ))}
                {layerMode === 'rainfall' &&
                  [
                    ['<10', '#14b8a6'],
                    ['10–30', '#0ea5e9'],
                    ['30–65', '#eab308'],
                    ['65–120', '#f97316'],
                    ['≥120 mm', '#dc2626'],
                  ].map(([lbl, clr]) => (
                    <span key={lbl} className="flex items-center gap-1">
                      <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: clr }} />
                      {lbl}
                    </span>
                  ))}
                {layerMode === 'soil' &&
                  [
                    ['<25%', '#0d9488'],
                    ['25–35%', '#eab308'],
                    ['35–45%', '#f97316'],
                    ['≥45%', '#dc2626'],
                  ].map(([lbl, clr]) => (
                    <span key={lbl} className="flex items-center gap-1">
                      <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: clr }} />
                      {lbl}
                    </span>
                  ))}
              </div>
              {studyArea?.id === 'india' && (
                <div className="text-[10px] text-amber-700 font-semibold mt-1">
                  Coarse 9×9 national overview — not a high-resolution national prediction model.
                </div>
              )}
            </div>
          </div>

          <div className="lg:col-span-3 border-t lg:border-t-0 lg:border-l border-slate-100 p-5 bg-slate-50/70 space-y-5">
            {/* Dynamic Snapshot Status Card */}
            <div className="bg-white rounded-2xl border border-slate-200/80 p-4 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                  Dynamic State ({horizon === 0 ? 'Current' : `+${horizon}h`})
                </span>
                {activeDynSnapshot?.isStale && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-[10px] font-bold">
                    <Warning size={11} weight="fill" />
                    Stale
                  </span>
                )}
              </div>
              {activeDynSnapshot ? (
                <>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Hazard Score H(x,t)</span>
                    <span className="font-extrabold text-slate-900">
                      {activeDynSnapshot.hazardScore.toFixed(2)} ({activeDynSnapshot.riskClass})
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Data Confidence</span>
                    <span className="font-bold text-emerald-700">
                      {Math.round(activeDynSnapshot.dataConfidence * 100)}% ({activeDynSnapshot.confidenceCategory})
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Source</span>
                    <span className="font-mono text-[11px] text-slate-700">{activeDynSnapshot.sourceName}</span>
                  </div>
                  <div className="text-[10px] text-slate-400 pt-1 border-t border-slate-100">
                    Valid: {activeDynSnapshot.validTimeUtc} · Model v{activeDynSnapshot.modelVersion} (uncalibrated)
                  </div>
                </>
              ) : (
                <div className="text-slate-500 text-[11px]">
                  No dynamic snapshot yet. Click <strong>Refresh Live Weather</strong> above to ingest Open-Meteo data.
                </div>
              )}
            </div>

            <div>
              <h3 className="text-sm font-bold text-slate-900">Point-Click Inspector</h3>
              <p className="text-xs text-slate-500 mt-0.5">
                {inspected
                  ? `Nearest DEM node: ${inspected.nearestNode} (${inspected.studyAreaName})`
                  : 'Click anywhere on the map to run IDW interpolation on the DEM grid.'}
              </p>
            </div>

            <div className="bg-white rounded-2xl border border-slate-200/80 p-4 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-slate-400 font-semibold">Risk Zone</span>
                <span
                  className="px-2.5 py-0.5 rounded-full font-bold"
                  style={{
                    backgroundColor: inspected ? inspected.color : '#f1f5f9',
                    color: inspected ? '#ffffff' : '#475569',
                  }}
                >
                  {inspected ? inspected.riskClass : '—'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Coordinates</span>
                <span className="font-mono font-semibold text-slate-800">
                  {inspected ? `${inspected.lat.toFixed(4)}°N, ${inspected.lng.toFixed(4)}°E` : '—'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Local LSI (IDW)</span>
                <span
                  className="font-bold"
                  style={{ color: inspected ? inspected.color : '#0f172a' }}
                >
                  {inspected ? `${inspected.lsi} / 5.00` : '—'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Elevation (DEM)</span>
                <span className="font-semibold text-slate-800">
                  {inspected ? `${inspected.elev.toLocaleString()} m ASL` : '—'}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Slope Gradient</span>
                <span className="font-semibold text-slate-800">
                  {inspected ? `${inspected.slope}°` : '—'}
                </span>
              </div>
            </div>

            <div className="space-y-2.5">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                Overlay Visibility
              </div>
              {[
                { key: 'indiaOutline', label: 'India Boundary & Hubs' },
                { key: 'boundary', label: 'Study Boundary' },
                { key: 'zones', label: 'Susceptibility Grid' },
                { key: 'demPoints', label: 'DEM Nodes' },
                { key: 'hotspots', label: 'Inventory Points' },
              ].map((l) => (
                <label key={l.key} className="flex items-center justify-between text-xs cursor-pointer">
                  <span className="font-medium text-slate-700">{l.label}</span>
                  <input
                    type="checkbox"
                    checked={Boolean(layers[l.key])}
                    onChange={(e) => onToggleOverlay(l.key, e.target.checked)}
                    className="rounded text-emerald-600"
                  />
                </label>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
