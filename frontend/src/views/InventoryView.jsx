import { useState } from 'react';
import { MagnifyingGlass, PencilSimple, Plus, Trash } from '@phosphor-icons/react';

export default function InventoryView({
  visible,
  studyArea,
  inventory = [],
  onOpenAddModal,
  onOpenEditModal,
  onDeleteObservation,
  onLocatePoint,
}) {
  const [search, setSearch] = useState('');
  const [severityFilter, setSeverityFilter] = useState('ALL');

  const q = search.trim().toLowerCase();
  const filtered = inventory.filter((pt) => {
    const matchQ =
      !q ||
      pt.name.toLowerCase().includes(q) ||
      pt.region.toLowerCase().includes(q) ||
      pt.date.includes(q);
    const matchSev = severityFilter === 'ALL' || pt.severity === severityFilter;
    return matchQ && matchSev;
  });

  const badgeStyle = (sev) => {
    if (sev === 'Very High') return 'bg-red-100 text-red-700';
    if (sev === 'High') return 'bg-orange-100 text-orange-700';
    if (sev === 'Moderate') return 'bg-amber-100 text-amber-800';
    return 'bg-lime-100 text-lime-800';
  };

  return (
    <section className={visible ? 'space-y-6' : 'hidden'}>
      <div className="bg-white rounded-3xl border border-slate-200/80 shadow-sm overflow-hidden">
        <div className="p-5 sm:p-6 border-b border-slate-100 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              Historical Landslides &amp; Field Observations
            </h2>
            <p className="text-xs text-slate-500">
              Persisted in SQLite <code className="text-[11px] bg-slate-100 px-1 rounded">inventory_events</code> for{' '}
              <span className="font-semibold text-slate-700">{studyArea?.name || 'Active Area'}</span>.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative">
              <MagnifyingGlass size={14} className="text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search location or taluk..."
                className="rounded-xl border border-slate-200 pl-8 pr-3 py-2 text-xs focus:outline-none focus:border-emerald-500"
              />
            </div>
            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 focus:outline-none focus:border-emerald-500"
            >
              <option value="ALL">All Severities</option>
              <option value="Very High">Very High</option>
              <option value="High">High</option>
              <option value="Moderate">Moderate</option>
              <option value="Low">Low</option>
            </select>
            <button
              onClick={onOpenAddModal}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm transition cursor-pointer"
            >
              <Plus size={14} weight="bold" />
              <span>Add Field Observation</span>
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3 px-4">Location / Site</th>
                <th className="py-3 px-4">Sub-Region</th>
                <th className="py-3 px-4">Date</th>
                <th className="py-3 px-4">Coordinates</th>
                <th className="py-3 px-4">Slope (°)</th>
                <th className="py-3 px-4">Rain (mm)</th>
                <th className="py-3 px-4">Severity</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-slate-400">
                    No observations match your current filters.
                  </td>
                </tr>
              ) : (
                filtered.map((pt) => (
                  <tr key={pt.id} className="hover:bg-slate-50/80 transition-colors">
                    <td className="py-3 px-4 font-semibold text-slate-800">{pt.name}</td>
                    <td className="py-3 px-4 text-slate-600">{pt.region}</td>
                    <td className="py-3 px-4 text-slate-500 font-mono text-[11px]">{pt.date}</td>
                    <td className="py-3 px-4 text-slate-500 font-mono text-[11px]">
                      {Number(pt.lat).toFixed(4)}, {Number(pt.lng).toFixed(4)}
                    </td>
                    <td className="py-3 px-4 font-semibold text-slate-700">{pt.slope}°</td>
                    <td className="py-3 px-4 font-semibold text-teal-700">{pt.rain} mm</td>
                    <td className="py-3 px-4">
                      <span className={`px-2.5 py-1 rounded-full text-[10px] font-bold ${badgeStyle(pt.severity)}`}>
                        {pt.severity}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-right whitespace-nowrap space-x-1">
                      <button
                        onClick={() => onLocatePoint(pt.id)}
                        className="px-2.5 py-1 rounded-lg bg-emerald-50 hover:bg-emerald-600 text-emerald-700 hover:text-white font-semibold transition cursor-pointer"
                      >
                        Locate
                      </button>
                      <button
                        onClick={() => onOpenEditModal(pt)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-700 text-slate-700 hover:text-white font-semibold transition cursor-pointer"
                      >
                        <PencilSimple size={12} weight="bold" />
                        <span>Edit</span>
                      </button>
                      <button
                        onClick={() => onDeleteObservation(pt.id)}
                        className="inline-flex items-center px-2 py-1 rounded-lg bg-red-50 hover:bg-red-600 text-red-600 hover:text-white font-semibold transition cursor-pointer"
                        title="Delete record"
                      >
                        <Trash size={13} weight="bold" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="px-5 py-3 bg-slate-50 border-t border-slate-100 text-xs text-slate-500 flex justify-between items-center">
          <span>
            Showing {filtered.length} of {inventory.length} records
          </span>
          <span>Click &ldquo;Locate&rdquo; to fly to any marker on the Risk Map Explorer</span>
        </div>
      </div>
    </section>
  );
}
