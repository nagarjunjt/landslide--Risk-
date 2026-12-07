import { useState } from 'react';
import { CloudArrowUp, Polygon, SpinnerGap, Trash } from '@phosphor-icons/react';

export default function StudyAreaView({
  visible,
  studyArea,
  presets = [],
  savedStudyAreas = [],
  onGeocode,
  onSelectNominatim,
  onSelectPreset,
  onUploadGeoJson,
  onAnalyzeCoords,
  onActivateSavedArea,
  onDeleteSavedArea,
  onStartDrawOnExplorer,
}) {
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [geoResp, setGeoResp] = useState(null);
  const [dragOver, setDragOver] = useState(false);

  const [coordName, setCoordName] = useState('');
  const [coordLat, setCoordLat] = useState('');
  const [coordLng, setCoordLng] = useState('');
  const [coordRadius, setCoordRadius] = useState('15');

  const handleSearch = async () => {
    const q = query.trim();
    if (!q) return;
    setSearching(true);
    try {
      const data = await onGeocode(q);
      setGeoResp(data);
    } catch (err) {
      setGeoResp({ error: err.message });
    } finally {
      setSearching(false);
    }
  };

  const handleCoordsSubmit = (e) => {
    e.preventDefault();
    const lat = parseFloat(coordLat);
    const lng = parseFloat(coordLng);
    const radiusKm = parseFloat(coordRadius);
    if (!Number.isFinite(lat) || !Number.isFinite(lng) || !Number.isFinite(radiusKm)) return;
    onAnalyzeCoords({
      name: `${coordName.trim() || 'Custom Buffer Area'} (${radiusKm} km)`,
      source: 'Coords & Radius',
      lat,
      lng,
      radiusKm,
    });
  };

  const b = studyArea?.bbox ?? { minLat: 0, maxLat: 0, minLng: 0, maxLng: 0 };
  const d = studyArea?.demStats ?? { minElev: 0, meanElev: 0, maxElev: 0, meanSlope: 0, maxSlope: 0 };
  const activeCount = (studyArea?.demGrid || []).filter((c) => c.inside).length;
  const totalCount = (studyArea?.demGrid || []).length;

  return (
    <section className={visible ? 'space-y-6' : 'hidden'}>
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Search, Presets, Upload & Buffer */}
        <div className="lg:col-span-7 space-y-6">
          <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 space-y-4">
            <div>
              <h2 className="text-base font-bold text-slate-900">1. Global Region Search (Nominatim API)</h2>
              <p className="text-xs text-slate-500">
                Search any district, taluk, hill station, or watershed worldwide. The backend fetches Copernicus 90m DEM &amp; Open-Meteo weather.
              </p>
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
                placeholder="e.g. Munnar, Wayanad, Nilgiris, Darjeeling, Shimla..."
                className="flex-1 rounded-xl border border-slate-200 px-4 py-2.5 text-sm focus:outline-none focus:border-emerald-500"
              />
              <button
                onClick={handleSearch}
                className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition shadow-sm cursor-pointer"
              >
                Search
              </button>
            </div>

            {searching && (
              <div className="p-3 text-xs text-slate-500 flex items-center gap-2">
                <SpinnerGap size={16} className="animate-spin text-emerald-600" />
                Searching OpenStreetMap Nominatim...
              </div>
            )}

            {!searching && geoResp && (
              <div className="rounded-2xl border border-slate-200 divide-y divide-slate-100 max-h-60 overflow-y-auto">
                {geoResp.error && <div className="p-4 text-xs text-amber-700 bg-amber-50">{geoResp.error}</div>}
                {geoResp.live && geoResp.results?.length > 0 && (
                  geoResp.results.map((item, idx) => {
                    const hasPoly =
                      item.geojson &&
                      (item.geojson.type === 'Polygon' || item.geojson.type === 'MultiPolygon');
                    return (
                      <button
                        key={idx}
                        onClick={() => onSelectNominatim(item)}
                        className="w-full text-left px-4 py-3 hover:bg-emerald-50/70 transition flex items-start justify-between gap-3 cursor-pointer"
                      >
                        <div className="min-w-0">
                          <div className="text-xs font-bold text-slate-900 truncate">
                            {item.name || item.display_name.split(',')[0]}
                          </div>
                          <div className="text-[11px] text-slate-500 truncate mt-0.5">{item.display_name}</div>
                        </div>
                        <span
                          className={`px-2 py-0.5 rounded-md text-[10px] font-bold shrink-0 ${
                            hasPoly ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-600'
                          }`}
                        >
                          {hasPoly ? 'GeoJSON Boundary' : 'BBox / Buffer'}
                        </span>
                      </button>
                    );
                  })
                )}
                {geoResp.live && (!geoResp.results || geoResp.results.length === 0) && (
                  <div className="p-4 text-xs text-slate-500">No matches found for &ldquo;{query}&rdquo;.</div>
                )}
                {!geoResp.live && geoResp.fallbackPresets?.length > 0 && (
                  geoResp.fallbackPresets.map((p) => (
                    <button
                      key={p.id}
                      onClick={() => onSelectPreset(p.id)}
                      className="w-full text-left px-4 py-3 hover:bg-emerald-50 flex items-center justify-between cursor-pointer"
                    >
                      <div>
                        <div className="text-xs font-bold text-slate-900">{p.name}</div>
                        <div className="text-[11px] text-slate-500">{p.region}</div>
                      </div>
                      <span className="px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                        Preset
                      </span>
                    </button>
                  ))
                )}
              </div>
            )}

            <div className="pt-2">
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2.5">
                Quick Landslide-Prone Study Presets (India)
              </div>
              <div className="flex flex-wrap gap-2">
                {presets.map((p) => (
                  <button
                    key={p.id}
                    onClick={() => onSelectPreset(p.id)}
                    className="px-3 py-1.5 rounded-xl border border-slate-200 hover:border-emerald-500 hover:bg-emerald-50 text-xs font-semibold text-slate-700 hover:text-emerald-800 transition flex items-center gap-1.5 cursor-pointer"
                  >
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                    {p.shortLabel}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* GeoJSON Upload & Coordinates */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 flex flex-col justify-between">
              <div>
                <h2 className="text-base font-bold text-slate-900">2. Upload Boundary GeoJSON</h2>
                <p className="text-xs text-slate-500 mt-0.5 mb-4">
                  Import QGIS-exported Polygon, MultiPolygon, or FeatureCollection (.geojson / .json).
                </p>
              </div>
              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOver(false);
                  if (e.dataTransfer.files?.length > 0) onUploadGeoJson(e.dataTransfer.files[0]);
                }}
                className={`border-2 border-dashed rounded-2xl p-6 text-center transition cursor-pointer block ${
                  dragOver
                    ? 'border-emerald-600 bg-emerald-100/60'
                    : 'border-emerald-300/80 bg-emerald-50/40 hover:bg-emerald-50'
                }`}
              >
                <input
                  type="file"
                  accept=".geojson,.json"
                  onChange={(e) => onUploadGeoJson(e.target.files?.[0])}
                  className="hidden"
                />
                <CloudArrowUp size={32} className="mx-auto text-emerald-600 mb-2" />
                <div className="text-xs font-bold text-slate-800">Drop GeoJSON file or click to browse</div>
                <div className="text-[11px] text-slate-500 mt-1">EPSG:4326 (WGS84)</div>
              </label>
            </div>

            <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6">
              <h2 className="text-base font-bold text-slate-900">3. Coordinates &amp; Buffer</h2>
              <p className="text-xs text-slate-500 mt-0.5 mb-4">
                Analyze a circular catchment around any coordinate pair.
              </p>
              <form onSubmit={handleCoordsSubmit} className="space-y-3">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">Area Label</label>
                  <input
                    type="text"
                    required
                    value={coordName}
                    onChange={(e) => setCoordName(e.target.value)}
                    placeholder="e.g. Shiradi Ghat NH-75"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">Lat (°N)</label>
                    <input
                      type="number"
                      step="0.0001"
                      required
                      value={coordLat}
                      onChange={(e) => setCoordLat(e.target.value)}
                      placeholder="12.825"
                      className="w-full rounded-xl border border-slate-200 px-2.5 py-2 text-xs focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">Lng (°E)</label>
                    <input
                      type="number"
                      step="0.0001"
                      required
                      value={coordLng}
                      onChange={(e) => setCoordLng(e.target.value)}
                      placeholder="75.605"
                      className="w-full rounded-xl border border-slate-200 px-2.5 py-2 text-xs focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">Radius (km)</label>
                    <input
                      type="number"
                      min="2"
                      max="60"
                      required
                      value={coordRadius}
                      onChange={(e) => setCoordRadius(e.target.value)}
                      className="w-full rounded-xl border border-slate-200 px-2.5 py-2 text-xs focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                </div>
                <button
                  type="submit"
                  className="w-full py-2.5 rounded-xl bg-[#0f1f1c] hover:bg-emerald-900 text-white text-xs font-bold transition cursor-pointer"
                >
                  Generate Buffer &amp; Run Analysis
                </button>
              </form>
            </div>
          </div>
        </div>

        {/* Right: Active Study Area Spatial Summary + Saved SQLite Study Areas */}
        <div className="lg:col-span-5 space-y-6">
          <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 space-y-5">
            <div className="flex items-start justify-between">
              <div>
                <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-600">
                  Active Workspace
                </span>
                <h2 className="text-lg font-extrabold text-slate-900 mt-0.5">
                  {studyArea?.name || 'Loading...'}
                </h2>
                <p className="text-xs text-slate-500">Source: {studyArea?.source || '—'}</p>
              </div>
              <button
                onClick={onStartDrawOnExplorer}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold transition cursor-pointer"
              >
                <Polygon size={15} weight="duotone" />
                <span>Draw on Map</span>
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-100">
                <div className="text-slate-400 font-semibold">Centroid</div>
                <div className="font-bold text-slate-800 mt-1">
                  {studyArea?.centroid ? `${studyArea.centroid[0].toFixed(4)}°N, ${studyArea.centroid[1].toFixed(4)}°E` : '—'}
                </div>
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-100">
                <div className="text-slate-400 font-semibold">Estimated Area</div>
                <div className="font-bold text-slate-800 mt-1">
                  {(studyArea?.areaKm2 ?? 0).toLocaleString()} km²
                </div>
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-100">
                <div className="text-slate-400 font-semibold">Bounding Box</div>
                <div className="font-mono text-[11px] font-semibold text-slate-700 mt-1">
                  {b.minLat.toFixed(3)}, {b.minLng.toFixed(3)} → {b.maxLat.toFixed(3)}, {b.maxLng.toFixed(3)}
                </div>
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-100">
                <div className="text-slate-400 font-semibold">DEM Elevation (Min/Avg/Max)</div>
                <div className="font-bold text-slate-800 mt-1">
                  {d.minElev.toLocaleString()} / {d.meanElev.toLocaleString()} / {d.maxElev.toLocaleString()} m
                </div>
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-100">
                <div className="text-slate-400 font-semibold">Mean / Max Slope</div>
                <div className="font-bold text-slate-800 mt-1">
                  {d.meanSlope}° / {d.maxSlope}°
                </div>
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-100">
                <div className="text-slate-400 font-semibold">Sampling Grid</div>
                <div className="font-bold text-slate-800 mt-1">
                  {activeCount} Active ({totalCount} Total Cells)
                </div>
              </div>
            </div>

            <div className="p-4 rounded-2xl bg-[#0f1f1c] text-white text-xs flex items-center justify-between">
              <div>
                <div className="text-emerald-300 font-bold">Terrain Elevation Source</div>
                <div className="text-slate-300 text-[11px] mt-0.5">
                  {studyArea?.demLive ? 'Copernicus 90m Live' : 'Synthetic Fallback'}
                </div>
              </div>
              <span className="px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 font-bold">
                SQLite Synced
              </span>
            </div>
          </div>

          <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm p-6 space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Saved SQLite Study Areas</h3>
                <p className="text-[11px] text-slate-500">Switch between previously analyzed watersheds instantly</p>
              </div>
              <span className="px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[11px] font-bold">
                {savedStudyAreas.length} saved
              </span>
            </div>

            <div className="divide-y divide-slate-100 max-h-60 overflow-y-auto rounded-2xl border border-slate-100">
              {savedStudyAreas.map((item) => {
                const isActive = item.id === studyArea?.id;
                return (
                  <div
                    key={item.id}
                    className={`px-4 py-3 flex items-center justify-between gap-3 text-xs ${
                      isActive ? 'bg-emerald-50/70' : 'bg-white hover:bg-slate-50'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="font-bold text-slate-900 truncate flex items-center gap-2">
                        <span>{item.name}</span>
                        {isActive && (
                          <span className="px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[9px] uppercase">
                            Active
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {item.source} · {item.areaKm2.toLocaleString()} km² · Max Slope {item.maxSlope}°
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {!isActive ? (
                        <>
                          <button
                            onClick={() => onActivateSavedArea(item.id)}
                            className="px-2.5 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-600 text-emerald-700 hover:text-white font-semibold transition cursor-pointer"
                          >
                            Load
                          </button>
                          <button
                            onClick={() => onDeleteSavedArea(item.id)}
                            className="px-2 py-1.5 rounded-lg bg-red-50 hover:bg-red-600 text-red-600 hover:text-white font-semibold transition cursor-pointer"
                            title="Delete saved area"
                          >
                            <Trash size={14} weight="bold" />
                          </button>
                        </>
                      ) : (
                        <span className="text-[11px] font-semibold text-emerald-700">Loaded</span>
                      )}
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
