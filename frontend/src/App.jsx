import { useCallback, useEffect, useRef, useState } from 'react';
import { SpinnerGap } from '@phosphor-icons/react';
import { api, isStaticMode } from './api';
import { DEFAULT_THRESHOLDS, DEFAULT_WEIGHTS, createCirclePolygon } from './constants';
import Sidebar from './components/Sidebar';
import Header from './components/Header';
import WarningBanner from './components/WarningBanner';
import ToastList from './components/ToastList';
import { FeedModal, ObservationModal } from './components/Modals';
import DashboardView from './views/DashboardView';
import StudyAreaView from './views/StudyAreaView';
import RiskMapView from './views/RiskMapView';
import AhpAnalysisView from './views/AhpAnalysisView';
import AnalyticsView from './views/AnalyticsView';
import Explorer3DView from './views/Explorer3DView';
import InventoryView from './views/InventoryView';
import ReportsView from './views/ReportsView';

export default function App() {
  const [activeView, setActiveView] = useState('3d-explorer');
  const [hasVisited3D, setHasVisited3D] = useState(true);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  const [weatherMode, setWeatherMode] = useState('demo');
  const [weights, setWeights] = useState(DEFAULT_WEIGHTS);
  const [thresholds, setThresholds] = useState(DEFAULT_THRESHOLDS);
  const [demoRain, setDemoRain] = useState({
    current24h: 86.0,
    soilMoisturePct: 44.5,
    tempC: 20.4,
    dailyLabels: ['D-3', 'D-2', 'D-1', 'Today', 'D+1', 'D+2', 'D+3'],
    dailyValues: [42.5, 64.2, 78.4, 86.0, 94.0, 71.5, 53.0],
  });
  const [presets, setPresets] = useState([]);
  const [indiaBoundary, setIndiaBoundary] = useState(null);
  const [savedStudyAreas, setSavedStudyAreas] = useState([]);
  const [snapshots, setSnapshots] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [alertEvents, setAlertEvents] = useState([]);
  const [dynamicData, setDynamicData] = useState(null);
  const [ahpModelConfig, setAhpModelConfig] = useState(null);
  const [backtest, setBacktest] = useState(null);
  const [studyArea, setStudyArea] = useState(null);
  const [inventory, setInventory] = useState([]);
  const [computed, setComputed] = useState({
    compositeScore: 0.72,
    overallRisk: 'HIGH',
    highRiskPct: 28.0,
    areaByClass: {},
    cellCountByClass: {},
    factorAvgPct: {},
    hitRatePct: null,
    rocAuc: null,
    rocCurve: [],
  });

  const [basemap, setBasemap] = useState('terrain');
  const [layers, setLayers] = useState({
    indiaOutline: true,
    boundary: true,
    zones: true,
    demPoints: false,
    hotspots: true,
    zoneOpacity: 0.55,
  });

  const [drawingActive, setDrawingActive] = useState(false);
  const [drawingVertices, setDrawingVertices] = useState([]);
  const [flyToId, setFlyToId] = useState(null);

  const [loadingMsg, setLoadingMsg] = useState('');
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [geoBadge, setGeoBadge] = useState('Nominatim Ready');
  const [backendStatus, setBackendStatus] = useState('FastAPI Ready');

  const [feedModal, setFeedModal] = useState({ open: false, tab: 'search' });
  const [obsModal, setObsModal] = useState({ open: false, item: null });
  const [toasts, setToasts] = useState([]);
  const toastSeq = useRef(1);

  const notify = useCallback((message, type = 'info') => {
    const id = toastSeq.current++;
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3400);
  }, []);

  const applyServerPayload = useCallback((payload) => {
    if (payload.config) {
      setWeatherMode(payload.config.weatherMode);
      setWeights(payload.config.weights);
      setThresholds(payload.config.thresholds);
    }
    if (payload.demoRain) setDemoRain(payload.demoRain);
    if (payload.presets) setPresets(payload.presets);
    if (payload.indiaBoundary) setIndiaBoundary(payload.indiaBoundary);
    if (payload.studyArea) setStudyArea(payload.studyArea);
    if (payload.inventory) setInventory(payload.inventory);
    if (payload.computed) setComputed(payload.computed);
    if (payload.savedStudyAreas) setSavedStudyAreas(payload.savedStudyAreas);
    if (payload.snapshots) setSnapshots(payload.snapshots);
    if (payload.alerts) setAlerts(payload.alerts);
    if (payload.alertEvents) setAlertEvents(payload.alertEvents);
    if (payload.dynamic) setDynamicData(payload.dynamic);
    if (payload.ahpModelConfig) setAhpModelConfig(payload.ahpModelConfig);
  }, []);

  const runBackendAnalysis = useCallback(
    async (payload, toastLabel) => {
      setIsAnalyzing(true);
      setLoadingMsg(
        `Analyzing ${payload.name || payload.presetId}: Sampling Copernicus 90m DEM & Weather...`
      );
      try {
        const res = await api.analyzeStudyArea(payload);
        applyServerPayload(res);
        const demTag = res.studyArea.demLive ? 'Copernicus 90m DEM' : 'Synthetic DEM Fallback';
        notify(
          `${toastLabel || res.studyArea.name} (${demTag} · Max Slope ${res.studyArea.demStats.maxSlope}°)`,
          'success'
        );
      } catch (err) {
        notify(`Analysis failed: ${err.message}`, 'info');
      } finally {
        setIsAnalyzing(false);
        setLoadingMsg('');
      }
    },
    [applyServerPayload, notify]
  );

  // Bootstrap on mount
  useEffect(() => {
    let active = true;
    (async () => {
      setLoadingMsg('Bootstrapping GeoRisk SQLite & GIS workspace...');
      try {
        const boot = await api.bootstrap();
        if (!active) return;
        applyServerPayload(boot);
        setBackendStatus(isStaticMode() ? 'Static (GitHub)' : 'FastAPI Ready');
        if (!isStaticMode() && boot.studyArea && !boot.studyArea.demLive) {
          await runBackendAnalysis(
            {
              id: boot.studyArea.id,
              presetId: boot.studyArea.presetId || undefined,
              name: boot.studyArea.name,
              source: boot.studyArea.source,
              geojson: boot.studyArea.geojson,
            },
            `Synced ${boot.studyArea.name}`
          );
        }
      } catch (err) {
        if (!active) return;
        setBackendStatus('Error');
        notify(`Backend connection error: ${err.message}`, 'info');
      } finally {
        if (active) setLoadingMsg('');
      }
    })();
    return () => {
      active = false;
    };
  }, [applyServerPayload, notify, runBackendAnalysis]);

  const activeRainData =
    !studyArea || weatherMode === 'demo' ? demoRain : studyArea.liveWeather;

  const isAlert =
    activeRainData.current24h >= thresholds.rainMm ||
    computed.compositeScore >= thresholds.riskScore;
  const isCritical =
    activeRainData.current24h >= 115 || computed.compositeScore >= 0.8;

  const handleGeocode = async (query) => {
    const data = await api.geocode(query);
    if (data.live) setGeoBadge('Nominatim Live');
    else if (data.fallbackPresets?.length > 0) setGeoBadge('Preset Fallback');
    else setGeoBadge('Offline');
    return data;
  };

  const handleSelectNominatim = async (item) => {
    const parts = (item.display_name || '').split(',').map((s) => s.trim());
    const cleanName = parts.length >= 2 ? `${parts[0]}, ${parts[1]}` : parts[0] || 'Searched Region';

    let geom = item.geojson;
    if (!geom || (geom.type !== 'Polygon' && geom.type !== 'MultiPolygon')) {
      if (Array.isArray(item.boundingbox) && item.boundingbox.length === 4) {
        const [s, n, w, e] = item.boundingbox.map(Number);
        if (Math.abs(n - s) >= 0.02 && Math.abs(e - w) >= 0.02) {
          geom = {
            type: 'Polygon',
            coordinates: [[[w, s], [w, n], [e, n], [e, s], [w, s]]],
          };
        } else {
          geom = createCirclePolygon(Number(item.lat), Number(item.lon), 12);
        }
      } else {
        geom = createCirclePolygon(Number(item.lat), Number(item.lon), 12);
      }
    }
    await runBackendAnalysis({ name: cleanName, source: 'Nominatim Search', geojson: geom });
  };

  const handleUploadGeoJson = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async (e) => {
      try {
        const parsed = JSON.parse(e.target.result);
        const cleanName =
          file.name.replace(/\.(geo)?json$/i, '').replace(/[_-]+/g, ' ') || 'Uploaded Study Area';
        await runBackendAnalysis({ name: cleanName, source: 'Uploaded GeoJSON', geojson: parsed });
      } catch {
        notify('Could not parse GeoJSON file — verify valid JSON syntax.', 'info');
      }
    };
    reader.readAsText(file);
  };

  const handleSwitchWeatherMode = async (mode) => {
    try {
      const res = await api.setWeatherMode(mode);
      applyServerPayload(res);
      notify(
        mode === 'demo'
          ? 'Switched to Monsoon Peak Demo (86 mm / 24h) & saved'
          : `Switched to Live Open-Meteo (${res.studyArea.liveWeather.current24h} mm / 24h) & saved`,
        'info'
      );
    } catch (err) {
      notify(`Could not switch weather mode: ${err.message}`, 'info');
    }
  };

  const handleSaveAhp = async ({ weights: nextWeights, thresholds: nextThresholds }) => {
    try {
      const res = await api.saveAhpConfig({ weights: nextWeights, thresholds: nextThresholds });
      applyServerPayload(res);
      notify(
        `Saved AHP config to SQLite & recomputed ${res.studyArea.name} (Risk ${res.computed.compositeScore.toFixed(2)})`,
        'success'
      );
    } catch (err) {
      notify(`Failed to save AHP config: ${err.message}`, 'info');
    }
  };

  const handleSubmitObservation = async (payload, editId) => {
    try {
      const res = editId
        ? await api.updateInventory(editId, payload)
        : await api.createInventory(payload);
      setInventory(res.inventory);
      setComputed(res.computed);
      setObsModal({ open: false, item: null });
      notify(
        editId
          ? `Updated "${payload.name}" in SQLite`
          : `Saved "${payload.name}" to SQLite & plotted on map!`,
        'success'
      );
    } catch (err) {
      notify(`Failed to save observation: ${err.message}`, 'info');
    }
  };

  const handleDeleteObservation = async (id) => {
    try {
      const res = await api.deleteInventory(id);
      setInventory(res.inventory);
      setComputed(res.computed);
      notify('Deleted observation from SQLite', 'info');
    } catch (err) {
      notify(`Delete failed: ${err.message}`, 'info');
    }
  };

  const handleActivateSavedArea = async (areaId) => {
    try {
      const res = await api.activateStudyArea(areaId);
      applyServerPayload(res);
      notify(`Loaded "${res.studyArea.name}" from SQLite workspace`, 'success');
    } catch (err) {
      notify(`Failed to load area: ${err.message}`, 'info');
    }
  };

  const handleDeleteSavedArea = async (areaId) => {
    try {
      const res = await api.deleteStudyArea(areaId);
      setSavedStudyAreas(res.savedStudyAreas);
      notify('Removed saved study area', 'info');
    } catch (err) {
      notify(err.message, 'info');
    }
  };

  const handleAckAlert = async (id) => {
    try {
      const res = await api.acknowledgeAlert(id);
      if (res.alerts) setAlerts(res.alerts);
      if (res.alertEvents) setAlertEvents(res.alertEvents);
      notify('Alert acknowledged', 'success');
    } catch (err) {
      notify(err.message, 'info');
    }
  };

  const handleRefreshDynamic = async () => {
    if (!studyArea) return;
    try {
      const res = await api.refreshDynamicRisk(studyArea.id);
      if (res.dynamic) setDynamicData(res.dynamic);
      if (res.alertEvents) setAlertEvents(res.alertEvents);
      const bt = await api.getBacktest(studyArea.id);
      setBacktest(bt);
      notify(`Synced live weather & dynamic hazard for ${studyArea.name}`, 'success');
    } catch (err) {
      notify(`Live weather refresh failed: ${err.message}`, 'info');
    }
  };

  const handleSelectStudyArea = async (areaId) => {
    const isPreset = presets.some((p) => p.id === areaId);
    if (isPreset) {
      await runBackendAnalysis({ presetId: areaId });
    } else {
      await handleActivateSavedArea(areaId);
    }
  };

  useEffect(() => {
    if (!studyArea?.id) return;
    api.getBacktest(studyArea.id).then(setBacktest).catch(() => {});
  }, [studyArea?.id, inventory.length]);

  const handleToggleDrawMode = (enable) => {
    setDrawingActive(enable);
    setDrawingVertices([]);
    if (enable) {
      notify('Drawing mode active: Click 3+ points on the map, then click "Finish & Analyze".', 'info');
    }
  };

  const handleFinishDraw = async () => {
    if (drawingVertices.length < 3) {
      notify('Click at least 3 vertices on the map to form a polygon.', 'info');
      return;
    }
    const coords = drawingVertices.map((p) => [p[1], p[0]]);
    coords.push([...coords[0]]);
    const geom = { type: 'Polygon', coordinates: [coords] };
    setDrawingActive(false);
    setDrawingVertices([]);
    await runBackendAnalysis(
      { name: 'Custom Drawn Watershed', source: 'Drawn Polygon', geojson: geom },
      'Analyzed Custom Drawn Watershed'
    );
  };

  return (
    <div className="min-h-screen flex flex-col">
      <Sidebar
        activeView={activeView}
        onSwitchView={(view) => {
          setActiveView(view);
          if (view === '3d-explorer') setHasVisited3D(true);
          setMobileSidebarOpen(false);
        }}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        studyArea={studyArea}
        rainData={activeRainData}
        geoBadge={geoBadge}
        backendStatus={backendStatus}
      />

      <div id="mainWrapper" className="lg:ml-64 min-h-screen flex flex-col flex-1">
        <Header
          activeView={activeView}
          studyArea={studyArea}
          weatherMode={weatherMode}
          isAlert={isAlert}
          isCritical={isCritical}
          isAnalyzing={isAnalyzing}
          onOpenMobileSidebar={() => setMobileSidebarOpen(true)}
          onOpenFeedModal={(tab) => setFeedModal({ open: true, tab })}
          onSwitchWeatherMode={handleSwitchWeatherMode}
          onReRunAnalysis={() =>
            studyArea &&
            runBackendAnalysis({
              id: studyArea.id,
              presetId: studyArea.presetId || undefined,
              name: studyArea.name,
              source: studyArea.source,
              geojson: studyArea.geojson,
            })
          }
          onGeocode={handleGeocode}
          onSelectNominatim={handleSelectNominatim}
          onSelectPreset={(presetId) => runBackendAnalysis({ presetId })}
          onSwitchView={(view) => {
            if (view === '3d-explorer') setHasVisited3D(true);
            setActiveView(view);
          }}
        />

        <WarningBanner
          isAlert={isAlert}
          isCritical={isCritical}
          studyArea={studyArea}
          rainData={activeRainData}
          computed={computed}
          onOpenReports={() => setActiveView('reports')}
        />

        {loadingMsg && (
          <div className="px-4 sm:px-6 lg:px-8 pt-3">
            <div className="rounded-xl bg-emerald-950 text-emerald-50 px-4 py-2.5 text-xs font-medium flex items-center gap-2.5 shadow-sm">
              <SpinnerGap size={16} className="animate-spin text-emerald-400 shrink-0" />
              <span>{loadingMsg}</span>
            </div>
          </div>
        )}

        <main
          className={`flex-1 space-y-6 ${
            activeView === '3d-explorer'
              ? 'px-2 sm:px-4 py-3'
              : 'px-4 sm:px-6 lg:px-8 py-6'
          }`}
        >
          <DashboardView
            visible={activeView === 'dashboard'}
            studyArea={studyArea}
            inventory={inventory}
            indiaBoundary={indiaBoundary}
            presets={presets}
            dynamicData={dynamicData}
            computed={computed}
            rainData={activeRainData}
            weatherMode={weatherMode}
            weights={weights}
            thresholds={thresholds}
            basemap={basemap}
            layers={layers}
            onSetBasemap={(b) => {
              setBasemap(b);
              notify(`Switched basemap to ${b.charAt(0).toUpperCase() + b.slice(1)}`, 'info');
            }}
            onToggleOverlay={(key, val) => setLayers((prev) => ({ ...prev, [key]: val }))}
            onSelectPreset={(presetId) => runBackendAnalysis({ presetId })}
            onRefreshDynamic={handleRefreshDynamic}
            onOpenExplorer={() => setActiveView('risk-map')}
          />

          <StudyAreaView
            visible={activeView === 'study-area'}
            studyArea={studyArea}
            presets={presets}
            savedStudyAreas={savedStudyAreas}
            onGeocode={handleGeocode}
            onSelectNominatim={handleSelectNominatim}
            onSelectPreset={(presetId) => runBackendAnalysis({ presetId })}
            onUploadGeoJson={handleUploadGeoJson}
            onAnalyzeCoords={(payload) => runBackendAnalysis(payload)}
            onActivateSavedArea={handleActivateSavedArea}
            onDeleteSavedArea={handleDeleteSavedArea}
            onStartDrawOnExplorer={() => {
              setActiveView('risk-map');
              setTimeout(() => handleToggleDrawMode(true), 200);
            }}
          />

          <RiskMapView
            visible={activeView === 'risk-map'}
            studyArea={studyArea}
            inventory={inventory}
            indiaBoundary={indiaBoundary}
            presets={presets}
            dynamicData={dynamicData}
            basemap={basemap}
            layers={layers}
            drawingActive={drawingActive}
            drawingVertices={drawingVertices}
            flyToId={flyToId}
            onSetBasemap={(b) => {
              setBasemap(b);
              notify(`Switched basemap to ${b.charAt(0).toUpperCase() + b.slice(1)}`, 'info');
            }}
            onToggleOverlay={(key, val) => setLayers((prev) => ({ ...prev, [key]: val }))}
            onOpen3D={() => {
              setHasVisited3D(true);
              setActiveView('3d-explorer');
            }}
            onChangeOpacity={(pct) => setLayers((prev) => ({ ...prev, zoneOpacity: pct / 100 }))}
            onToggleDrawMode={handleToggleDrawMode}
            onAddDrawVertex={(pt) => setDrawingVertices((prev) => [...prev, pt])}
            onFinishDraw={handleFinishDraw}
            onSelectPreset={(presetId) => runBackendAnalysis({ presetId })}
            onRefreshDynamic={handleRefreshDynamic}
            onNotify={notify}
          />

          {hasVisited3D && (
            <Explorer3DView
              visible={activeView === '3d-explorer'}
              studyArea={studyArea}
              presets={presets}
              savedStudyAreas={savedStudyAreas}
              indiaBoundary={indiaBoundary}
              dynamicData={dynamicData}
              ahpModelConfig={ahpModelConfig}
              onSelectStudyArea={handleSelectStudyArea}
              onSwitchTo2D={() => setActiveView('risk-map')}
              onRefreshDynamic={handleRefreshDynamic}
              onNotify={notify}
            />
          )}

          <AhpAnalysisView
            visible={activeView === 'ahp-analysis'}
            weights={weights}
            thresholds={thresholds}
            ahpModelConfig={ahpModelConfig}
            computed={computed}
            onSaveAhp={handleSaveAhp}
            onNotify={notify}
          />

          <AnalyticsView
            visible={activeView === 'analytics'}
            studyArea={studyArea}
            dynamicData={dynamicData}
            backtest={backtest}
            computed={computed}
            rainData={activeRainData}
            weatherMode={weatherMode}
            thresholds={thresholds}
          />

          <InventoryView
            visible={activeView === 'inventory'}
            studyArea={studyArea}
            inventory={inventory}
            onOpenAddModal={() => setObsModal({ open: true, item: null })}
            onOpenEditModal={(item) => setObsModal({ open: true, item })}
            onDeleteObservation={handleDeleteObservation}
            onLocatePoint={(id) => {
              setFlyToId(null);
              setActiveView('risk-map');
              setTimeout(() => setFlyToId(id), 80);
            }}
          />

          <ReportsView
            visible={activeView === 'reports'}
            studyArea={studyArea}
            inventory={inventory}
            computed={computed}
            rainData={activeRainData}
            weights={weights}
            snapshots={snapshots}
            alerts={alerts}
            alertEvents={alertEvents}
            onAckAlert={handleAckAlert}
            onNotify={notify}
          />
        </main>
      </div>

      <FeedModal
        open={feedModal.open}
        initialTab={feedModal.tab}
        presets={presets}
        onClose={() => setFeedModal({ open: false, tab: 'search' })}
        onGeocode={handleGeocode}
        onSelectNominatim={handleSelectNominatim}
        onSelectPreset={(presetId) => runBackendAnalysis({ presetId })}
        onUploadGeoJson={handleUploadGeoJson}
        onAnalyzeCoords={(payload) => runBackendAnalysis(payload)}
      />

      <ObservationModal
        open={obsModal.open}
        editItem={obsModal.item}
        studyArea={studyArea}
        onClose={() => setObsModal({ open: false, item: null })}
        onSubmit={handleSubmitObservation}
      />

      <ToastList toasts={toasts} />
    </div>
  );
}
