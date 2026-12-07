import { useState } from 'react';
import { PaperPlaneRight, Robot, SpinnerGap, X } from '@phosphor-icons/react';
import { api } from '../api';

const QUICK_PROMPTS = [
  'Explain the risk in this study area.',
  'Compare current risk with the 24-hour forecast.',
  'Show the highest-risk cells.',
  'Explain the data confidence.',
  'Why is the risk increasing?',
];

export default function AssistantPanel({
  studyAreaId,
  studyAreaName,
  horizonHours,
  selectedCellId,
  onExecuteMapActions,
  onClose,
}) {
  const [messages, setMessages] = useState([
    {
      role: 'assistant',
      text: 'Landslide Risk Assistant ready. I query backend data tools directly and never invent risk scores or boundaries.',
      tools: [],
      actions: [],
    },
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);

  const sendMessage = async (textOverride = null) => {
    const msg = (textOverride ?? input).trim();
    if (!msg || loading) return;
    if (!textOverride) setInput('');

    setMessages((prev) => [...prev, { role: 'user', text: msg }]);
    setLoading(true);
    try {
      const res = await api.assistantChat({
        message: msg,
        studyAreaId,
        horizonHours,
        selectedCellId,
      });
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: res.answer,
          tools: res.toolCallsExecuted || [],
          actions: res.mapActions || [],
        },
      ]);
      if (Array.isArray(res.mapActions) && res.mapActions.length > 0) {
        onExecuteMapActions?.(res.mapActions);
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          text: `Assistant unavailable: ${err.message}`,
          isError: true,
          tools: [],
          actions: [],
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="bg-[#111827] text-slate-100 border border-slate-800 rounded-lg flex flex-col h-full min-h-[480px] overflow-hidden shadow-xl">
      <div className="px-3.5 py-2.5 bg-[#0b1117] border-b border-slate-800 flex items-center justify-between">
        <div className="flex items-center gap-2 min-w-0">
          <Robot size={16} weight="duotone" className="text-cyan-400 shrink-0" />
          <div className="min-w-0">
            <div className="text-xs font-bold text-white truncate">Landslide Risk Assistant</div>
            <div className="text-[10px] text-slate-400 truncate font-mono">
              {studyAreaName || studyAreaId || 'Active'} · {horizonHours === 0 ? 'Current' : `+${horizonHours}h`}
            </div>
          </div>
        </div>
        {onClose && (
          <button
            onClick={onClose}
            className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
            aria-label="Collapse assistant"
          >
            <X size={14} weight="bold" />
          </button>
        )}
      </div>

      {/* Quick Prompts */}
      <div className="px-2.5 py-2 border-b border-slate-800 bg-[#0f1722] flex flex-wrap gap-1">
        {QUICK_PROMPTS.map((q) => (
          <button
            key={q}
            onClick={() => sendMessage(q)}
            disabled={loading}
            className="px-2 py-1 rounded bg-slate-800/80 border border-slate-700 hover:border-cyan-500/60 hover:text-cyan-300 text-[10px] font-medium text-slate-300 transition cursor-pointer disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2.5 text-xs">
        {messages.map((m, idx) => (
          <div key={idx} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
            <div
              className={`max-w-[94%] rounded-lg px-3 py-2 whitespace-pre-wrap leading-relaxed ${
                m.role === 'user'
                  ? 'bg-cyan-600 text-white'
                  : m.isError
                  ? 'bg-amber-950/60 border border-amber-700/60 text-amber-200'
                  : 'bg-slate-800/90 border border-slate-700/70 text-slate-200'
              }`}
            >
              {m.text}
            </div>
            {m.tools && m.tools.length > 0 && (
              <div className="text-[10px] text-slate-400 mt-1 font-mono">
                Tools: {m.tools.join(', ')}
              </div>
            )}
            {m.actions && m.actions.length > 0 && (
              <div className="text-[10px] text-cyan-400 mt-0.5 font-semibold">
                Map actions: {m.actions.map((a) => a.type).join(', ')}
              </div>
            )}
          </div>
        ))}
        {loading && (
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <SpinnerGap size={14} className="animate-spin text-cyan-400" />
            <span>Querying backend tools &amp; Gemini...</span>
          </div>
        )}
      </div>

      {/* Input */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage();
        }}
        className="p-2.5 border-t border-slate-800 bg-[#0b1117] flex items-center gap-2"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about risk, forecasts, or cells..."
          className="flex-1 rounded bg-slate-900 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-cyan-500"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="p-1.5 rounded bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-white transition cursor-pointer"
          aria-label="Send message"
        >
          <PaperPlaneRight size={14} weight="bold" />
        </button>
      </form>
    </div>
  );
}
