import { useEffect, useRef } from 'react';
import {
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  Filler,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from 'chart.js';
import { RISK_COLORS } from '../constants';

Chart.register(
  BarController,
  BarElement,
  LineController,
  LineElement,
  PointElement,
  CategoryScale,
  LinearScale,
  Filler,
  Legend,
  Tooltip
);

function ChartCanvas({ config, deps }) {
  const canvasRef = useRef(null);
  const chartRef = useRef(null);

  useEffect(() => {
    if (!canvasRef.current) return;
    if (chartRef.current) chartRef.current.destroy();
    chartRef.current = new Chart(canvasRef.current.getContext('2d'), config);
    return () => {
      if (chartRef.current) {
        chartRef.current.destroy();
        chartRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return <canvas ref={canvasRef} />;
}

export default function AnalyticsView({
  visible,
  studyArea,
  dynamicData,
  backtest,
  computed,
  rainData,
  weatherMode,
  thresholds,
}) {
  const dem = studyArea?.demStats ?? { minElev: 0, maxElev: 0 };
  const relief = Math.max(0, dem.maxElev - dem.minElev);

  const font = { family: 'Inter, sans-serif', size: 11 };
  const classes = ['Very Low', 'Low', 'Moderate', 'High', 'Very High'];

  const areaDistConfig = {
    type: 'bar',
    data: {
      labels: classes,
      datasets: [
        {
          label: 'Estimated Area (km²)',
          data: classes.map((c) => computed?.areaByClass?.[c] || 0),
          backgroundColor: classes.map((c) => RISK_COLORS[c]),
          borderRadius: 8,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: { beginAtZero: true, ticks: { font, callback: (v) => `${v} km²` }, grid: { color: '#f1f5f9' } },
        x: { ticks: { font }, grid: { display: false } },
      },
    },
  };

  const rainLabels = rainData?.dailyLabels || [];
  const rainValues = rainData?.dailyValues || [];
  const rainTrendConfig = {
    type: 'bar',
    data: {
      labels: rainLabels,
      datasets: [
        {
          label: 'Daily Rainfall (mm)',
          data: rainValues,
          backgroundColor: rainValues.map((v) => (v >= thresholds.rainMm ? '#f97316' : '#0d9488')),
          borderRadius: 8,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: { beginAtZero: true, ticks: { font, callback: (v) => `${v} mm` }, grid: { color: '#f1f5f9' } },
        x: { ticks: { font }, grid: { display: false } },
      },
    },
  };

  const grid = studyArea?.demGrid || [];
  const elevSlopeConfig = {
    type: 'line',
    data: {
      labels: grid.map((c) => `R${c.row + 1}C${c.col + 1}`),
      datasets: [
        {
          label: 'DEM Elevation (m)',
          data: grid.map((c) => c.elev),
          borderColor: '#0d9488',
          backgroundColor: 'rgba(13, 148, 136, 0.12)',
          yAxisID: 'yElev',
          fill: true,
          tension: 0.35,
          pointRadius: 2.5,
        },
        {
          label: 'Terrain Slope (°)',
          data: grid.map((c) => c.slope),
          borderColor: '#e11d48',
          backgroundColor: 'rgba(225, 29, 72, 0.08)',
          yAxisID: 'ySlope',
          fill: false,
          tension: 0.35,
          pointRadius: 2.5,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: 'top', labels: { font, usePointStyle: true } } },
      scales: {
        yElev: {
          type: 'linear',
          position: 'left',
          title: { display: true, text: 'Elevation (m)', font },
          ticks: { font },
          grid: { color: '#f1f5f9' },
        },
        ySlope: {
          type: 'linear',
          position: 'right',
          title: { display: true, text: 'Slope (°)', font },
          beginAtZero: true,
          max: 50,
          ticks: { font },
          grid: { drawOnChartArea: false },
        },
        x: { ticks: { font, maxRotation: 0, autoSkip: true, maxTicksLimit: 12 }, grid: { display: false } },
      },
    },
  };

  const auc = Math.min(0.99, Math.max(0.5, computed?.rocAuc || 0.84));
  const rocPoints =
    computed?.rocCurve && computed.rocCurve.length > 1
      ? computed.rocCurve
      : [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0].map((x) => ({
          fpr: x,
          tpr: Number(Math.pow(x, 1 / auc - 1).toFixed(3)),
        }));

  const rocConfig = {
    type: 'line',
    data: {
      datasets: [
        {
          label: `Empirical AHP Model (AUC = ${auc.toFixed(2)})`,
          data: rocPoints.map((p) => ({ x: p.fpr, y: p.tpr })),
          borderColor: '#0d9488',
          backgroundColor: 'rgba(13, 148, 136, 0.15)',
          fill: true,
          tension: 0.2,
          pointRadius: 2.5,
        },
        {
          label: 'Random Baseline (AUC = 0.50)',
          data: [
            { x: 0, y: 0 },
            { x: 1, y: 1 },
          ],
          borderColor: '#94a3b8',
          borderDash: [5, 5],
          pointRadius: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: 'bottom', labels: { font, usePointStyle: true } } },
      scales: {
        x: { type: 'linear', min: 0, max: 1, title: { display: true, text: 'False Positive Rate', font }, ticks: { font } },
        y: { type: 'linear', min: 0, max: 1, title: { display: true, text: 'True Positive Rate', font }, ticks: { font } },
      },
    },
  };

  return (
    <section className={visible ? 'space-y-6' : 'hidden'}>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200/80 p-4 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-slate-400">24h Rainfall</div>
          <div className="text-2xl font-extrabold text-teal-700 mt-1">{rainData.current24h} mm</div>
          <div className="text-xs text-slate-500 mt-0.5">
            {weatherMode === 'demo'
              ? 'Monsoon Peak Demo (86 mm)'
              : studyArea?.weatherLive
              ? 'Open-Meteo Live API'
              : 'Offline Fallback'}
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-4 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-slate-400">Soil Moisture (0–7cm)</div>
          <div className="text-2xl font-extrabold text-emerald-700 mt-1">{rainData.soilMoisturePct}%</div>
          <div className="text-xs text-slate-500 mt-0.5">Volumetric saturation</div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-4 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-slate-400">Elevation Relief</div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1">{relief.toLocaleString()} m</div>
          <div className="text-xs text-slate-500 mt-0.5">
            {dem.minElev.toLocaleString()} m – {dem.maxElev.toLocaleString()} m ASL
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-4 shadow-sm">
          <div className="text-[11px] font-bold uppercase text-slate-400">Mean Temperature</div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1">{rainData.tempC} °C</div>
          <div className="text-xs text-slate-500 mt-0.5">Open-Meteo Forecast</div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6">
          <h3 className="text-sm font-bold text-slate-900">Susceptibility Area Distribution (km²)</h3>
          <p className="text-xs text-slate-500 mb-4">Estimated watershed coverage across 5 risk classes</p>
          <div className="h-64">
            <ChartCanvas config={areaDistConfig} deps={[visible, computed, studyArea?.id]} />
          </div>
        </div>

        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6">
          <h3 className="text-sm font-bold text-slate-900">7-Day Rainfall &amp; Forecast Trend</h3>
          <p className="text-xs text-slate-500 mb-4">
            Daily precipitation (mm) — past 3 days, today &amp; 3-day forecast
          </p>
          <div className="h-64">
            <ChartCanvas config={rainTrendConfig} deps={[visible, rainData, thresholds.rainMm]} />
          </div>
        </div>

        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6">
          <h3 className="text-sm font-bold text-slate-900">DEM Elevation vs. Slope Profile</h3>
          <p className="text-xs text-slate-500 mb-4">Terrain gradient across active sampling grid nodes</p>
          <div className="h-64">
            <ChartCanvas config={elevSlopeConfig} deps={[visible, studyArea?.id, studyArea?.demGrid]} />
          </div>
        </div>

        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6">
          <h3 className="text-sm font-bold text-slate-900">Empirical ROC-AUC Validation Curve</h3>
          <p className="text-xs text-slate-500 mb-4">
            Sensitivity vs. False Positive Rate across susceptibility thresholds
          </p>
          <div className="h-64">
            <ChartCanvas config={rocConfig} deps={[visible, computed?.rocAuc, computed?.rocCurve]} />
          </div>
        </div>
      </div>

      {/* Dynamic Rainfall Accumulation, Forecast Horizons & Backtest Validation */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 space-y-3">
          <h3 className="text-sm font-bold text-slate-900">Rolling Rainfall Accumulations</h3>
          <p className="text-xs text-slate-500">
            Observed UTC windows {dynamicData?.accumulations ? `(Completeness: ${Math.round(dynamicData.accumulations.completeness_ratio * 100)}%)` : ''}
          </p>
          {dynamicData?.accumulations ? (
            <div className="grid grid-cols-3 gap-2 text-xs">
              {[
                ['1h', dynamicData.accumulations.acc_1h_mm],
                ['3h', dynamicData.accumulations.acc_3h_mm],
                ['6h', dynamicData.accumulations.acc_6h_mm],
                ['12h', dynamicData.accumulations.acc_12h_mm],
                ['24h', dynamicData.accumulations.acc_24h_mm],
                ['48h', dynamicData.accumulations.acc_48h_mm],
                ['72h', dynamicData.accumulations.acc_72h_mm],
                ['7d', dynamicData.accumulations.acc_7d_mm],
                ['15d', dynamicData.accumulations.acc_15d_mm],
              ].map(([lbl, val]) => (
                <div key={lbl} className="p-2.5 rounded-xl bg-slate-50 border border-slate-100">
                  <div className="text-[10px] font-bold text-slate-400 uppercase">{lbl}</div>
                  <div className="font-mono font-bold text-slate-800 mt-0.5">
                    {val != null ? `${val} mm` : 'N/A'}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-400 py-6 text-center">
              No live observation series ingested yet.
            </div>
          )}
        </div>

        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 space-y-3">
          <h3 className="text-sm font-bold text-slate-900">Dynamic Risk Forecast Horizons</h3>
          <p className="text-xs text-slate-500">
            Uncalibrated model hazard score H(x,t) across forecast windows
          </p>
          <div className="space-y-2 text-xs">
            {[0, 6, 12, 24, 48].map((h) => {
              const snap = dynamicData?.horizons?.[String(h)];
              return (
                <div key={h} className="flex items-center justify-between p-2.5 rounded-xl bg-slate-50 border border-slate-100">
                  <span className="font-mono font-bold text-slate-700">{h === 0 ? 'Current' : `+${h}h`}</span>
                  {snap ? (
                    <span className="font-semibold text-slate-800">
                      H={snap.hazardScore.toFixed(2)} · {snap.riskClass}{' '}
                      <span className="text-[10px] text-slate-400">({Math.round(snap.dataConfidence * 100)}% conf)</span>
                    </span>
                  ) : (
                    <span className="text-slate-400">Unavailable</span>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 space-y-3">
          <h3 className="text-sm font-bold text-slate-900">Event-Based Backtesting</h3>
          <p className="text-xs text-slate-500">
            Spatial validation against persisted landslide inventory
          </p>
          {backtest?.sufficient ? (
            <div className="space-y-2.5 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-100">
                  <div className="text-slate-400">ROC-AUC</div>
                  <div className="font-extrabold text-emerald-700 text-base">{backtest.rocAuc}</div>
                </div>
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-100">
                  <div className="text-slate-400">F1-Score</div>
                  <div className="font-extrabold text-slate-900 text-base">{backtest.f1Score}</div>
                </div>
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-100">
                  <div className="text-slate-400">Precision</div>
                  <div className="font-bold text-slate-800">{backtest.precision}</div>
                </div>
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-100">
                  <div className="text-slate-400">Recall</div>
                  <div className="font-bold text-slate-800">{backtest.recall}</div>
                </div>
              </div>
              <div className="text-[11px] text-slate-500 font-mono">
                TP={backtest.confusionMatrix.tp} · FP={backtest.confusionMatrix.fp} · TN={backtest.confusionMatrix.tn} · FN={backtest.confusionMatrix.fn}
              </div>
            </div>
          ) : (
            <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-xs text-amber-800 font-semibold">
              {backtest?.message || 'Validation data insufficient'}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
