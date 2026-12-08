import { DownloadSimple, Printer } from '@phosphor-icons/react';
import { isStaticMode } from '../api';
import { FACTOR_META, RISK_COLORS } from '../constants';
import { buildStaticExport } from '../staticFallback';

export default function ReportsView({
  visible,
  studyArea,
  inventory = [],
  computed,
  rainData,
  weights,
  snapshots = [],
  alerts = [],
  alertEvents = [],
  onAckAlert,
  onNotify,
}) {
  const dem = studyArea?.demStats ?? { minElev: 0, maxElev: 0, maxSlope: 0 };
  const classes = ['Very High', 'High', 'Moderate', 'Low', 'Very Low'];
  const totalCells = Math.max(1, (studyArea?.demGrid || []).filter((c) => c.inside).length);

  const triggerDownload = (fmt, label) => {
    if (!studyArea) return;
    if (isStaticMode()) {
      const file = buildStaticExport(fmt, studyArea, computed, rainData, weights, inventory);
      const blob = new Blob([file.content], { type: file.mime });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } else {
      window.location.href = `/api/export/${encodeURIComponent(studyArea.id)}/${fmt}`;
    }
    onNotify(`Downloading ${label}...`, 'success');
  };

  return (
    <section className={visible ? 'space-y-6' : 'hidden'}>
      <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 sm:p-8 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 pb-5">
          <div>
            <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-600">
              Full-Stack GIS Report &amp; Server Export
            </span>
            <h2 className="text-xl font-extrabold text-slate-900 mt-0.5">
              Landslide Susceptibility Assessment — {studyArea?.name || 'Study Area'}
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Generated {new Date().toLocaleString('en-IN')} · Powered by FastAPI + SQLite + Copernicus 90m DEM
            </p>
          </div>
          <div className="flex flex-wrap gap-2 no-print">
            <button
              onClick={() => triggerDownload('geojson', 'QGIS-ready GeoJSON')}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm cursor-pointer"
            >
              <DownloadSimple size={15} weight="bold" />
              <span>Export GeoJSON</span>
            </button>
            <button
              onClick={() => triggerDownload('csv', 'Landslide Inventory CSV')}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <DownloadSimple size={15} weight="bold" />
              <span>Inventory CSV</span>
            </button>
            <button
              onClick={() => triggerDownload('json', 'Full JSON Analysis Report')}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
            >
              <DownloadSimple size={15} weight="bold" />
              <span>JSON Report</span>
            </button>
            <button
              onClick={() => window.print()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#0f1f1c] hover:bg-emerald-900 text-white text-xs font-bold cursor-pointer"
            >
              <Printer size={15} weight="bold" />
              <span>Print / PDF</span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-4 text-xs">
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-100">
            <div className="text-slate-400 font-semibold">Study Region</div>
            <div className="font-bold text-slate-900 mt-1">
              {studyArea ? `${studyArea.name} (${studyArea.source})` : '—'}
            </div>
          </div>
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-100">
            <div className="text-slate-400 font-semibold">Centroid &amp; Area</div>
            <div className="font-bold text-slate-900 mt-1">
              {studyArea?.centroid
                ? `${studyArea.centroid[0].toFixed(4)}°N, ${studyArea.centroid[1].toFixed(4)}°E · ${studyArea.areaKm2.toLocaleString()} km²`
                : '—'}
            </div>
          </div>
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-100">
            <div className="text-slate-400 font-semibold">DEM Elevation &amp; Slope</div>
            <div className="font-bold text-slate-900 mt-1">
              {dem.minElev}–{dem.maxElev} m · Max Slope {dem.maxSlope}°
            </div>
          </div>
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-100">
            <div className="text-slate-400 font-semibold">24h Rain &amp; Risk Score</div>
            <div className="font-bold text-slate-900 mt-1">
              {rainData.current24h} mm / 24h · Score {(computed?.compositeScore ?? 0).toFixed(2)} ({computed?.overallRisk})
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-3">Susceptibility Zone Breakdown</h3>
            <div className="overflow-hidden rounded-2xl border border-slate-200">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase text-slate-500">
                  <tr>
                    <th className="py-2.5 px-3">Risk Class</th>
                    <th className="py-2.5 px-3">Grid Cells</th>
                    <th className="py-2.5 px-3">Est. Area</th>
                    <th className="py-2.5 px-3">Share</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {classes.map((cls) => {
                    const cnt = computed?.cellCountByClass?.[cls] || 0;
                    const area = computed?.areaByClass?.[cls] || 0;
                    const pct = ((cnt / totalCells) * 100).toFixed(1);
                    return (
                      <tr key={cls}>
                        <td className="py-2.5 px-3 font-semibold flex items-center gap-2">
                          <span
                            className="w-2.5 h-2.5 rounded-sm shrink-0"
                            style={{ backgroundColor: RISK_COLORS[cls] }}
                          />
                          {cls}
                        </td>
                        <td className="py-2.5 px-3 font-mono">{cnt}</td>
                        <td className="py-2.5 px-3 font-mono">{area.toLocaleString()} km²</td>
                        <td className="py-2.5 px-3 font-bold text-slate-700">{pct}%</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-3">Active AHP Weights</h3>
            <div className="overflow-hidden rounded-2xl border border-slate-200">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase text-slate-500">
                  <tr>
                    <th className="py-2.5 px-3">Conditioning Factor</th>
                    <th className="py-2.5 px-3">Weight</th>
                    <th className="py-2.5 px-3">Contribution</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {FACTOR_META.map((f) => {
                    const w = weights[f.key] ?? 0;
                    return (
                      <tr key={f.key}>
                        <td className="py-2.5 px-3 font-medium text-slate-700">{f.label}</td>
                        <td className="py-2.5 px-3 font-mono font-bold text-emerald-700">
                          {w.toFixed(2)}
                        </td>
                        <td className="py-2.5 px-3 font-semibold">{Math.round(w * 100)}%</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* SQLite Analysis Snapshots & Alert Logs */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 pt-2">
          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-3">Recent Analysis Snapshots (SQLite)</h3>
            <div className="overflow-hidden rounded-2xl border border-slate-200 max-h-64 overflow-y-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase text-slate-500">
                  <tr>
                    <th className="py-2 px-3">Area</th>
                    <th className="py-2 px-3">Rain</th>
                    <th className="py-2 px-3">Score</th>
                    <th className="py-2 px-3">Risk</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {snapshots.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="py-4 px-3 text-center text-slate-400">
                        No analysis snapshots yet.
                      </td>
                    </tr>
                  ) : (
                    snapshots.map((s) => (
                      <tr key={s.id}>
                        <td className="py-2 px-3 font-semibold text-slate-800">
                          {s.studyAreaName}
                          <div className="text-[10px] font-normal text-slate-400">{s.createdAt}</div>
                        </td>
                        <td className="py-2 px-3 font-mono">{s.rain24h} mm</td>
                        <td className="py-2 px-3 font-mono font-bold">
                          {Number(s.compositeScore).toFixed(2)}
                        </td>
                        <td className="py-2 px-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              s.overallRisk === 'CRITICAL'
                                ? 'bg-red-100 text-red-700'
                                : s.overallRisk === 'HIGH'
                                ? 'bg-orange-100 text-orange-700'
                                : 'bg-emerald-100 text-emerald-700'
                            }`}
                          >
                            {s.overallRisk}
                          </span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-3">
              Dynamic Alert Lifecycle Events (Application-Level)
            </h3>
            <div className="overflow-hidden rounded-2xl border border-slate-200 max-h-64 overflow-y-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase text-slate-500">
                  <tr>
                    <th className="py-2 px-3">Region &amp; Triggering Factors</th>
                    <th className="py-2 px-3">State</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {alertEvents.length === 0 && alerts.length === 0 ? (
                    <tr>
                      <td colSpan={2} className="py-4 px-3 text-center text-slate-400">
                        No alerts triggered.
                      </td>
                    </tr>
                  ) : (
                    (alertEvents.length > 0 ? alertEvents : alerts).map((a) => {
                      const stateLabel = a.state || a.severity || 'Watch';
                      const tf = a.triggerFactors || {};
                      return (
                        <tr key={a.id}>
                          <td className="py-2 px-3 text-slate-700">
                            <span className="font-bold text-slate-900">{a.studyAreaName}</span>{' '}
                            <span className="text-[10px] font-mono text-slate-500">
                              ({a.horizonHours > 0 ? `+${a.horizonHours}h Forecast` : 'Current'})
                            </span>
                            <div className="text-[11px] text-slate-500 mt-0.5">
                              {a.message ||
                                `Hazard ${Number(a.hazardScore ?? 0).toFixed(2)} · 24h Rain ${a.rain24hMm ?? '—'} mm · Conf ${Math.round((a.dataConfidence ?? 0.5) * 100)}% · v${a.modelVersion || '1.0.0'}`}
                            </div>
                            {tf.sourceTimestampUtc && (
                              <div className="text-[10px] text-slate-400">Source: {tf.sourceTimestampUtc}</div>
                            )}
                          </td>
                          <td className="py-2 px-3 whitespace-nowrap">
                            <div className="flex flex-col items-end gap-1">
                              <span
                                className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                  stateLabel === 'Critical' || stateLabel === 'CRITICAL'
                                    ? 'bg-red-100 text-red-700'
                                    : stateLabel === 'Warning' || stateLabel === 'HIGH'
                                    ? 'bg-orange-100 text-orange-700'
                                    : stateLabel === 'Resolved'
                                    ? 'bg-emerald-100 text-emerald-700'
                                    : 'bg-amber-100 text-amber-800'
                                }`}
                              >
                                {stateLabel}
                              </span>
                              {!a.acknowledged && (
                                <button
                                  onClick={() => onAckAlert(a.id)}
                                  className="px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-700 text-slate-700 hover:text-white text-[10px] font-bold transition cursor-pointer"
                                >
                                  Ack
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
