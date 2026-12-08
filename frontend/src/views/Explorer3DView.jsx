import { useEffect, useRef, useState } from 'react';
import {
  ArrowsClockwise,
  ArrowsOut,
  CaretLeft,
  CaretRight,
  Columns,
  Crosshair,
  Cube,
  GlobeHemisphereEast,
  Pause,
  Play,
  Robot,
  Sliders,
  Stack,
  Warning,
} from '@phosphor-icons/react';
import { api } from '../api';
import CesiumGlobe from '../components/CesiumGlobe';
import AssistantPanel from '../components/AssistantPanel';

const HORIZONS = [
  { h: 0, label: 'Current' },
  { h: 6, label: '+6h' },
  { h: 12, label: '+12h' },
  { h: 24, label: '+24h' },
  { h: 48, label: '+48h' },
];

const LAYER_MODES = [
  { id: 'dynamic', label: 'Dynamic Hazard' },
  { id: 'static', label: 'Static Susceptibility' },
  { id: 'rainfall', label: 'Rainfall Accum.' },
  { id: 'soil', label: 'Soil Moisture' },
];

// Documented hypothetical sensitivity presets (not meteorological forecasts)
const SCENARIO_PRESETS = [
  { id: 'drier', label: 'Drier (-25mm)', rainDelta: -25, soilDelta: -5, windowH: 24, profile: 'uniform', desc: '-25 mm/24h, -5% soil (hypothetical)' },
  { id: 'baseline', label: 'Live Baseline', rainDelta: 0, soilDelta: 0, windowH: 24, profile: 'uniform', desc: 'Live baseline (0 delta)' },
  { id: 'increased', label: 'Increased (+25mm)', rainDelta: 25, soilDelta: 4, windowH: 24, profile: 'uniform', desc: '+25 mm/24h, +4% soil (hypothetical)' },
  { id: 'heavy', label: 'Heavy (+60mm)', rainDelta: 60, soilDelta: 8, windowH: 24, profile: 'peak_burst', desc: '+60 mm/24h peak burst, +8% soil (hypothetical)' },
  { id: 'extreme', label: 'Extreme (+120mm)', rainDelta: 120, soilDelta: 15, windowH: 24, profile: 'peak_burst', desc: '+120 mm/24h peak burst, +15% soil (hypothetical)' },
];

export default function Explorer3DView({
  visible,
  studyArea,
  presets = [],
  savedStudyAreas = [],
  indiaBoundary,
  dynamicData,
  ahpModelConfig,
  onSelectStudyArea,
  onSwitchTo2D,
  onRefreshDynamic,
  onNotify,
}) {
  const wrapRef = useRef(null);

  // Map & Layer State
  const [layerMode, setLayerMode] = useState('dynamic');
  const [showRiskLayer, setShowRiskLayer] = useState(true);
  const [layerOpacity, setLayerOpacity] = useState(0.62);
  const [terrainEnabled, setTerrainEnabled] = useState(true);
  const [terrainExaggeration, setTerrainExaggeration] = useState(2.0);
  const [showGridLines, setShowGridLines] = useState(false);
  const [showReferenceLayer, setShowReferenceLayer] = useState(true);
  const [showIndiaOutline, setShowIndiaOutline] = useState(true);
  const [showBoundary, setShowBoundary] = useState(true);
  const [showWeatherSamples, setShowWeatherSamples] = useState(true);
  const [layerMenuOpen, setLayerMenuOpen] = useState(false);

  // Timeline & Comparison State
  const [horizon, setHorizon] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [compareHorizon, setCompareHorizon] = useState(24);
  const [compareMode, setCompareMode] = useState(false);
  const [syncedCamA, setSyncedCamA] = useState(null);
  const [syncedCamB, setSyncedCamB] = useState(null);

  // Selection & Camera
  const [selectedCell, setSelectedCell] = useState(null);
  const [highlightedCellIds, setHighlightedCellIds] = useState([]);
  const [flyToTarget, setFlyToTarget] = useState(null);
  const [autoOrbit, setAutoOrbit] = useState(false);
  const [cameraCommand, setCameraCommand] = useState(null);
  const [terrainStatus, setTerrainStatus] = useState({ mode: 'ellipsoid', label: 'Ellipsoid' });

  const sendCameraCommand = (action) => {
    if (action !== 'zoomIn' && action !== 'zoomOut') {
      setAutoOrbit(false);
    }
    setCameraCommand({ action, seq: Date.now() });
  };

  // Assistant Drawer & Panel Tabs
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [scenarioOpen, setScenarioOpen] = useState(true);
  const [panelTab, setPanelTab] = useState('inspector'); // 'inspector' | 'areas' | 'quality'
  const [accuracyReport, setAccuracyReport] = useState(null);
  const [riskZonePolygons, setRiskZonePolygons] = useState(null);
  const [exposureSummary, setExposureSummary] = useState(null);
  const [loadingExposure, setLoadingExposure] = useState(false);
  const [showRunoutSim, setShowRunoutSim] = useState(false);
  const [runoutSimulation, setRunoutSimulation] = useState(null);

  // Environmental Scenario Controls (above the map)
  const [windowHours, setWindowHours] = useState(24);
  const [rainDelta, setRainDelta] = useState(0);
  const [soilDelta, setSoilDelta] = useState(0);
  const [intensityProfile, setIntensityProfile] = useState('uniform');
  const [scenarioDirty, setScenarioDirty] = useState(false);
  const [scenarioResult, setScenarioResult] = useState(null);
  const [runningScenario, setRunningScenario] = useState(false);
  const scenarioSeqRef = useRef(0);

  const activeSnapshot = dynamicData?.horizons?.[String(horizon)] || null;
  const currentSnapshot = dynamicData?.horizons?.['0'] || null;
  const compareSnapshot = dynamicData?.horizons?.[String(compareHorizon)] || null;

  const availableHorizons = HORIZONS.map((x) => x.h).filter(
    (h) => h === 0 || Boolean(dynamicData?.horizons?.[String(h)])
  );

  // Timeline Playback
  useEffect(() => {
    if (!playing || !visible) return;
    if (availableHorizons.length <= 1) {
      setPlaying(false);
      return;
    }
    const timer = setInterval(() => {
      setHorizon((prev) => {
        const idx = availableHorizons.indexOf(prev);
        return availableHorizons[(idx + 1) % availableHorizons.length];
      });
    }, 1800);
    return () => clearInterval(timer);
  }, [playing, visible, availableHorizons]);

  // Reset transient selection/scenario on study area change
  useEffect(() => {
    setScenarioResult(null);
    setScenarioDirty(false);
    setRainDelta(0);
    setSoilDelta(0);
    setSelectedCell(null);
    setHighlightedCellIds([]);
  }, [studyArea?.id]);

  // Load authoritative backend accuracy, geodesic zone areas, validation & data-source registry
  useEffect(() => {
    if (!visible || !studyArea?.id) return;
    let cancelled = false;
    api
      .getAccuracyReport(studyArea.id, horizon)
      .then((res) => {
        if (!cancelled) setAccuracyReport(res);
      })
      .catch(() => {
        if (!cancelled) setAccuracyReport(null);
      });
    const zoneMode = layerMode === 'static' ? 'static' : activeSnapshot ? 'dynamic' : 'static';
    api
      .getRiskZonesGeoJson(studyArea.id, zoneMode, horizon)
      .then((res) => {
        if (!cancelled) setRiskZonePolygons(res);
      })
      .catch(() => {
        if (!cancelled) setRiskZonePolygons(null);
      });
    api
      .getExposure(studyArea.id, zoneMode, horizon, false)
      .then((res) => {
        if (!cancelled) setExposureSummary(res);
      })
      .catch(() => {
        if (!cancelled) setExposureSummary(null);
      });
    if (showRunoutSim) {
      api
        .getRunoutSimulation(studyArea.id, horizon, 22.0)
        .then((res) => {
          if (!cancelled) setRunoutSimulation(res);
        })
        .catch(() => {
          if (!cancelled) setRunoutSimulation(null);
        });
    }
    return () => {
      cancelled = true;
    };
  }, [visible, studyArea?.id, horizon, layerMode, activeSnapshot?.validTimeUtc, showRunoutSim]);

  const handleRefreshExposure = async () => {
    if (!studyArea?.id) return;
    setLoadingExposure(true);
    try {
      const zoneMode = layerMode === 'static' ? 'static' : activeSnapshot ? 'dynamic' : 'static';
      const res = await api.getExposure(studyArea.id, zoneMode, horizon, true);
      setExposureSummary(res);
      onNotify(res.available ? `Loaded ${res.totalRoadKm} km roads & ${res.totalSettlements} settlements` : res.statusMessage, 'info');
    } catch (err) {
      onNotify(`Exposure refresh failed: ${err.message}`, 'info');
    } finally {
      setLoadingExposure(false);
    }
  };

  const handleUploadExposureFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !studyArea?.id) return;
    setLoadingExposure(true);
    try {
      const parsed = JSON.parse(await file.text());
      const res = await api.uploadExposureGeoJson(studyArea.id, parsed);
      setExposureSummary(res);
      onNotify(`Uploaded exposure GeoJSON (${res.totalRoadKm} km roads, ${res.totalSettlements} settlements)`, 'info');
    } catch (err) {
      onNotify(`Exposure upload failed: ${err.message}`, 'info');
    } finally {
      setLoadingExposure(false);
    }
  };

  const handleStepHorizon = (dir) => {
    if (availableHorizons.length <= 1) return;
    const idx = availableHorizons.indexOf(horizon);
    const nextIdx = (idx + dir + availableHorizons.length) % availableHorizons.length;
    setHorizon(availableHorizons[nextIdx]);
  };

  const handleToggleFullscreen = () => {
    if (!wrapRef.current) return;
    if (!document.fullscreenElement) {
      wrapRef.current.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  };

  const handleFlyToStudyArea = () => {
    if (!studyArea?.centroid) return;
    setFlyToTarget({
      lat: studyArea.centroid[0],
      lng: studyArea.centroid[1],
      heightMeters: studyArea.id === 'india' ? 3500000 : 85000,
      seq: Date.now(),
    });
  };

  const handleFlyToIndia = () => {
    setFlyToTarget({ lat: 21.5, lng: 78.9, heightMeters: 3600000, seq: Date.now() });
  };

  const handleFlyToHighestCell = () => {
    const cells = scenarioResult?.scenario?.cells || activeSnapshot?.cells || [];
    if (!cells.length) {
      onNotify('No dynamic risk cells available — sync live weather first.', 'info');
      return;
    }
    const top = [...cells].sort((a, b) => b.hazardScore - a.hazardScore)[0];
    setSelectedCell({ cellId: top.id, terrainElev: null });
    setHighlightedCellIds([top.id]);
    setFlyToTarget({ lat: top.lat, lng: top.lng, heightMeters: 35000, seq: Date.now() });
  };

  const handleFlyToSelectedCell = () => {
    if (!selectedStaticCell) return;
    setFlyToTarget({
      lat: selectedStaticCell.lat,
      lng: selectedStaticCell.lng,
      heightMeters: 30000,
      seq: Date.now(),
    });
  };

  const applyPresetSelection = (preset) => {
    setWindowHours(preset.windowH);
    setRainDelta(preset.rainDelta);
    setSoilDelta(preset.soilDelta);
    setIntensityProfile(preset.profile);
    if (preset.id === 'baseline') {
      setScenarioResult(null);
      setScenarioDirty(false);
    } else {
      setScenarioDirty(true);
    }
  };

  // Live auto-apply scenario whenever Rain Δ, Soil Δ, Window, Profile, or Horizon changes
  useEffect(() => {
    if (!visible || !studyArea?.id) return;
    if (Number(rainDelta) === 0 && Number(soilDelta) === 0) {
      scenarioSeqRef.current += 1;
      setScenarioResult(null);
      setScenarioDirty(false);
      setCompareMode(false);
      return;
    }

    setLayerMode((prev) => (prev === 'static' ? 'dynamic' : prev));
    const seq = ++scenarioSeqRef.current;
    const timer = setTimeout(async () => {
      setRunningScenario(true);
      try {
        const res = await api.runScenario({
          studyAreaId: studyArea.id,
          horizonHours: horizon,
          windowHours: Number(windowHours),
          rainfallDeltaMm: Number(rainDelta),
          soilMoistureDeltaPct: Number(soilDelta),
          intensityProfile,
        });
        if (scenarioSeqRef.current === seq) {
          setScenarioResult(res);
          setScenarioDirty(false);
        }
      } catch (err) {
        if (scenarioSeqRef.current === seq) {
          onNotify(`Scenario failed: ${err.message}`, 'info');
        }
      } finally {
        if (scenarioSeqRef.current === seq) {
          setRunningScenario(false);
        }
      }
    }, 220);

    return () => clearTimeout(timer);
  }, [visible, studyArea?.id, horizon, windowHours, rainDelta, soilDelta, intensityProfile]);

  const handleApplyScenario = async () => {
    if (!studyArea) return;
    if (Number(rainDelta) === 0 && Number(soilDelta) === 0) {
      setScenarioResult(null);
      setScenarioDirty(false);
      setCompareMode(false);
      return;
    }
    setRunningScenario(true);
    try {
      const res = await api.runScenario({
        studyAreaId: studyArea.id,
        horizonHours: horizon,
        windowHours: Number(windowHours),
        rainfallDeltaMm: Number(rainDelta),
        soilMoistureDeltaPct: Number(soilDelta),
        intensityProfile,
      });
      setScenarioResult(res);
      setScenarioDirty(false);
      setLayerMode('dynamic');
      onNotify(`Applied hypothetical scenario (${res.label})`, 'info');
    } catch (err) {
      onNotify(`Scenario failed: ${err.message}`, 'info');
    } finally {
      setRunningScenario(false);
    }
  };

  const handleResetScenario = () => {
    setRainDelta(0);
    setSoilDelta(0);
    setWindowHours(24);
    setIntensityProfile('uniform');
    setScenarioResult(null);
    setScenarioDirty(false);
    setCompareMode(false);
    onNotify('Reset to live baseline conditions', 'info');
  };

  const executeMapActions = (actions) => {
    actions.forEach((act) => {
      const p = act.params || {};
      if (act.type === 'fly_to_location' && Number.isFinite(p.lat) && Number.isFinite(p.lng)) {
        setFlyToTarget({ lat: p.lat, lng: p.lng, heightMeters: p.heightMeters || 45000, seq: Date.now() });
      } else if (act.type === 'select_study_area' && p.studyAreaId) {
        onSelectStudyArea(p.studyAreaId);
      } else if (act.type === 'select_risk_cell' && Number.isInteger(p.cellId)) {
        setSelectedCell({ cellId: p.cellId, terrainElev: null });
        const c = (studyArea?.demGrid || []).find((x) => x.id === p.cellId);
        if (c) setFlyToTarget({ lat: c.lat, lng: c.lng, heightMeters: 35000, seq: Date.now() });
      } else if (act.type === 'set_forecast_horizon' && [0, 6, 12, 24, 48].includes(p.horizonHours)) {
        setHorizon(p.horizonHours);
      } else if (act.type === 'set_map_layer' && ['static', 'dynamic', 'rainfall', 'soil'].includes(p.layer)) {
        setLayerMode(p.layer);
      } else if (act.type === 'highlight_returned_cells' && Array.isArray(p.cellIds)) {
        setHighlightedCellIds(p.cellIds);
      } else if (act.type === 'compare_snapshots' && Number.isInteger(p.compareHorizon)) {
        setCompareHorizon(p.compareHorizon);
      }
    });
  };

  const selectedStaticCell = selectedCell
    ? (studyArea?.demGrid || []).find((c) => c.id === selectedCell.cellId)
    : null;
  const selectedBaselineCell = selectedCell
    ? (activeSnapshot?.cells || []).find((c) => c.id === selectedCell.cellId)
    : null;
  const selectedScenarioCell = selectedCell && scenarioResult?.scenario?.cells
    ? scenarioResult.scenario.cells.find((c) => c.id === selectedCell.cellId)
    : null;
  const activeSelectedCell = selectedScenarioCell || selectedBaselineCell;

  // Build combined study-area selector options
  const areaOptions = [
    ...presets.map((p) => ({ id: p.id, label: p.name })),
    ...savedStudyAreas
      .filter((s) => !presets.some((p) => p.id === s.id))
      .map((s) => ({ id: s.id, label: `${s.name} (Saved)` })),
  ];

  const scenarioStatusLabel = runningScenario
    ? 'Calculating...'
    : scenarioDirty
    ? 'Modified (Apply)'
    : scenarioResult
    ? 'Hypothetical Active'
    : 'Baseline';

  return (
    <section
      ref={wrapRef}
      className={
        visible
          ? 'flex flex-col bg-[#0b1117] text-slate-100 rounded-xl border border-slate-800 overflow-hidden shadow-2xl'
          : 'hidden'
      }
    >
      {/* 1. COMPACT WORKSTATION TOP HEADER */}
      <div className="px-4 py-2.5 bg-[#0f1722] border-b border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <GlobeHemisphereEast size={18} weight="duotone" className="text-cyan-400" />
            <span className="font-bold tracking-tight text-white">GeoRisk 3D Workstation</span>
          </div>

          <select
            value={studyArea?.id || ''}
            onChange={(e) => onSelectStudyArea(e.target.value)}
            aria-label="Select study area"
            className="bg-slate-900 border border-slate-700 text-slate-100 rounded px-2.5 py-1 text-xs font-semibold focus:outline-none focus:border-cyan-500 cursor-pointer"
          >
            {areaOptions.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>

          <div className="hidden md:flex items-center gap-2 text-[11px] font-mono text-slate-400">
            <span
              className={`px-1.5 py-0.5 rounded font-semibold ${
                activeSnapshot?.isStale
                  ? 'bg-amber-950/70 text-amber-300 border border-amber-700/50'
                  : activeSnapshot
                  ? 'bg-emerald-950/70 text-emerald-300 border border-emerald-700/50'
                  : 'bg-slate-800 text-slate-400'
              }`}
            >
              {activeSnapshot ? (activeSnapshot.isStale ? 'STALE' : 'LIVE') : 'NO SNAPSHOT'}
            </span>
            <span>{activeSnapshot?.validTimeUtc || 'Awaiting refresh'}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            onClick={onRefreshDynamic}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 font-semibold cursor-pointer"
            title="Fetch live Open-Meteo data"
          >
            <ArrowsClockwise size={13} weight="bold" className="text-cyan-400" />
            <span>Sync</span>
          </button>

          <button
            onClick={onSwitchTo2D}
            className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 font-semibold cursor-pointer"
          >
            2D Leaflet
          </button>

          <button
            onClick={() => setCompareMode((v) => !v)}
            disabled={!scenarioResult}
            title={scenarioResult ? 'Side-by-side Baseline vs Scenario comparison' : 'Apply a scenario first to enable side-by-side comparison'}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded border font-semibold transition cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
              compareMode
                ? 'bg-cyan-600 border-cyan-500 text-white'
                : 'bg-slate-800 border-slate-700 text-slate-200 hover:bg-slate-700'
            }`}
          >
            <Columns size={13} weight="bold" />
            <span>Compare</span>
          </button>

          <button
            onClick={() => setAssistantOpen((v) => !v)}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded border font-semibold transition cursor-pointer ${
              assistantOpen
                ? 'bg-cyan-600 border-cyan-500 text-white'
                : 'bg-slate-800 border-slate-700 text-slate-200 hover:bg-slate-700'
            }`}
          >
            <Robot size={13} weight="duotone" />
            <span>AI Assistant</span>
          </button>

          <button
            onClick={handleToggleFullscreen}
            className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 cursor-pointer"
            title="Fullscreen Workstation"
          >
            <ArrowsOut size={13} weight="bold" />
          </button>
        </div>
      </div>

      {/* 2. ENVIRONMENTAL CONTROL PANEL DIRECTLY ABOVE THE MAP */}
      <div
        id="environmentalControlPanel"
        className="px-4 py-2.5 bg-[#131c28] border-b border-slate-800 space-y-2 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* Horizon + Accumulation Window + Intensity Profile */}
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-1">
              <Sliders size={14} className="text-cyan-400 mr-0.5" />
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Horizon:</span>
              {HORIZONS.map((hz) => {
                const avail = hz.h === 0 || Boolean(dynamicData?.horizons?.[String(hz.h)]);
                return (
                  <button
                    key={hz.h}
                    onClick={() => setHorizon(hz.h)}
                    disabled={!avail}
                    className={`px-2 py-0.5 rounded font-mono text-[11px] font-bold transition cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed ${
                      horizon === hz.h
                        ? 'bg-cyan-600 text-white'
                        : 'bg-slate-800 text-slate-300 border border-slate-700 hover:border-cyan-500/60'
                    }`}
                  >
                    {hz.label}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-1.5">
              <span className="text-[11px] font-semibold text-slate-400">Window:</span>
              <select
                value={windowHours}
                onChange={(e) => {
                  setWindowHours(Number(e.target.value));
                  setScenarioDirty(true);
                }}
                aria-label="Rainfall accumulation window"
                className="bg-slate-900 border border-slate-700 rounded px-2 py-0.5 text-[11px] font-mono text-slate-100"
              >
                <option value={24}>24h</option>
                <option value={72}>72h</option>
                <option value={168}>7d (168h)</option>
              </select>
            </div>

            <div className="flex items-center gap-1.5">
              <span className="text-[11px] font-semibold text-slate-400">Profile:</span>
              <select
                value={intensityProfile}
                onChange={(e) => {
                  setIntensityProfile(e.target.value);
                  setScenarioDirty(true);
                }}
                aria-label="Scenario intensity profile"
                className="bg-slate-900 border border-slate-700 rounded px-2 py-0.5 text-[11px] text-slate-100"
              >
                <option value="uniform">Uniform</option>
                <option value="peak_burst">Peak Burst</option>
                <option value="front_loaded">Front-Loaded</option>
              </select>
            </div>
          </div>

          {/* Scenario Status + What-If Toggle */}
          <div className="flex flex-wrap items-center gap-2">
            {(scenarioResult?.scenario || activeSnapshot) && (
              <span className="hidden lg:inline-flex items-center gap-1.5 px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-[11px] font-mono text-slate-200">
                <span className="text-slate-400">H:</span>
                <strong>
                  {(scenarioResult?.scenario?.hazardScore ?? activeSnapshot.hazardScore).toFixed(2)}
                </strong>
                <span className={scenarioResult ? 'text-amber-300' : 'text-cyan-300'}>
                  ({scenarioResult?.scenario?.riskClass ?? activeSnapshot.riskClass})
                </span>
                {scenarioResult && (
                  <span className="text-amber-300">
                    Δ {(scenarioResult.hazardDelta >= 0 ? '+' : '') + scenarioResult.hazardDelta.toFixed(2)}
                  </span>
                )}
              </span>
            )}
            <button
              onClick={() => setScenarioOpen((v) => !v)}
              className={`px-2.5 py-1 rounded text-[11px] font-bold border transition cursor-pointer ${
                scenarioOpen || scenarioResult || scenarioDirty
                  ? 'bg-amber-950/60 text-amber-200 border-amber-700/70'
                  : 'bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700'
              }`}
            >
              {scenarioOpen ? 'Hide Scenario' : 'What-If Scenario'}
            </button>
            <span
              className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider border ${
                scenarioDirty
                  ? 'bg-amber-950/80 text-amber-300 border-amber-600/60'
                  : scenarioResult
                  ? 'bg-cyan-950/80 text-cyan-300 border-cyan-600/60'
                  : 'bg-slate-800 text-slate-300 border-slate-700'
              }`}
            >
              {scenarioStatusLabel}
            </span>
            <button
              onClick={handleApplyScenario}
              disabled={runningScenario}
              className="px-3 py-1 rounded bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-bold text-[11px] transition cursor-pointer"
            >
              {runningScenario ? 'Applying...' : 'Apply Scenario'}
            </button>
            <button
              onClick={handleResetScenario}
              className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 font-semibold text-[11px] transition cursor-pointer"
            >
              Reset
            </button>
          </div>
        </div>

        {/* Second row: Rainfall & Soil Sliders + Hypothetical Presets (Collapsible) */}
        {(scenarioOpen || scenarioDirty || scenarioResult) && (
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1.5 border-t border-slate-800/80">
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2">
              <span className="text-[11px] text-slate-300 font-semibold">Rain Δ (mm):</span>
              <input
                type="range"
                min="-50"
                max="250"
                step="5"
                value={rainDelta}
                onChange={(e) => {
                  setRainDelta(Number(e.target.value));
                  setScenarioDirty(true);
                }}
                className="w-24 cursor-pointer accent-cyan-500"
              />
              <input
                type="number"
                min="-200"
                max="500"
                value={rainDelta}
                onChange={(e) => {
                  setRainDelta(Number(e.target.value));
                  setScenarioDirty(true);
                }}
                className="w-16 bg-slate-900 border border-slate-700 rounded px-1.5 py-0.5 text-[11px] font-mono text-cyan-300"
              />
              {activeSnapshot?.factors?.rain24hMm != null && (
                <span className="hidden sm:inline font-mono text-[10px] text-slate-400">
                  (Live {activeSnapshot.factors.rain24hMm}mm → Sim{' '}
                  <strong className="text-cyan-300">
                    {Math.max(0, +(activeSnapshot.factors.rain24hMm + Number(rainDelta)).toFixed(1))}mm
                  </strong>
                  )
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <span className="text-[11px] text-slate-300 font-semibold">Soil Δ (%):</span>
              <input
                type="range"
                min="-20"
                max="30"
                step="1"
                value={soilDelta}
                onChange={(e) => {
                  setSoilDelta(Number(e.target.value));
                  setScenarioDirty(true);
                }}
                className="w-20 cursor-pointer accent-cyan-500"
              />
              <span className="font-mono text-[11px] text-cyan-300 w-10">
                {soilDelta >= 0 ? `+${soilDelta}` : soilDelta}%
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[10px] font-bold uppercase tracking-wider text-amber-400/90 mr-1">
              Hypothetical Presets:
            </span>
            {SCENARIO_PRESETS.map((pr) => (
              <button
                key={pr.id}
                onClick={() => applyPresetSelection(pr)}
                title={pr.desc}
                className="px-2 py-0.5 rounded bg-slate-800/90 hover:bg-slate-700 border border-slate-700 text-[11px] text-slate-200 font-medium cursor-pointer"
              >
                {pr.label}
              </button>
            ))}
          </div>
        </div>
        )}

        {scenarioResult && (
          <div className="px-2.5 py-1.5 rounded bg-amber-950/40 border border-amber-700/50 text-[11px] text-amber-200 flex flex-wrap items-center justify-between gap-2">
            <span>
              <strong>{scenarioResult.note}</strong> Baseline H={scenarioResult.baseline.hazardScore.toFixed(2)} (
              {scenarioResult.baseline.riskClass}) → Scenario H={scenarioResult.scenario.hazardScore.toFixed(2)} (
              {scenarioResult.scenario.riskClass}) · Δ{' '}
              {(scenarioResult.hazardDelta >= 0 ? '+' : '') + scenarioResult.hazardDelta.toFixed(2)}
            </span>
            <span className="font-mono text-[10px] text-amber-300">Live SQLite records untouched</span>
          </div>
        )}
      </div>

      {/* 3. MAIN WORKSPACE: 3D MAP + CONTEXTUAL INSPECTOR + COLLAPSIBLE AI ASSISTANT */}
      <div className="grid grid-cols-1 xl:grid-cols-12 flex-1 min-h-[580px]">
        {/* Map Canvas Area */}
        <div
          className={`${
            assistantOpen ? 'xl:col-span-6' : 'xl:col-span-9'
          } relative bg-[#0b1117] border-b xl:border-b-0 xl:border-r border-slate-800 min-h-[580px] lg:h-[68vh] flex`}
        >
          {compareMode && scenarioResult ? (
            <div className="grid grid-cols-1 md:grid-cols-2 w-full h-full">
              <div className="relative border-b md:border-b-0 md:border-r border-slate-800">
                <div className="absolute top-2 left-2 z-20 px-2 py-1 rounded bg-slate-900/90 border border-slate-700 text-[10px] font-bold text-slate-200">
                  BASELINE · H={scenarioResult.baseline.hazardScore.toFixed(2)} ({scenarioResult.baseline.riskClass})
                </div>
                <CesiumGlobe
                  studyArea={studyArea}
                  indiaBoundary={indiaBoundary}
                  dynamicSnapshot={activeSnapshot}
                  layerMode={layerMode}
                  showRiskLayer={showRiskLayer}
                  layerOpacity={layerOpacity}
                  terrainEnabled={terrainEnabled}
                  terrainExaggeration={terrainExaggeration}
                  showGridLines={showGridLines}
                  showReferenceLayer={showReferenceLayer}
                  riskZonePolygons={riskZonePolygons}
                  showIndiaOutline={showIndiaOutline}
                  showBoundary={showBoundary}
                  showWeatherSamples={showWeatherSamples}
                  selectedCellId={selectedCell?.cellId ?? null}
                  highlightedCellIds={highlightedCellIds}
                  flyToTarget={flyToTarget}
                  syncedCamera={syncedCamA}
                  onCameraChange={setSyncedCamB}
                  onSelectCell={setSelectedCell}
                  onTerrainStatus={setTerrainStatus}
                />
              </div>
              <div className="relative">
                <div className="absolute top-2 left-2 z-20 px-2 py-1 rounded bg-amber-950/90 border border-amber-700 text-[10px] font-bold text-amber-200">
                  HYPOTHETICAL · H={scenarioResult.scenario.hazardScore.toFixed(2)} ({scenarioResult.scenario.riskClass})
                </div>
                <CesiumGlobe
                  studyArea={studyArea}
                  indiaBoundary={indiaBoundary}
                  dynamicSnapshot={activeSnapshot}
                  scenarioCells={scenarioResult.scenario.cells}
                  layerMode={layerMode}
                  showRiskLayer={showRiskLayer}
                  layerOpacity={layerOpacity}
                  terrainEnabled={terrainEnabled}
                  terrainExaggeration={terrainExaggeration}
                  showGridLines={showGridLines}
                  showReferenceLayer={showReferenceLayer}
                  riskZonePolygons={riskZonePolygons}
                  showIndiaOutline={showIndiaOutline}
                  showBoundary={showBoundary}
                  showWeatherSamples={showWeatherSamples}
                  selectedCellId={selectedCell?.cellId ?? null}
                  highlightedCellIds={highlightedCellIds}
                  flyToTarget={flyToTarget}
                  syncedCamera={syncedCamB}
                  onCameraChange={setSyncedCamA}
                  onSelectCell={setSelectedCell}
                />
              </div>
            </div>
          ) : (
            <CesiumGlobe
              studyArea={studyArea}
              indiaBoundary={indiaBoundary}
              dynamicSnapshot={activeSnapshot}
              scenarioCells={scenarioResult?.scenario?.cells || null}
              layerMode={layerMode}
              showRiskLayer={showRiskLayer}
              layerOpacity={layerOpacity}
              terrainEnabled={terrainEnabled}
              terrainExaggeration={terrainExaggeration}
              showGridLines={showGridLines}
              showReferenceLayer={showReferenceLayer}
              riskZonePolygons={riskZonePolygons}
              roadFeatures={(scenarioResult?.exposureScenario || exposureSummary)?.roadFeatures || []}
              runoutSimulation={showRunoutSim ? (scenarioResult?.runoutSimulation || runoutSimulation) : null}
              showIndiaOutline={showIndiaOutline}
              showBoundary={showBoundary}
              showWeatherSamples={showWeatherSamples}
              selectedCellId={selectedCell?.cellId ?? null}
              highlightedCellIds={highlightedCellIds}
              flyToTarget={flyToTarget}
              autoOrbit={autoOrbit}
              onAutoOrbitChange={setAutoOrbit}
              cameraCommand={cameraCommand}
              onSelectCell={setSelectedCell}
              onTerrainStatus={setTerrainStatus}
            />
          )}

          {/* Floating Compact Layer Manager Toggle + Popover */}
          <div className="absolute top-3 left-3 z-20 flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                onClick={() => setLayerMenuOpen((v) => !v)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded bg-slate-900/90 hover:bg-slate-800 border border-slate-700 text-[11px] font-semibold text-slate-100 shadow cursor-pointer"
              >
                <Stack size={13} className="text-cyan-400" />
                <span>Layers</span>
              </button>
              <button
                onClick={handleFlyToStudyArea}
                className="px-2 py-1.5 rounded bg-slate-900/90 hover:bg-slate-800 border border-slate-700 text-[11px] font-semibold text-slate-200 cursor-pointer"
              >
                Study Area
              </button>
              <button
                onClick={handleFlyToIndia}
                className="px-2 py-1.5 rounded bg-slate-900/90 hover:bg-slate-800 border border-slate-700 text-[11px] font-semibold text-slate-200 cursor-pointer"
              >
                India
              </button>
              <button
                onClick={handleFlyToHighestCell}
                className="px-2 py-1.5 rounded bg-cyan-700/90 hover:bg-cyan-600 border border-cyan-500/60 text-[11px] font-bold text-white cursor-pointer"
              >
                Peak Risk Cell
              </button>
              <button
                onClick={() => setShowRunoutSim((v) => !v)}
                className={`px-2 py-1.5 rounded border text-[11px] font-bold transition cursor-pointer ${
                  showRunoutSim
                    ? 'bg-rose-600 border-rose-400 text-white shadow'
                    : 'bg-slate-900/90 hover:bg-slate-800 border-slate-700 text-rose-300'
                }`}
                title="Simulate illustrative D8 downslope landslide runout paths & potential road/settlement impact"
              >
                {showRunoutSim ? 'Hide Slide Sim' : 'Simulate Slide Path'}
              </button>
              <button
                onClick={() => setAutoOrbit((v) => !v)}
                className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded border text-[11px] font-bold transition cursor-pointer ${
                  autoOrbit
                    ? 'bg-emerald-600 border-emerald-400 text-white shadow'
                    : 'bg-slate-900/90 hover:bg-slate-800 border-slate-700 text-emerald-300'
                }`}
                title="Auto-rotate 360° around the 3D terrain"
              >
                <ArrowsClockwise size={13} className={autoOrbit ? 'animate-spin' : ''} />
                <span>{autoOrbit ? 'Stop 3D Rotate' : '3D Rotate'}</span>
              </button>
              <div className="hidden md:flex items-center bg-slate-900/90 border border-slate-700 rounded p-0.5 gap-0.5">
                {[
                  ['dynamic', 'Dynamic'],
                  ['static', 'Static AHP'],
                  ['rainfall', 'Rain'],
                  ['soil', 'Soil'],
                ].map(([mid, mlabel]) => (
                  <button
                    key={mid}
                    onClick={() => setLayerMode(mid)}
                    className={`px-2 py-1 rounded text-[10px] font-bold transition cursor-pointer ${
                      layerMode === mid
                        ? 'bg-cyan-600 text-white'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    {mlabel}
                  </button>
                ))}
              </div>
            </div>

            {layerMenuOpen && (
              <div className="w-64 bg-slate-900/95 backdrop-blur-sm border border-slate-700 rounded-lg p-3 shadow-xl space-y-2.5 text-[11px]">
                <div className="font-bold uppercase tracking-wider text-[10px] text-slate-400">
                  Risk Layer Mode
                </div>
                <div className="grid grid-cols-2 gap-1">
                  {LAYER_MODES.map((m) => (
                    <button
                      key={m.id}
                      onClick={() => setLayerMode(m.id)}
                      className={`px-2 py-1 rounded text-left font-semibold cursor-pointer ${
                        layerMode === m.id
                          ? 'bg-cyan-600 text-white'
                          : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>

                <div className="pt-2 border-t border-slate-800 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-300">Layer Opacity</span>
                    <span className="font-mono text-cyan-300">{Math.round(layerOpacity * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="15"
                    max="92"
                    value={Math.round(layerOpacity * 100)}
                    onChange={(e) => setLayerOpacity(Number(e.target.value) / 100)}
                    className="w-full accent-cyan-500 cursor-pointer"
                  />
                </div>

                <div className="pt-2 border-t border-slate-800 space-y-1.5">
                  {[
                    ['Risk Surface (Draped)', showRiskLayer, setShowRiskLayer],
                    ['3D Terrain Elevation', terrainEnabled, setTerrainEnabled],
                    ['Reference Roads & Labels', showReferenceLayer, setShowReferenceLayer],
                    ['Grid Lines (Thin)', showGridLines, setShowGridLines],
                    ['Weather Samples', showWeatherSamples, setShowWeatherSamples],
                    ['Study Boundary', showBoundary, setShowBoundary],
                    ['India Outline', showIndiaOutline, setShowIndiaOutline],
                  ].map(([lbl, val, setter]) => (
                    <label key={lbl} className="flex items-center justify-between cursor-pointer text-slate-200">
                      <span>{lbl}</span>
                      <input
                        type="checkbox"
                        checked={val}
                        onChange={(e) => setter(e.target.checked)}
                        className="accent-cyan-500"
                      />
                    </label>
                  ))}
                </div>

                {terrainEnabled && (
                  <div className="pt-1.5 border-t border-slate-800">
                    <div className="flex justify-between text-[10px] text-slate-400 mb-1">
                      <span>Terrain Exaggeration</span>
                      <span className="font-mono">{terrainExaggeration.toFixed(2)}x</span>
                    </div>
                    <input
                      type="range"
                      min="1.0"
                      max="3.0"
                      step="0.25"
                      value={terrainExaggeration}
                      onChange={(e) => setTerrainExaggeration(Number(e.target.value))}
                      className="w-full accent-cyan-500 cursor-pointer"
                    />
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Clear Terrain Unavailable / Disabled Banner */}
          {terrainStatus.mode === 'ellipsoid' && (
            <div className="absolute top-3 right-3 z-20 px-2.5 py-1.5 rounded-lg bg-amber-950/90 border border-amber-700/80 text-amber-200 text-[11px] flex items-center gap-1.5 backdrop-blur-sm">
              <Warning size={13} weight="fill" className="shrink-0" />
              <span>{terrainStatus.label}</span>
            </div>
          )}

          {/* Floating Bottom-Left Legend */}
          <div className="absolute bottom-3 left-3 z-20 bg-slate-900/90 backdrop-blur-sm border border-slate-700/90 rounded-lg px-3 py-2 text-[10px] max-w-sm">
            <div className="font-bold uppercase tracking-wider text-slate-400 mb-1">
              {layerMode === 'static' && 'Static Susceptibility (S)'}
              {layerMode === 'dynamic' && 'Dynamic Hazard H(x,t) (Uncalibrated)'}
              {layerMode === 'rainfall' && '24h Rainfall Accumulation (mm)'}
              {layerMode === 'soil' && 'Soil Moisture 0–7cm (%)'}
            </div>
            <div className="flex flex-wrap gap-2 text-slate-200 font-semibold">
              {(layerMode === 'static' || layerMode === 'dynamic') &&
                [
                  ['Very Low', '#15803d'],
                  ['Low', '#84cc16'],
                  ['Moderate', '#eab308'],
                  ['High', '#f97316'],
                  ['Very High', '#dc2626'],
                ].map(([l, c]) => (
                  <span key={l} className="flex items-center gap-1">
                    <span className="w-2 h-2 rounded-xs" style={{ backgroundColor: c }} />
                    {l}
                  </span>
                ))}
              {layerMode === 'rainfall' &&
                [
                  ['<10', '#14b8a6'],
                  ['10–30', '#0ea5e9'],
                  ['30–65', '#eab308'],
                  ['65–120', '#f97316'],
                  ['≥120mm', '#dc2626'],
                ].map(([l, c]) => (
                  <span key={l} className="flex items-center gap-1">
                    <span className="w-2 h-2 rounded-xs" style={{ backgroundColor: c }} />
                    {l}
                  </span>
                ))}
              {layerMode === 'soil' &&
                [
                  ['<25%', '#0d9488'],
                  ['25–35%', '#eab308'],
                  ['35–45%', '#f97316'],
                  ['≥45%', '#dc2626'],
                ].map(([l, c]) => (
                  <span key={l} className="flex items-center gap-1">
                    <span className="w-2 h-2 rounded-xs" style={{ backgroundColor: c }} />
                    {l}
                  </span>
                ))}
            </div>
            {studyArea?.id === 'india' && (
              <div className="text-amber-300 font-semibold mt-1">
                Coarse 9×9 national overview — not a high-resolution model.
              </div>
            )}
          </div>

          {/* 3D Orbit, Rotate, Tilt & Zoom Control Pod */}
          {!compareMode && (
            <div className="absolute bottom-3 right-3 z-20 flex items-center gap-1 bg-slate-900/90 backdrop-blur-sm border border-slate-700 rounded-lg px-2 py-1.5 shadow-xl text-[11px] font-semibold">
              <button
                onClick={() => sendCameraCommand('rotateLeft')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
                title="Rotate 3D view left (25°)"
              >
                ↺
              </button>
              <button
                onClick={() => setAutoOrbit((v) => !v)}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded cursor-pointer ${
                  autoOrbit ? 'bg-emerald-600 text-white' : 'bg-slate-800 hover:bg-slate-700 text-emerald-300'
                }`}
                title="Toggle smooth 360° 3D orbit rotation"
              >
                {autoOrbit ? <Pause size={12} /> : <Play size={12} />}
                <span>Orbit</span>
              </button>
              <button
                onClick={() => sendCameraCommand('rotateRight')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
                title="Rotate 3D view right (25°)"
              >
                ↻
              </button>
              <span className="h-4 w-px bg-slate-700 mx-0.5" />
              <button
                onClick={() => sendCameraCommand('tilt3D')}
                className="inline-flex items-center gap-1 px-2 py-1 rounded bg-cyan-700/80 hover:bg-cyan-600 text-white cursor-pointer"
                title="Oblique 3D mountain flyover angle"
              >
                <Cube size={12} />
                <span>3D</span>
              </button>
              <button
                onClick={() => sendCameraCommand('topDown')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
                title="Top-down overhead angle"
              >
                Top
              </button>
              <button
                onClick={() => sendCameraCommand('resetNorth')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
                title="Reset heading to North"
              >
                N
              </button>
              <span className="h-4 w-px bg-slate-700 mx-0.5" />
              <button
                onClick={() => sendCameraCommand('zoomIn')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
                title="Zoom in"
              >
                +
              </button>
              <button
                onClick={() => sendCameraCommand('zoomOut')}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
                title="Zoom out"
              >
                −
              </button>
            </div>
          )}
        </div>

        {/* Contextual Information & Scientific Analysis Panel */}
        <div className="xl:col-span-3 bg-[#111827] border-b xl:border-b-0 xl:border-r border-slate-800 p-3.5 space-y-3 text-xs overflow-y-auto">
          <div className="flex items-center justify-between border-b border-slate-800 pb-2">
            <span className="font-bold uppercase tracking-wider text-[11px] text-slate-300">
              GIS Analysis Panel
            </span>
            <span className="text-[10px] font-mono text-slate-400">{terrainStatus.label}</span>
          </div>

          <div className="grid grid-cols-3 gap-1 bg-slate-900 p-1 rounded border border-slate-800">
            {[
              ['inspector', 'Inspector'],
              ['areas', 'Zone Areas'],
              ['quality', 'Quality & Val.'],
            ].map(([tid, tlabel]) => (
              <button
                key={tid}
                onClick={() => setPanelTab(tid)}
                className={`py-1 px-1.5 rounded text-[10px] font-bold transition cursor-pointer ${
                  panelTab === tid
                    ? 'bg-cyan-600 text-white'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {tlabel}
              </button>
            ))}
          </div>

          {panelTab === 'inspector' && (
            <>

          {/* Active Snapshot Summary */}
          {activeSnapshot ? (
            <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1.5">
              <div className="flex justify-between">
                <span className="text-slate-400">Area Hazard H(x,t)</span>
                <span className="font-bold text-white">
                  {(scenarioResult?.scenario?.hazardScore ?? activeSnapshot.hazardScore).toFixed(2)} (
                  {scenarioResult?.scenario?.riskClass ?? activeSnapshot.riskClass})
                </span>
              </div>
              {scenarioResult && (
                <div className="flex justify-between text-amber-300">
                  <span>Scenario Δ vs Baseline</span>
                  <span className="font-mono font-bold">
                    {scenarioResult.baseline.hazardScore.toFixed(2)} → {scenarioResult.scenario.hazardScore.toFixed(2)} (
                    {(scenarioResult.hazardDelta >= 0 ? '+' : '') + scenarioResult.hazardDelta.toFixed(2)})
                  </span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-slate-400">Data Confidence</span>
                <span className="font-semibold text-cyan-300">
                  {Math.round(activeSnapshot.dataConfidence * 100)}% ({activeSnapshot.confidenceCategory})
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Freshness</span>
                <span className={activeSnapshot.isStale ? 'text-amber-300 font-bold' : 'text-emerald-300 font-semibold'}>
                  {activeSnapshot.isStale ? 'Stale' : 'Fresh'} ({activeSnapshot.dataAgeMinutes ?? '—'}m)
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Timestamp</span>
                <span className="font-mono text-[10px] text-slate-300">{activeSnapshot.validTimeUtc}</span>
              </div>
            </div>
          ) : (
            <div className="p-2.5 rounded bg-amber-950/40 border border-amber-800/50 text-amber-200 flex items-center gap-2">
              <Warning size={14} weight="fill" className="shrink-0" />
              <span>No snapshot for {horizon === 0 ? 'Current' : `+${horizon}h`}. Click Sync.</span>
            </div>
          )}

          {/* Selected Cell Details */}
          <div className="p-3 rounded bg-slate-900/90 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-bold text-slate-200">Selected Risk Cell</span>
              {selectedStaticCell && (
                <button
                  onClick={handleFlyToSelectedCell}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-cyan-600 hover:bg-cyan-500 text-white text-[10px] font-bold cursor-pointer"
                >
                  <Crosshair size={11} weight="bold" />
                  <span>Fly to cell</span>
                </button>
              )}
            </div>

            {selectedStaticCell ? (
              <div className="space-y-1.5 text-[11px]">
                <div className="flex justify-between">
                  <span className="text-slate-400">Cell ID</span>
                  <span className="font-mono font-bold text-white">
                    R{selectedStaticCell.row + 1}·C{selectedStaticCell.col + 1} (#{selectedStaticCell.id})
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Coordinates</span>
                  <span className="font-mono text-slate-200">
                    {selectedStaticCell.lat.toFixed(4)}°N, {selectedStaticCell.lng.toFixed(4)}°E
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Elevation / Slope</span>
                  <span className="font-mono text-slate-200">
                    {selectedStaticCell.elevM ?? selectedStaticCell.elev ?? '—'}m{selectedCell?.terrainElev != null ? ` (3D:${selectedCell.terrainElev}m)` : ''} · {selectedStaticCell.slope ?? '—'}°
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">AHP Weighted Overlay</span>
                  <span className="font-mono text-slate-200">
                    {selectedStaticCell.riskExcluded
                      ? `No Risk (${selectedStaticCell.excludedReason || 'Sea / ≤5m'})`
                      : selectedStaticCell.susceptibilityScore != null
                      ? `${selectedStaticCell.susceptibilityScore.toFixed(3)} (${selectedStaticCell.susceptibilityClass || selectedStaticCell.riskClass})`
                      : selectedStaticCell.incomplete
                      ? 'Incomplete'
                      : `LSI ${selectedStaticCell.lsi} (${selectedStaticCell.riskClass})`}
                  </span>
                </div>
                {activeSelectedCell && (
                  <>
                    <div className="flex justify-between">
                      <span className="text-slate-400">Dynamic Risk Score</span>
                      <span className="font-bold text-cyan-300">
                        {activeSelectedCell.hazardScore.toFixed(2)} ({activeSelectedCell.riskClass})
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-slate-400">24h Rain / Soil</span>
                      <span className="font-mono text-slate-200">
                        {activeSelectedCell.rain24hMm ?? '—'} mm / {activeSelectedCell.soilMoisturePct ?? '—'}%
                      </span>
                    </div>
                  </>
                )}
                {selectedBaselineCell && selectedScenarioCell && (
                  <div className="pt-1.5 border-t border-slate-800 text-[10px] text-amber-300 font-semibold">
                    Cell Diff: {selectedBaselineCell.hazardScore.toFixed(2)} ({selectedBaselineCell.riskClass}) →{' '}
                    {selectedScenarioCell.hazardScore.toFixed(2)} ({selectedScenarioCell.riskClass})
                  </div>
                )}
              </div>
            ) : (
              <div className="text-[11px] text-slate-400">
                Click any cell on the 3D globe to inspect hazard, susceptibility, rainfall &amp; confidence.
              </div>
            )}
          </div>

          {/* Snapshot Comparison Summary */}
          <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-bold text-slate-200">Timeline Comparison</span>
              <select
                value={compareHorizon}
                onChange={(e) => setCompareHorizon(Number(e.target.value))}
                className="bg-slate-800 border border-slate-700 rounded px-1.5 py-0.5 text-[10px] font-mono"
              >
                <option value={6}>0h vs +6h</option>
                <option value={12}>0h vs +12h</option>
                <option value={24}>0h vs +24h</option>
                <option value={48}>0h vs +48h</option>
              </select>
            </div>
            {currentSnapshot && compareSnapshot ? (
              <div className="flex items-center justify-between text-[11px]">
                <span>0h: <strong>{currentSnapshot.hazardScore.toFixed(2)}</strong></span>
                <span>+{compareHorizon}h: <strong>{compareSnapshot.hazardScore.toFixed(2)}</strong></span>
                <span className="font-mono text-cyan-300">
                  Δ {(compareSnapshot.hazardScore - currentSnapshot.hazardScore >= 0 ? '+' : '') +
                    (compareSnapshot.hazardScore - currentSnapshot.hazardScore).toFixed(2)}
                </span>
              </div>
            ) : (
              <div className="text-[11px] text-slate-500">Unavailable for selected horizon.</div>
            )}
          </div>
            </>
          )}

          {panelTab === 'areas' && (
            <div className="space-y-2.5 text-[11px]">
              {accuracyReport ? (() => {
                const areaData = accuracyReport.dynamicHazardAreas || accuracyReport.staticSusceptibilityAreas;
                const modeLabel = accuracyReport.dynamicHazardAreas ? `Dynamic Hazard (+${horizon}h)` : 'Static Susceptibility';
                return (
                  <>
                    <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1">
                      <div className="flex justify-between">
                        <span className="text-slate-400">Active Zone Layer</span>
                        <span className="font-bold text-cyan-300">{modeLabel}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-400">Total Study Area</span>
                        <span className="font-mono font-bold text-white">
                          {areaData.totalAreaKm2} km² ({areaData.totalAreaHa} ha)
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-400">High + Very High</span>
                        <span className="font-mono font-bold text-orange-300">
                          {areaData.highAndVeryHighKm2} km² ({areaData.highAndVeryHighPct}%)
                        </span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-400">Area Reconciliation</span>
                        <span className={areaData.reconciled ? 'text-emerald-300 font-semibold' : 'text-amber-300 font-semibold'}>
                          {areaData.reconciled ? 'Reconciled' : 'Check'} (Δ {areaData.reconciliationDiffPct}%)
                        </span>
                      </div>
                      <div className="text-[10px] text-slate-500 pt-1">
                        Method: {areaData.areaCalculationMethod} · {areaData.crs}
                      </div>
                    </div>

                    <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1.5">
                      <div className="font-bold text-slate-200 mb-1">Zone Breakdown</div>
                      {Object.entries(areaData.zones || {}).map(([cls, z]) => (
                        <div key={cls} className="flex items-center justify-between border-b border-slate-800/60 pb-1 last:border-0 last:pb-0">
                          <span className="text-slate-300">{cls}</span>
                          <span className="font-mono text-slate-200">
                            {z.areaKm2} km² · {z.areaHa} ha ({z.pct}%)
                          </span>
                        </div>
                      ))}
                    </div>

                    <a
                      href={`/api/study-areas/${encodeURIComponent(studyArea.id)}/risk-zones.geojson?mode=${accuracyReport.dynamicHazardAreas ? 'dynamic' : 'static'}&horizon_hours=${horizon}`}
                      target="_blank"
                      rel="noreferrer"
                      className="block w-full text-center py-1.5 px-2 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-cyan-300 font-semibold text-[11px]"
                    >
                      Export Zone Polygons (GeoJSON)
                    </a>

                    {/* Exposure & Consequence Card */}
                    {(() => {
                      const activeExp = scenarioResult?.exposureScenario || exposureSummary;
                      const baseExp = scenarioResult?.exposureBaseline;
                      return (
                        <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1.5">
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-slate-200">Exposure &amp; Impact</span>
                            <span className="text-[10px] font-mono text-slate-400">
                              {activeExp?.available ? activeExp.source : 'Unavailable'}
                            </span>
                          </div>
                          {activeExp?.available ? (
                            <>
                              <div className="flex justify-between">
                                <span className="text-slate-400">High/VH Roads</span>
                                <span className="font-mono font-bold text-orange-300">
                                  {activeExp.highAndVeryHighRoadCount ?? 0} / {activeExp.totalRoadCount ?? 0} ({activeExp.highAndVeryHighRoadKm} km)
                                  {baseExp ? ` (was ${baseExp.highAndVeryHighRoadCount ?? 0})` : ''}
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-400">All Roads at Risk (Mod+)</span>
                                <span className="font-mono font-bold text-amber-200">
                                  {activeExp.atRiskRoadCount ?? 0} / {activeExp.totalRoadCount ?? 0} roads ({activeExp.totalRoadKm} km total)
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-400">High/VH Settlements</span>
                                <span className="font-mono font-bold text-amber-300">
                                  {activeExp.highAndVeryHighSettlements} / {activeExp.totalSettlements}
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-400">Critical Facilities</span>
                                <span className="font-mono font-bold text-cyan-300">
                                  {activeExp.highAndVeryHighFacilities} / {activeExp.totalFacilities}
                                </span>
                              </div>
                              {activeExp.exposedRoads?.length > 0 && (
                                <div className="text-[10px] text-slate-300 pt-1 border-t border-slate-800 space-y-0.5">
                                  <div className="font-semibold text-slate-200">Roads at Risk:</div>
                                  {activeExp.exposedRoads.slice(0, 5).map((rd, idx) => (
                                    <div key={`${rd.name}-${idx}`} className="flex justify-between font-mono text-[10px]">
                                      <span className="truncate pr-2">{rd.name}</span>
                                      <span className="text-orange-300 shrink-0">{rd.riskClass} · {rd.exposedKm}km</span>
                                    </div>
                                  ))}
                                </div>
                              )}
                              {activeExp.exposedSettlementNames?.length > 0 && (
                                <div className="text-[10px] text-slate-300 pt-1 border-t border-slate-800">
                                  <strong>Settlements:</strong> {activeExp.exposedSettlementNames.slice(0, 5).join(', ')}
                                </div>
                              )}
                            </>
                          ) : (
                            <div className="text-[10px] text-amber-300">
                              {activeExp?.statusMessage || 'Exposure data unavailable — retry OSM fetch or upload GeoJSON.'}
                            </div>
                          )}
                          <div className="grid grid-cols-2 gap-1.5 pt-1">
                            <button
                              onClick={handleRefreshExposure}
                              disabled={loadingExposure}
                              className="py-1 px-2 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 font-semibold text-[10px] cursor-pointer disabled:opacity-50"
                            >
                              {loadingExposure ? 'Loading...' : 'Retry OSM Fetch'}
                            </button>
                            <label className="py-1 px-2 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-cyan-300 font-semibold text-[10px] text-center cursor-pointer">
                              Upload GeoJSON
                              <input
                                type="file"
                                accept=".geojson,.json"
                                onChange={handleUploadExposureFile}
                                className="hidden"
                              />
                            </label>
                          </div>
                        </div>
                      );
                    })()}

                    {/* Downslope Landslide Runout & Damage Simulation Card */}
                    {showRunoutSim && (() => {
                      const sim = scenarioResult?.runoutSimulation || runoutSimulation;
                      return (
                        <div className="p-2.5 rounded bg-rose-950/30 border border-rose-800/60 space-y-1.5">
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-rose-200">Runout &amp; Damage Simulation</span>
                            <span className="text-[10px] font-mono text-rose-300">
                              {sim?.initiationCount ?? 0} paths
                            </span>
                          </div>
                          {sim?.available ? (
                            <>
                              <div className="text-[10px] text-slate-300">{sim.statusMessage}</div>
                              <div className="flex justify-between">
                                <span className="text-slate-400">Roads in Runout Path</span>
                                <span className="font-mono font-bold text-rose-300">
                                  {sim.impactedRoadCount} ({sim.impactedRoadKm} km)
                                </span>
                              </div>
                              <div className="flex justify-between">
                                <span className="text-slate-400">Settlements / Facilities</span>
                                <span className="font-mono text-amber-300">
                                  {sim.impactedSettlements?.length ?? 0} / {sim.impactedFacilities?.length ?? 0}
                                </span>
                              </div>
                              {sim.impactedRoads?.length > 0 && (
                                <div className="text-[10px] text-rose-200 pt-1 border-t border-rose-900/50">
                                  <strong>Impacted Roads:</strong>{' '}
                                  {sim.impactedRoads.slice(0, 4).map((r) => `${r.name} (${r.impactedKm}km)`).join(', ')}
                                </div>
                              )}
                              <div className="text-[9px] text-slate-400 italic pt-1">{sim.disclaimer}</div>
                            </>
                          ) : (
                            <div className="text-[10px] text-slate-400">Computing downslope runout paths…</div>
                          )}
                        </div>
                      );
                    })()}
                  </>
                );
              })() : (
                <div className="text-slate-400">Loading geodesic zone area statistics…</div>
              )}
            </div>
          )}

          {panelTab === 'quality' && (
            <div className="space-y-2.5 text-[11px]">
              {accuracyReport ? (
                <>
                  <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1.5">
                    <div className="font-bold text-slate-200">Empirical Validation</div>
                    {accuracyReport.validation?.available ? (
                      <>
                        <div className="flex justify-between">
                          <span className="text-slate-400">ROC AUC (Overall)</span>
                          <span className="font-mono font-bold text-emerald-300">{accuracyReport.validation.rocAuc}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-400">Precision / Recall / F1</span>
                          <span className="font-mono text-slate-200">
                            {accuracyReport.validation.precision} / {accuracyReport.validation.recall} / {accuracyReport.validation.f1Score}
                          </span>
                        </div>
                        {accuracyReport.validation.spatialHoldoutMetrics && (
                          <div className="flex justify-between">
                            <span className="text-slate-400">Spatial Holdout AUC</span>
                            <span className="font-mono text-cyan-300">
                              {accuracyReport.validation.spatialHoldoutMetrics.rocAuc ?? '—'}
                            </span>
                          </div>
                        )}
                      </>
                    ) : (
                      <div className="text-amber-300 font-semibold">
                        {accuracyReport.validation?.statusMessage || 'Model validation unavailable — insufficient verified landslide inventory.'}
                      </div>
                    )}
                  </div>

                  <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1">
                    <div className="font-bold text-slate-200">Uncertainty &amp; Sensitivity</div>
                    <div className="flex justify-between">
                      <span className="text-slate-400">Completeness</span>
                      <span className="font-mono text-slate-200">{accuracyReport.uncertainty?.dataCompletenessPct}%</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-slate-400">Static / Weather / Eff. Res.</span>
                      <span className="font-mono text-slate-200">
                        ~{accuracyReport.uncertainty?.staticRasterResolutionM ?? '—'}m / ~{accuracyReport.uncertainty?.weatherInputResolutionM ?? '—'}m / ~{accuracyReport.uncertainty?.effectiveModelResolutionM}m
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-slate-400">AHP ±15% Weight Flip</span>
                      <span className="font-mono text-slate-200">
                        {accuracyReport.uncertainty?.sensitivityAnalysis?.cellsChangingClassOnWeightShiftPct}% cells
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-slate-400">Model Version</span>
                      <span className="font-mono text-cyan-300">{accuracyReport.modelVersion} (Uncalibrated)</span>
                    </div>
                  </div>

                  <div className="p-2.5 rounded bg-slate-900/90 border border-slate-800 space-y-1.5">
                    <div className="font-bold text-slate-200">Data-Source Registry</div>
                    {(accuracyReport.dataRegistry || []).map((ds) => (
                      <div key={ds.id} className="border-b border-slate-800/70 pb-1 last:border-0 last:pb-0">
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-semibold text-slate-200 truncate">{ds.datasetName}</span>
                          <span
                            className={`px-1.5 py-0.5 rounded text-[9px] font-bold shrink-0 ${
                              ds.dataCategory === 'Proxy' || ds.dataCategory.includes('Missing')
                                ? 'bg-amber-950 text-amber-300 border border-amber-700/60'
                                : 'bg-emerald-950 text-emerald-300 border border-emerald-700/60'
                            }`}
                          >
                            {ds.dataCategory}
                          </span>
                        </div>
                        <div className="text-[10px] text-slate-400">{ds.spatialResolution}</div>
                      </div>
                    ))}
                  </div>
                </>
              ) : (
                <div className="text-slate-400">Loading validation &amp; data-quality report…</div>
              )}
            </div>
          )}
        </div>

        {/* Collapsible Gemini AI Assistant Drawer */}
        {assistantOpen && (
          <div className="xl:col-span-3 p-2.5 bg-[#0b1117]">
            <AssistantPanel
              studyAreaId={studyArea?.id}
              studyAreaName={studyArea?.name}
              horizonHours={horizon}
              selectedCellId={selectedCell?.cellId ?? null}
              onExecuteMapActions={executeMapActions}
              onClose={() => setAssistantOpen(false)}
            />
          </div>
        )}
      </div>

      {/* 4. BOTTOM FORECAST TIMELINE BAR */}
      <div className="px-4 py-2 bg-[#0f1722] border-t border-slate-800 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => handleStepHorizon(-1)}
            disabled={availableHorizons.length <= 1}
            className="p-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 disabled:opacity-40 cursor-pointer"
            aria-label="Previous horizon"
          >
            <CaretLeft size={13} weight="bold" />
          </button>
          <button
            onClick={() => setPlaying((p) => !p)}
            disabled={availableHorizons.length <= 1}
            className="p-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-cyan-400 disabled:opacity-40 cursor-pointer"
            aria-label={playing ? 'Pause forecast timeline' : 'Play forecast timeline'}
          >
            {playing ? <Pause size={13} weight="fill" /> : <Play size={13} weight="fill" />}
          </button>
          <button
            onClick={() => handleStepHorizon(1)}
            disabled={availableHorizons.length <= 1}
            className="p-1 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 disabled:opacity-40 cursor-pointer"
            aria-label="Next horizon"
          >
            <CaretRight size={13} weight="bold" />
          </button>

          <div className="flex items-center gap-1 ml-2">
            {HORIZONS.map((hz) => {
              const avail = hz.h === 0 || Boolean(dynamicData?.horizons?.[String(hz.h)]);
              return (
                <button
                  key={hz.h}
                  onClick={() => setHorizon(hz.h)}
                  disabled={!avail}
                  className={`px-2.5 py-0.5 rounded font-mono text-[11px] font-bold transition cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed ${
                    horizon === hz.h
                      ? 'bg-cyan-600 text-white'
                      : 'bg-slate-800 text-slate-300 border border-slate-700 hover:border-cyan-500/60'
                  }`}
                >
                  {hz.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center gap-3 text-[11px] font-mono text-slate-400">
          <span>
            Valid: <strong className="text-slate-200">{activeSnapshot?.validTimeUtc || 'Unavailable'}</strong>
          </span>
          <span className="hidden sm:inline">·</span>
          <span className="hidden sm:inline">
            AHP {ahpModelConfig?.modelVersion || 'ahp-wo-1.0.0'} (CR={ahpModelConfig?.cr ?? '—'}) · Dynamic v{activeSnapshot?.modelVersion || '1.0.0'} (uncalibrated)
          </span>
        </div>
      </div>
    </section>
  );
}
