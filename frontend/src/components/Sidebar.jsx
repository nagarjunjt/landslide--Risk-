import {
  ChartBar,
  FileText,
  GlobeHemisphereEast,
  House,
  MagnifyingGlass,
  MapPin,
  MapTrifold,
  SlidersHorizontal,
  X,
} from '@phosphor-icons/react';

const NAV_GROUPS = [
  {
    label: 'Workspace',
    items: [
      { id: 'dashboard', label: 'Dashboard', icon: House },
      { id: 'study-area', label: 'Study Area Manager', icon: MagnifyingGlass },
      { id: 'risk-map', label: 'Full Risk Map Explorer', icon: MapTrifold },
      { id: '3d-explorer', label: '3D Globe & AI Explorer', icon: GlobeHemisphereEast },
    ],
  },
  {
    label: 'Modelling & Telemetry',
    items: [
      { id: 'ahp-analysis', label: 'AHP & Weighted Overlay', icon: SlidersHorizontal },
      { id: 'analytics', label: 'Terrain & Rainfall', icon: ChartBar },
      { id: 'inventory', label: 'Landslide Inventory', icon: MapPin },
      { id: 'reports', label: 'Reports & Export', icon: FileText },
    ],
  },
];

export default function Sidebar({
  activeView,
  onSwitchView,
  mobileOpen,
  onCloseMobile,
  studyArea,
  rainData,
  geoBadge,
  backendStatus,
}) {
  return (
    <>
      {mobileOpen && (
        <div
          onClick={onCloseMobile}
          className="fixed inset-0 bg-slate-950/60 backdrop-blur-sm z-40 lg:hidden"
        />
      )}

      <aside
        id="sidebar"
        className={`fixed top-0 left-0 bottom-0 w-64 bg-[#0f1f1c] text-slate-200 flex flex-col z-50 transform transition-transform duration-200 ease-out border-r border-emerald-950 shadow-xl ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        {/* Brand */}
        <div className="px-5 py-5 flex items-center justify-between border-b border-white/10">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-emerald-400 to-teal-500 flex items-center justify-center text-[#0b1715] font-extrabold text-xl shadow-lg shadow-emerald-500/20">
              G
            </div>
            <div>
              <div className="text-white font-bold text-lg leading-tight tracking-tight">GeoRisk</div>
              <div className="text-[10px] font-semibold tracking-[0.16em] text-emerald-400 uppercase">
                Landslide Intelligence
              </div>
            </div>
          </div>
          <button
            onClick={onCloseMobile}
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10"
            aria-label="Close sidebar"
          >
            <X size={20} weight="bold" />
          </button>
        </div>

        {/* Navigation */}
        <nav className="flex-1 overflow-y-auto px-3.5 py-4 space-y-5">
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              <div className="px-3 mb-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200/45">
                {group.label}
              </div>
              <div className="space-y-1">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = activeView === item.id;
                  return (
                    <button
                      key={item.id}
                      onClick={() => onSwitchView(item.id)}
                      className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm transition-all text-left cursor-pointer ${
                        active
                          ? 'font-semibold bg-emerald-500/20 text-emerald-300 border border-emerald-400/25 shadow-sm'
                          : 'font-medium text-slate-300/80 hover:text-white hover:bg-white/5 border border-transparent'
                      }`}
                    >
                      <Icon size={17} weight={active ? 'duotone' : 'regular'} className="shrink-0" />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* Bottom Live Telemetry Status */}
        <div className="p-3.5 mt-auto">
          <div className="rounded-2xl bg-[#132622] border border-emerald-500/20 p-3.5 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-emerald-300">
                Live Stack Feeds
              </span>
              <span className="flex h-2.5 w-2.5 relative">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-400" />
              </span>
            </div>
            <div className="text-[11px] space-y-1 text-slate-300/85">
              <div className="flex justify-between">
                <span>Backend API:</span>
                <span className={`font-semibold ${backendStatus === 'Error' ? 'text-red-400' : 'text-emerald-300'}`}>
                  {backendStatus}
                </span>
              </div>
              <div className="flex justify-between">
                <span>Copernicus DEM:</span>
                <span className={`font-semibold ${studyArea?.demLive ? 'text-emerald-300' : 'text-amber-300'}`}>
                  {studyArea?.demLive ? '90m Live' : 'Fallback'}
                </span>
              </div>
              <div className="flex justify-between">
                <span>Open-Meteo:</span>
                <span className={`font-semibold ${studyArea?.weatherLive ? 'text-emerald-300' : 'text-amber-300'}`}>
                  {studyArea?.weatherLive ? `${rainData?.current24h ?? 0} mm Live` : 'Fallback'}
                </span>
              </div>
              <div className="flex justify-between">
                <span>Geocoder:</span>
                <span className="font-semibold text-emerald-300">{geoBadge}</span>
              </div>
            </div>
          </div>
        </div>
      </aside>
    </>
  );
}
