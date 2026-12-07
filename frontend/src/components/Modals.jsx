import { useEffect, useState } from 'react';
import { CloudArrowUp, SpinnerGap, X } from '@phosphor-icons/react';

export function FeedModal({
  open,
  initialTab = 'search',
  presets = [],
  onClose,
  onGeocode,
  onSelectNominatim,
  onSelectPreset,
  onUploadGeoJson,
  onAnalyzeCoords,
}) {
  const [tab, setTab] = useState(initialTab);
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [geoResp, setGeoResp] = useState(null);
  const [dragOver, setDragOver] = useState(false);

  const [coordName, setCoordName] = useState('');
  const [coordLat, setCoordLat] = useState('');
  const [coordLng, setCoordLng] = useState('');
  const [coordRadius, setCoordRadius] = useState('15');

  useEffect(() => {
    if (open) setTab(initialTab);
  }, [open, initialTab]);

  if (!open) return null;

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

  const handleFile = (file) => {
    if (!file) return;
    onUploadGeoJson(file);
    onClose();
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
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white rounded-3xl shadow-2xl border border-slate-200 max-w-2xl w-full overflow-hidden">
        <div className="px-6 py-4 bg-[#0f1f1c] text-white flex items-center justify-between">
          <div>
            <h3 className="text-base font-bold">Select or Import Study Area</h3>
            <p className="text-[11px] text-emerald-300/80">
              Processed on Python backend with Copernicus 90m DEM &amp; Open-Meteo APIs
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 cursor-pointer">
            <X size={20} weight="bold" />
          </button>
        </div>

        <div className="px-6 pt-3 border-b border-slate-100 flex gap-2 text-xs font-bold">
          {[
            { id: 'search', label: 'Search Place' },
            { id: 'upload', label: 'Upload GeoJSON' },
            { id: 'coords', label: 'Coords & Radius' },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`px-3 py-2 rounded-t-xl border-b-2 transition cursor-pointer ${
                tab === t.id
                  ? 'border-emerald-600 text-emerald-700 bg-emerald-50/50'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="p-6 space-y-4">
          {tab === 'search' && (
            <div className="space-y-4">
              <div className="flex gap-2">
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
                  placeholder="Type any place (e.g. Munnar, Darjeeling, Shimla, Wayanad)..."
                  className="flex-1 rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm focus:outline-none focus:border-emerald-500"
                />
                <button
                  onClick={handleSearch}
                  className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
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
                <div className="rounded-xl border border-slate-200 max-h-48 overflow-y-auto divide-y divide-slate-100">
                  {geoResp.error && <div className="p-3 text-xs text-amber-700 bg-amber-50">{geoResp.error}</div>}
                  {geoResp.live && geoResp.results?.length > 0 && (
                    geoResp.results.map((item, idx) => (
                      <button
                        key={idx}
                        onClick={() => {
                          onClose();
                          onSelectNominatim(item);
                        }}
                        className="w-full text-left px-4 py-2.5 hover:bg-emerald-50/70 flex items-center justify-between gap-2 cursor-pointer"
                      >
                        <div className="min-w-0">
                          <div className="text-xs font-bold text-slate-900 truncate">
                            {item.name || item.display_name.split(',')[0]}
                          </div>
                          <div className="text-[11px] text-slate-500 truncate">{item.display_name}</div>
                        </div>
                        <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[10px] font-bold shrink-0">
                          Analyze
                        </span>
                      </button>
                    ))
                  )}
                  {geoResp.live && (!geoResp.results || geoResp.results.length === 0) && (
                    <div className="p-3 text-xs text-slate-500">No matches found for &ldquo;{query}&rdquo;.</div>
                  )}
                  {!geoResp.live && geoResp.fallbackPresets?.length > 0 && (
                    geoResp.fallbackPresets.map((p) => (
                      <button
                        key={p.id}
                        onClick={() => {
                          onClose();
                          onSelectPreset(p.id);
                        }}
                        className="w-full text-left px-4 py-2.5 hover:bg-emerald-50 flex items-center justify-between cursor-pointer"
                      >
                        <span className="text-xs font-bold text-slate-900">{p.name}</span>
                        <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[10px] font-bold">Preset</span>
                      </button>
                    ))
                  )}
                </div>
              )}

              <div>
                <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400 mb-2">
                  Quick Landslide-Prone Presets
                </div>
                <div className="flex flex-wrap gap-2">
                  {presets.map((p) => (
                    <button
                      key={p.id}
                      onClick={() => {
                        onClose();
                        onSelectPreset(p.id);
                      }}
                      className="px-3 py-1.5 rounded-xl border border-slate-200 hover:border-emerald-500 hover:bg-emerald-50 text-xs font-semibold text-slate-700 hover:text-emerald-800 transition flex items-center gap-1.5 cursor-pointer"
                    >
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                      {p.shortLabel}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {tab === 'upload' && (
            <label
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                if (e.dataTransfer.files?.length > 0) handleFile(e.dataTransfer.files[0]);
              }}
              className={`border-2 border-dashed rounded-2xl p-8 text-center transition cursor-pointer block ${
                dragOver
                  ? 'border-emerald-600 bg-emerald-100/60'
                  : 'border-emerald-300 bg-emerald-50/40 hover:bg-emerald-50'
              }`}
            >
              <input
                type="file"
                accept=".geojson,.json"
                onChange={(e) => handleFile(e.target.files?.[0])}
                className="hidden"
              />
              <CloudArrowUp size={36} className="mx-auto text-emerald-600 mb-2" />
              <div className="text-sm font-bold text-slate-800">Drop or click to upload GeoJSON</div>
              <div className="text-xs text-slate-500 mt-1">
                Supports QGIS Polygon, MultiPolygon, or FeatureCollection
              </div>
            </label>
          )}

          {tab === 'coords' && (
            <form onSubmit={handleCoordsSubmit} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Region Name</label>
                <input
                  type="text"
                  required
                  value={coordName}
                  onChange={(e) => setCoordName(e.target.value)}
                  placeholder="e.g. Shiradi Ghat NH-75"
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Lat (°N)</label>
                  <input
                    type="number"
                    step="0.0001"
                    required
                    value={coordLat}
                    onChange={(e) => setCoordLat(e.target.value)}
                    placeholder="12.825"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Lng (°E)</label>
                  <input
                    type="number"
                    step="0.0001"
                    required
                    value={coordLng}
                    onChange={(e) => setCoordLng(e.target.value)}
                    placeholder="75.605"
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Radius (km)</label>
                  <input
                    type="number"
                    min="2"
                    max="60"
                    required
                    value={coordRadius}
                    onChange={(e) => setCoordRadius(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
                  />
                </div>
              </div>
              <button
                type="submit"
                className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                Generate Buffer &amp; Analyze in Backend
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}

export function ObservationModal({ open, editItem, studyArea, onClose, onSubmit }) {
  const [name, setName] = useState('');
  const [region, setRegion] = useState('Field Survey');
  const [lat, setLat] = useState('');
  const [lng, setLng] = useState('');
  const [slope, setSlope] = useState('34');
  const [rain, setRain] = useState('92');
  const [severity, setSeverity] = useState('High');

  useEffect(() => {
    if (!open) return;
    if (editItem) {
      setName(editItem.name || '');
      setRegion(editItem.region || 'Field Survey');
      setLat(Number(editItem.lat).toFixed(4));
      setLng(Number(editItem.lng).toFixed(4));
      setSlope(String(editItem.slope ?? 34));
      setRain(String(editItem.rain ?? 92));
      setSeverity(editItem.severity || 'High');
    } else {
      setName('');
      setRegion('Field Survey');
      setLat(studyArea?.centroid?.[0]?.toFixed(4) || '12.3550');
      setLng(studyArea?.centroid?.[1]?.toFixed(4) || '75.7350');
      setSlope('34');
      setRain('92');
      setSeverity('High');
    }
  }, [open, editItem, studyArea]);

  if (!open) return null;

  const handleSubmit = (e) => {
    e.preventDefault();
    onSubmit(
      {
        name: name.trim(),
        region: region.trim() || 'Field Survey',
        lat: parseFloat(lat),
        lng: parseFloat(lng),
        slope: parseFloat(slope),
        rain: parseFloat(rain),
        severity,
      },
      editItem?.id || null
    );
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white rounded-3xl shadow-2xl border border-slate-200 max-w-md w-full overflow-hidden">
        <div className="px-6 py-4 bg-[#0f1f1c] text-white flex items-center justify-between">
          <h3 className="text-base font-bold">
            {editItem ? 'Edit Field Landslide Observation' : 'Add Field Landslide Observation'}
          </h3>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 cursor-pointer">
            <X size={20} weight="bold" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Location / Slope Name</label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Ghat Km-19 Tension Crack"
              className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:outline-none focus:border-emerald-500"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Sub-Region / Taluk</label>
              <input
                type="text"
                required
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Severity</label>
              <select
                value={severity}
                onChange={(e) => setSeverity(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
              >
                <option value="Very High">Very High</option>
                <option value="High">High</option>
                <option value="Moderate">Moderate</option>
                <option value="Low">Low</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Latitude</label>
              <input
                type="number"
                step="0.0001"
                required
                value={lat}
                onChange={(e) => setLat(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Longitude</label>
              <input
                type="number"
                step="0.0001"
                required
                value={lng}
                onChange={(e) => setLng(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Observed Slope (°)</label>
              <input
                type="number"
                step="0.1"
                min="0"
                max="90"
                required
                value={slope}
                onChange={(e) => setSlope(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Trigger Rain (mm)</label>
              <input
                type="number"
                step="0.1"
                min="0"
                required
                value={rain}
                onChange={(e) => setRain(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
              />
            </div>
          </div>
          <div className="pt-2 flex justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm cursor-pointer"
            >
              {editItem ? 'Save Changes' : 'Add & Plot Marker'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
