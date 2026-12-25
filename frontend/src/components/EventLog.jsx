import React from 'react';
import { Terminal, Trash2 } from 'lucide-react';

function statusBadgeClass(status) {
  if (status === undefined || status === null) return 'text-slate-400';
  if (status >= 200 && status < 300) {
    return 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30';
  }
  if (status >= 400 && status < 500) {
    return 'bg-amber-500/15 text-amber-300 ring-amber-500/30';
  }
  return 'bg-rose-500/15 text-rose-300 ring-rose-500/30';
}

export default function EventLog({ logs, onClear }) {
  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-slate-300" />
          <h2 className="text-sm font-semibold text-slate-100">
            Live API &amp; SSE Event Log
          </h2>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
            {logs.length}/25
          </span>
        </div>
        <button
          type="button"
          onClick={onClear}
          disabled={logs.length === 0}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Trash2 className="h-3 w-3" />
          Clear
        </button>
      </div>

      <div className="mt-3 max-h-60 space-y-1.5 overflow-y-auto font-mono text-xs">
        {logs.length === 0 ? (
          <p className="text-slate-500">Waiting for API or SSE activity...</p>
        ) : (
          logs.map((entry) => (
            <div
              key={entry.id}
              className="flex flex-wrap items-center gap-x-2.5 gap-y-1 rounded-lg bg-slate-950/70 px-3 py-1.5 ring-1 ring-slate-800/80"
            >
              <span className="text-slate-500">{entry.timestamp}</span>
              <span
                className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                  entry.type === 'error'
                    ? 'bg-rose-500/20 text-rose-300'
                    : entry.type === 'sse'
                      ? 'bg-violet-500/20 text-violet-300'
                      : 'bg-sky-500/20 text-sky-300'
                }`}
              >
                {entry.method || entry.type}
              </span>
              <span className="text-slate-200">{entry.path}</span>
              {entry.status !== undefined && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ring-1 ${statusBadgeClass(entry.status)}`}
                >
                  {entry.status}
                </span>
              )}
              {entry.durationMs !== undefined && (
                <span className="text-slate-500">{entry.durationMs}ms</span>
              )}
              <span className="text-slate-400">{entry.message}</span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
