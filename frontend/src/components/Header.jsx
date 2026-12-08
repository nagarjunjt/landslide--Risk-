import { useEffect, useRef, useState } from 'react';
import {
  ArrowsClockwise,
  List,
  MagnifyingGlass,
  MapPin,
  Plus,
  SpinnerGap,
} from '@phosphor-icons/react';
import { PAGE_META } from '../constants';

export default function Header({
  activeView,
  studyArea,
  weatherMode,
  isAlert,
  isCritical,
  isAnalyzing,
  onOpenMobileSidebar,
  onOpenFeedModal,
  onSwitchWeatherMode,
  onReRunAnalysis,
  onGeocode,
  onSelectNominatim,
  onSelectPreset,
  onSwitchView,
}) {
  const meta = PAGE_META[activeView] || PAGE_META.dashboard;
  const [query, setQuery] = useState('');
  const [dropOpen, setDropOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [geoResp, setGeoResp] = useState(null);
  const searchWrapRef = useRef(null);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (searchWrapRef.current && !searchWrapRef.current.contains(e.target)) {
        setDropOpen(false);
      }
    };
    document.addEventListener('click', handleClickOutside);
    return () => document.removeEventListener('click', handleClickOutside);
  }, []);

  const handleSearch = async () => {
    const q = query.trim();
    if (!q) return;
    setDropOpen(true);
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

  return (
    <header
      id="topHeader"
      className="sticky top-0 z-30 bg-white/90 backdrop-blur-md border-b border-slate-200/80 px-4 sm:px-6 lg:px-8 py-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Left: Hamburger + Title */}
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={onOpenMobileSidebar}
            className="lg:hidden p-2 rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-100"
            aria-label="Open menu"
          >
            <List size={20} weight="bold" />
          </button>
          <div className="min-w-0">
            <h1 className="text-lg sm:text-xl font-extrabold tracking-tight text-slate-900 truncate">
              {meta.title}
            </h1>
            <p className="text-xs text-slate-500 truncate">{meta.subtitle}</p>
          </div>
        </div>

        {/* Center/Right: Quick Mode Switch + Search + Study Area + Mode + Run */}
        <div className="flex flex-wrap items-center gap-2">
          {onSwitchView && (
            <div className="hidden sm:flex items-center bg-slate-100 p-0.5 rounded-xl border border-slate-200">
              {[
                ['3d-explorer', '3D Terrain'],
                ['risk-map', '2D Risk'],
                ['dashboard', 'Dynamic'],
              ].map(([vid, vlabel]) => (
                <button
                  key={vid}
                  onClick={() => onSwitchView(vid)}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-bold transition-all cursor-pointer ${
                    activeView === vid
                      ? 'bg-[#0f1f1c] text-emerald-300 shadow-sm'
                      : 'text-slate-600 hover:bg-slate-200/60'
                  }`}
                >
                  {vlabel}
                </button>
              ))}
            </div>
          )}

          <div ref={searchWrapRef} className="relative hidden md:block w-64">
            <div className="flex items-center bg-slate-50 border border-slate-200 rounded-xl px-3 py-1.5 focus-within:border-emerald-500 focus-within:bg-white transition">
              <MagnifyingGlass size={15} className="text-slate-400 mr-2 shrink-0" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleSearch();
                  }
                }}
                placeholder="Search any city or hill region..."
                className="w-full bg-transparent text-xs font-medium text-slate-800 placeholder-slate-400 focus:outline-none"
              />
              <button
                onClick={handleSearch}
                className="ml-1.5 px-2 py-0.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold transition cursor-pointer"
              >
                Go
              </button>
            </div>

            {dropOpen && (
              <div className="absolute left-0 right-0 mt-1.5 bg-white rounded-2xl border border-slate-200 shadow-xl z-50 max-h-72 overflow-y-auto divide-y divide-slate-100">
                {searching && (
                  <div className="p-4 text-xs text-slate-500 flex items-center gap-2">
                    <SpinnerGap size={16} className="animate-spin text-emerald-600" />
                    Searching OpenStreetMap Nominatim...
                  </div>
                )}
                {!searching && geoResp?.error && (
                  <div className="p-4 text-xs text-amber-700 bg-amber-50">
                    Geocoder error: {geoResp.error}
                  </div>
                )}
                {!searching && geoResp?.live && geoResp.results?.length > 0 && (
                  geoResp.results.map((item, idx) => {
                    const hasPoly =
                      item.geojson &&
                      (item.geojson.type === 'Polygon' || item.geojson.type === 'MultiPolygon');
                    const shortTitle = item.name || item.display_name.split(',')[0];
                    return (
                      <button
                        key={`${item.place_id || idx}`}
                        onClick={() => {
                          setDropOpen(false);
                          onSelectNominatim(item);
                        }}
                        className="w-full text-left px-4 py-3 hover:bg-emerald-50/70 transition flex items-start justify-between gap-3 cursor-pointer"
                      >
                        <div className="min-w-0">
                          <div className="text-xs font-bold text-slate-900 truncate">{shortTitle}</div>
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
                {!searching && geoResp?.live && (!geoResp.results || geoResp.results.length === 0) && (
                  <div className="p-4 text-xs text-slate-500">
                    No matches found for &ldquo;{query}&rdquo;. Try adding a state or country.
                  </div>
                )}
                {!searching && geoResp && !geoResp.live && geoResp.fallbackPresets?.length > 0 && (
                  <>
                    <div className="px-4 py-2 bg-amber-50 text-[11px] text-amber-800 font-semibold">
                      Nominatim offline — matching built-in presets:
                    </div>
                    {geoResp.fallbackPresets.map((p) => (
                      <button
                        key={p.id}
                        onClick={() => {
                          setDropOpen(false);
                          onSelectPreset(p.id);
                        }}
                        className="w-full text-left px-4 py-3 hover:bg-emerald-50 transition flex items-center justify-between cursor-pointer"
                      >
                        <div>
                          <div className="text-xs font-bold text-slate-900">{p.name}</div>
                          <div className="text-[11px] text-slate-500">{p.region}</div>
                        </div>
                        <span className="px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                          Preset
                        </span>
                      </button>
                    ))}
                  </>
                )}
                {!searching && geoResp && !geoResp.live && (!geoResp.fallbackPresets || geoResp.fallbackPresets.length === 0) && !geoResp.error && (
                  <div className="p-4 text-xs text-amber-700 bg-amber-50">
                    Nominatim service unavailable. Select a Quick Preset or enter Coordinates &amp; Radius.
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Active Study Area Chip */}
          <button
            onClick={() => onOpenFeedModal('search')}
            className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 border border-emerald-200/80 text-xs font-semibold text-emerald-900 transition cursor-pointer"
          >
            <MapPin size={14} weight="fill" className="text-emerald-600 shrink-0" />
            <span className="max-w-[130px] truncate">{studyArea?.name || 'Loading...'}</span>
            <span className="px-1.5 py-0.5 rounded bg-white text-[10px] font-bold text-emerald-700 border border-emerald-200">
              {studyArea?.source || 'Preset'}
            </span>
          </button>

          {/* Feed / Upload Modal Trigger */}
          <button
            onClick={() => onOpenFeedModal('upload')}
            className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 transition cursor-pointer"
            title="Upload GeoJSON or Enter Coordinates"
          >
            <Plus size={14} weight="bold" />
            <span>Custom Area</span>
          </button>

          {/* Live / Demo Mode Switch */}
          <div className="flex items-center bg-slate-100 p-0.5 rounded-xl border border-slate-200">
            <button
              onClick={() => onSwitchWeatherMode('live')}
              className={`px-2.5 py-1 rounded-lg text-[11px] font-bold transition-all flex items-center gap-1.5 cursor-pointer ${
                weatherMode === 'live'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-slate-600 hover:bg-slate-200/60'
              }`}
            >
              Live
            </button>
            <button
              onClick={() => onSwitchWeatherMode('demo')}
              className={`px-2.5 py-1 rounded-lg text-[11px] font-bold transition-all flex items-center gap-1.5 cursor-pointer ${
                weatherMode === 'demo'
                  ? 'bg-orange-500 text-white shadow-sm'
                  : 'text-slate-600 hover:bg-slate-200/60'
              }`}
            >
              Monsoon Demo
            </button>
          </div>

          {/* Warning Status Pill */}
          <div
            className={`hidden xl:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold border shadow-sm ${
              isAlert
                ? 'bg-red-50 border-red-200 text-red-700'
                : 'bg-emerald-50 border-emerald-200 text-emerald-700'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${
                isAlert ? 'animate-pulse bg-red-500' : 'bg-emerald-500'
              }`}
            />
            <span>{isAlert ? (isCritical ? 'CRITICAL ALERT' : 'WARNING ACTIVE') : 'NORMAL WATCH'}</span>
          </div>

          {/* Run Analysis Button */}
          <button
            onClick={onReRunAnalysis}
            disabled={isAnalyzing || !studyArea}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-[#0f1f1c] hover:bg-emerald-900 disabled:opacity-60 text-white text-xs font-semibold shadow-sm transition active:scale-[0.98] cursor-pointer"
          >
            {isAnalyzing ? (
              <SpinnerGap size={15} className="animate-spin text-emerald-300" />
            ) : (
              <ArrowsClockwise size={15} weight="bold" />
            )}
            <span>{isAnalyzing ? 'Analyzing...' : 'Run Analysis'}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
