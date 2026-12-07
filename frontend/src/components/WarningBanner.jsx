import { Warning } from '@phosphor-icons/react';

export default function WarningBanner({
  isAlert,
  isCritical,
  studyArea,
  rainData,
  computed,
  onOpenReports,
}) {
  if (!isAlert || !studyArea) return null;

  return (
    <div id="warningBanner" className="px-4 sm:px-6 lg:px-8 pt-4">
      <div
        className={`rounded-2xl border px-4 py-3.5 sm:px-5 flex flex-col md:flex-row md:items-center md:justify-between gap-3 shadow-sm ${
          isCritical
            ? 'border-red-200 bg-gradient-to-r from-red-50 to-orange-50'
            : 'border-orange-200 bg-gradient-to-r from-orange-50 to-amber-50'
        }`}
      >
        <div className="flex items-start gap-3">
          <div
            className={`w-9 h-9 rounded-xl text-white flex items-center justify-center shrink-0 mt-0.5 ${
              isCritical ? 'bg-red-600' : 'bg-orange-500'
            }`}
          >
            <Warning size={20} weight="fill" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`text-sm font-extrabold uppercase tracking-wide ${
                  isCritical ? 'text-red-800' : 'text-orange-900'
                }`}
              >
                {isCritical
                  ? `Critical Landslide Alert — ${studyArea.name}`
                  : `Early Warning Advisory — ${studyArea.name}`}
              </span>
              <span
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold text-white ${
                  isCritical ? 'bg-red-600' : 'bg-orange-500'
                }`}
              >
                24h Rain: {rainData.current24h} mm · Risk Score: {computed.compositeScore.toFixed(2)}
              </span>
            </div>
            <p
              className={`text-xs sm:text-sm mt-0.5 ${
                isCritical ? 'text-red-900/85' : 'text-orange-950/80'
              }`}
            >
              <strong>{computed.highRiskPct}%</strong> of {studyArea.name} falls in High/Very High
              susceptibility zones (max slope <strong>{studyArea.demStats?.maxSlope ?? 0}°</strong>).
              Monitor steep road-cuts, drainage channels &amp; slope cracks closely.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            onClick={onOpenReports}
            className="px-3 py-1.5 rounded-xl bg-white border border-orange-200 text-xs font-semibold text-orange-800 hover:bg-orange-100/60 transition cursor-pointer"
          >
            View Alert Logs
          </button>
        </div>
      </div>
    </div>
  );
}
