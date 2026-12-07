import { useEffect, useRef, useState } from 'react';
import {
  CloudRain,
  Crosshair,
  MapPin,
  Mountains,
  Stack,
  WarningCircle,
} from '@phosphor-icons/react';
import { FACTOR_META, RISK_COLORS } from '../constants';
import RiskMap from '../components/RiskMap';

export default function DashboardView({
  visible,
  studyArea,
  inventory,
  indiaBoundary,
  presets,
  dynamicData,
  computed,
  rainData,
  weatherMode,
  weights,
  thresholds,
  basemap,
  layers,
  onSetBasemap,
  onToggleOverlay,
  onSelectPreset,
  onRefreshDynamic,
  onOpenExplorer,
}) {
  const [layersOpen, setLayersOpen] = useState(false);
  const popRef = useRef(null);

  useEffect(() => {
    const close = (e) => {
      if (popRef.current && !popRef.current.contains(e.target)) {
        setLayersOpen(false);
      }
    };
    document.addEventListener('click', close);
    return () => document.removeEventListener('click', close);
  }, []);

  const score = computed?.compositeScore ?? 0.5;
  const overallRisk = computed?.overallRisk ?? 'MODERATE';
  const highRiskPct = computed?.highRiskPct ?? 0;
  const factorAvgPct = computed?.factorAvgPct ?? {};
  const dem = studyArea?.demStats ?? { minElev: 0, maxElev: 0, maxSlope: 0 };

  const offset = 301.59 * (1 - score);
  const ringColor =
    score >= 0.78 ? '#dc2626' : score >= 0.62 ? '#f97316' : score >= 0.45 ? '#eab308' : '#10b981';

  const riskTextColor =
    overallRisk === 'CRITICAL'
      ? 'text-red-700'
      : overallRisk === 'HIGH'
      ? 'text-red-600'
      : overallRisk === 'MODERATE'
      ? 'text-amber-500'
      : 'text-emerald-600';

  const gaugeInfo =
    score >= 0.78
      ? {
          cls: 'bg-red-100 text-red-700',
          label: 'Critical Susceptibility',
          desc: `Severe slope instability detected in ${studyArea?.name || 'area'} due to steep relief and elevated saturation.`,
        }
      : score >= 0.62
      ? {
          cls: 'bg-orange-50 text-orange-700',
          label: 'High Susceptibility',
          desc: `Elevated susceptibility across steeper sectors of ${studyArea?.name || 'area'} under active AHP weights.`,
        }
      : score >= 0.45
      ? {
          cls: 'bg-amber-50 text-amber-700',
          label: 'Moderate Susceptibility',
          desc: `Moderate terrain susceptibility across ${studyArea?.name || 'area'}. Watch localized steep cut-slopes during heavy rain.`,
        }
      : {
          cls: 'bg-emerald-50 text-emerald-700',
          label: 'Low Susceptibility',
          desc: 'Gentle terrain gradients and low precipitation keep landslide risk within safe baseline margins.',
        };

  const dynCurrent = dynamicData?.current;
  const dyn24 = dynamicData?.horizons?.['24'];
  const acc = dynamicData?.accumulations;
  const sources = dynamicData?.dataSources || [];

  return (
    <section className={visible ? 'space-y-6' : 'hidden'}>
      {/* Dynamic Live Monitoring Strip */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm px-5 py-3.5 flex flex-wrap items-center justify-between gap-4 text-xs">
        <div className="flex flex-wrap items-center gap-4">
          <div>
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
              Dynamic Hazard (Current)
            </span>
            <span className="font-extrabold text-slate-900">
              {dynCurrent
                ? `${dynCurrent.hazardScore.toFixed(2)} · ${dynCurrent.riskClass}`
                : 'Awaiting live refresh'}
            </span>
          </div>
          <span className="h-6 w-px bg-slate-200 hidden sm:inline-block" />
          <div>
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
              +24h Forecast Hazard
            </span>
            <span className="font-extrabold text-slate-900">
              {dyn24 ? `${dyn24.hazardScore.toFixed(2)} · ${dyn24.riskClass}` : '—'}
            </span>
          </div>
          <span className="h-6 w-px bg-slate-200 hidden sm:inline-block" />
          <div>
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
              Accumulation (24h / 72h / 7d)
            </span>
            <span className="font-mono font-bold text-teal-700">
              {acc
                ? `${acc.acc_24h_mm ?? '—'} / ${acc.acc_72h_mm ?? '—'} / ${acc.acc_7d_mm ?? '—'} mm`
                : '—'}
            </span>
          </div>
          <span className="h-6 w-px bg-slate-200 hidden sm:inline-block" />
          <div>
            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
              Data Confidence &amp; Freshness
            </span>
            <span className="font-bold text-emerald-700">
              {dynCurrent
                ? `${Math.round(dynCurrent.dataConfidence * 100)}% (${dynCurrent.confidenceCategory})${
                    dynCurrent.isStale ? ' · STALE' : ''
                  }`
                : 'No dynamic snapshot'}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {sources.map((s) => (
            <span
              key={s.providerName}
              className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                s.status === 'ok'
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'bg-slate-100 text-slate-500 border border-slate-200'
              }`}
              title={s.lastError || `Last success: ${s.lastSuccessUtc || 'never'}`}
            >
              {s.providerName}: {s.status}
            </span>
          ))}
          <button
            onClick={onRefreshDynamic}
            className="px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-800 font-bold transition cursor-pointer"
          >
            Sync Live Feeds
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
        <div className="bg-white rounded-2xl p-4 sm:p-5 border border-slate-200/80 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Overall Risk</span>
            <span className="w-8 h-8 rounded-xl bg-red-50 text-red-600 flex items-center justify-center">
              <WarningCircle size={18} weight="duotone" />
            </span>
          </div>
          <div className="mt-3">
            <div className={`text-2xl sm:text-3xl font-extrabold tracking-tight ${riskTextColor}`}>
              {overallRisk}
            </div>
            <div className="text-xs text-slate-500 mt-1">
              {weatherMode === 'demo' ? 'Monsoon Demo Active' : 'Live Open-Meteo Telemetry'}
            </div>
          </div>
        </div>

        <div className="bg-white rounded-2xl p-4 sm:p-5 border border-slate-200/80 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">High / Very High</span>
            <span className="w-8 h-8 rounded-xl bg-orange-50 text-orange-600 flex items-center justify-center">
              <Crosshair size={18} weight="duotone" />
            </span>
          </div>
          <div className="mt-3">
            <div className="text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900">
              {highRiskPct}%
            </div>
            <div className="text-xs text-slate-500 mt-1">
              Of {(studyArea?.areaKm2 ?? 0).toLocaleString()} km² study area
            </div>
          </div>
        </div>

        <div className="bg-white rounded-2xl p-4 sm:p-5 border border-slate-200/80 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Inventory Points</span>
            <span className="w-8 h-8 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
              <MapPin size={18} weight="duotone" />
            </span>
          </div>
          <div className="mt-3">
            <div className="text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900">
              {inventory.length}
            </div>
            <div className="text-xs text-slate-500 mt-1">SQLite-persisted sites</div>
          </div>
        </div>

        <div className="bg-white rounded-2xl p-4 sm:p-5 border border-slate-200/80 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">24h Rainfall</span>
            <span className="w-8 h-8 rounded-xl bg-teal-50 text-teal-600 flex items-center justify-center">
              <CloudRain size={18} weight="duotone" />
            </span>
          </div>
          <div className="mt-3">
            <div
              className={`text-2xl sm:text-3xl font-extrabold tracking-tight ${
                rainData.current24h >= thresholds.rainMm ? 'text-orange-500' : 'text-teal-600'
              }`}
            >
              {rainData.current24h} mm
            </div>
            <div className="text-xs text-slate-500 mt-1">
              {weatherMode === 'demo' ? 'Monsoon Demo' : 'Open-Meteo Live'} · Soil {rainData.soilMoisturePct}%
            </div>
          </div>
        </div>

        <div className="bg-white rounded-2xl p-4 sm:p-5 border border-slate-200/80 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Max DEM Slope</span>
            <span className="w-8 h-8 rounded-xl bg-amber-50 text-amber-600 flex items-center justify-center">
              <Mountains size={18} weight="duotone" />
            </span>
          </div>
          <div className="mt-3">
            <div className="text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900">
              {dem.maxSlope}°
            </div>
            <div className="text-xs text-slate-500 mt-1">
              DEM: {dem.minElev.toLocaleString()}m – {dem.maxElev.toLocaleString()}m
            </div>
          </div>
        </div>
      </div>

      {/* Main Split: Interactive Risk Map + Risk Index Gauge */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <div className="xl:col-span-8 bg-white rounded-3xl border border-slate-200/80 shadow-sm overflow-hidden flex flex-col">
          <div className="px-5 py-4 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900">Interactive Landslide Risk Map</h2>
              <p className="text-xs text-slate-500">
                Susceptibility grid computed in FastAPI from Copernicus 90m DEM &amp; AHP overlay
              </p>
            </div>
            <div className="flex items-center gap-2 relative" ref={popRef}>
              <button
                onClick={() => onSelectPreset('india')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-semibold transition cursor-pointer ${
                  studyArea?.id === 'india'
                    ? 'bg-emerald-600 text-white border-emerald-600'
                    : 'bg-white text-slate-700 border-slate-200 hover:bg-emerald-50 hover:border-emerald-300'
                }`}
              >
                All-India Atlas
              </button>
              <button
                onClick={() => setLayersOpen((v) => !v)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-semibold text-slate-700 transition cursor-pointer"
              >
                <Stack size={15} weight="duotone" />
                <span>Layers &amp; Basemap</span>
              </button>
              <button
                onClick={onOpenExplorer}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold transition cursor-pointer"
              >
                Full Explorer →
              </button>

              {layersOpen && (
                <div className="absolute right-0 top-10 w-64 bg-white rounded-2xl border border-slate-200 shadow-xl p-4 z-30 space-y-3">
                  <div>
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2">
                      Basemap
                    </div>
                    <div className="grid grid-cols-3 gap-1.5">
                      {['terrain', 'satellite', 'streets'].map((b) => (
                        <button
                          key={b}
                          onClick={() => onSetBasemap(b)}
                          className={`px-2 py-1.5 rounded-lg border text-[11px] font-semibold capitalize cursor-pointer ${
                            basemap === b
                              ? 'bg-emerald-600 text-white border-emerald-600'
                              : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                          }`}
                        >
                          {b}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="pt-2 border-t border-slate-100 space-y-2 text-xs">
                    {[
                      { key: 'indiaOutline', label: 'India Boundary & Hubs' },
                      { key: 'boundary', label: 'Study Area Boundary' },
                      { key: 'zones', label: 'Susceptibility Grid' },
                      { key: 'demPoints', label: 'DEM Sample Nodes' },
                      { key: 'hotspots', label: 'Inventory Hotspots' },
                    ].map((l) => (
                      <label key={l.key} className="flex items-center justify-between cursor-pointer">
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
              )}
            </div>
          </div>

          <div className="relative flex-1 min-h-[380px] sm:min-h-[430px]">
            <RiskMap
              id="dashboardMap"
              className="w-full h-full min-h-[380px] sm:min-h-[430px]"
              studyArea={studyArea}
              inventory={inventory}
              indiaBoundary={indiaBoundary}
              presets={presets}
              basemap={basemap}
              layers={layers}
              visible={visible}
              onSelectPreset={onSelectPreset}
            />

            <div className="absolute top-3 left-3 z-[400] bg-white/95 backdrop-blur-sm rounded-xl border border-slate-200/80 px-3 py-2 shadow-sm pointer-events-none">
              <div className="text-xs font-bold text-slate-900">{studyArea?.name || 'Loading...'}</div>
              <div className="text-[11px] text-slate-500">
                {studyArea?.demLive ? 'Copernicus 90m DEM' : 'Synthetic DEM Fallback'} ·{' '}
                {(studyArea?.areaKm2 ?? 0).toLocaleString()} km²
              </div>
              {studyArea?.id === 'india' && (
                <div className="text-[10px] font-semibold text-amber-700 mt-0.5">
                  Coarse 9×9 National Overview (multi-point weather IDW)
                </div>
              )}
            </div>

            <div className="absolute bottom-3 left-3 z-[400] bg-white/95 backdrop-blur-sm rounded-xl border border-slate-200/80 px-3 py-2 shadow-sm">
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">
                Susceptibility (LSI)
              </div>
              <div className="flex flex-wrap items-center gap-2.5 text-[11px] font-semibold text-slate-700">
                {Object.entries(RISK_COLORS).map(([label, color]) => (
                  <span key={label} className="flex items-center gap-1">
                    <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: color }} />
                    {label}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Right: Composite Risk Index Gauge & Factor Contributions */}
        <div className="xl:col-span-4 bg-white rounded-3xl border border-slate-200/80 shadow-sm p-5 sm:p-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-1">
              <h2 className="text-base font-bold text-slate-900">Composite Risk Index</h2>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700">
                AHP Model
              </span>
            </div>
            <p className="text-xs text-slate-500 mb-4">
              Weighted susceptibility score across active terrain cells
            </p>

            <div className="flex flex-col items-center justify-center my-2">
              <div className="relative w-44 h-28 flex items-end justify-center">
                <svg className="w-44 h-28 overflow-visible" viewBox="0 0 220 120">
                  <path
                    d="M 14 110 A 96 96 0 0 1 206 110"
                    fill="none"
                    stroke="#e2e8f0"
                    strokeWidth="16"
                    strokeLinecap="round"
                  />
                  <path
                    d="M 14 110 A 96 96 0 0 1 206 110"
                    fill="none"
                    stroke={ringColor}
                    strokeWidth="16"
                    strokeLinecap="round"
                    strokeDasharray="301.59"
                    strokeDashoffset={offset.toFixed(2)}
                    className="gauge-progress"
                  />
                </svg>
                <div className="absolute bottom-1 text-center">
                  <div className="text-3xl font-extrabold text-slate-900 leading-none">
                    {score.toFixed(2)}
                  </div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mt-1">
                    Scale 0.00 – 1.00
                  </div>
                </div>
              </div>

              <div className="mt-3 text-center">
                <span
                  className={`inline-block px-2.5 py-1 rounded-lg text-[11px] font-extrabold uppercase tracking-wide mb-2 ${gaugeInfo.cls}`}
                >
                  {gaugeInfo.label}
                </span>
                <p className="text-xs text-slate-500 max-w-xs leading-relaxed">{gaugeInfo.desc}</p>
              </div>
            </div>
          </div>

          <div className="mt-5 pt-4 border-t border-slate-100 space-y-3">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Conditioning Factor Contributions
            </div>
            <div className="space-y-2.5">
              {FACTOR_META.map((f) => {
                const pct = factorAvgPct[f.key] || 50;
                const color =
                  pct >= 76
                    ? 'bg-red-500'
                    : pct >= 62
                    ? 'bg-orange-500'
                    : pct >= 48
                    ? 'bg-amber-400'
                    : 'bg-emerald-500';
                return (
                  <div key={f.key}>
                    <div className="flex items-center justify-between text-xs mb-1">
                      <span className="font-medium text-slate-600">
                        {f.short}{' '}
                        <span className="text-[10px] text-slate-400">
                          (w={(weights[f.key] ?? 0).toFixed(2)})
                        </span>
                      </span>
                      <span className="font-bold text-slate-800">{pct}%</span>
                    </div>
                    <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
                      <div
                        className={`h-full ${color} rounded-full transition-all duration-500`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
