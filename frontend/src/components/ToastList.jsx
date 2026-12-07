export default function ToastList({ toasts }) {
  return (
    <div className="fixed bottom-5 right-5 z-50 flex flex-col gap-2 max-w-sm pointer-events-none">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`pointer-events-auto px-4 py-3 rounded-xl border shadow-lg text-xs font-semibold flex items-center gap-2.5 transition-all duration-300 ${
            t.type === 'success'
              ? 'bg-emerald-950 text-emerald-50 border-emerald-500/40'
              : 'bg-slate-900 text-slate-50 border-slate-700'
          }`}
        >
          <span
            className={`w-2 h-2 rounded-full shrink-0 ${
              t.type === 'success' ? 'bg-emerald-400' : 'bg-teal-400'
            }`}
          />
          <span>{t.message}</span>
        </div>
      ))}
    </div>
  );
}
