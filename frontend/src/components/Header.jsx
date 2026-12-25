import React from 'react';
import { Activity, Loader2, Radio, RefreshCw, Users } from 'lucide-react';

export default function Header({
  health,
  actors,
  seeding,
  onRefreshHealth,
  onSeedActors,
  apiBaseUrl,
}) {
  const isOnline = health?.status === 'online';
  const isChecking = health?.status === 'checking';

  const custCount = actors?.customers?.length || 0;
  const restCount = actors?.restaurants?.length || 0;
  const riderCount = actors?.riders?.length || 0;
  const hasActors = custCount + restCount + riderCount > 0;

  return (
    <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-rose-600/20 text-rose-400 ring-1 ring-rose-500/30">
            <Radio className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-100">
              Tomato Live
            </h1>
            <p className="text-xs text-slate-400">
              Real-Time Dispatch Console ·{' '}
              <span className="font-mono text-slate-300">{apiBaseUrl}</span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {hasActors && (
            <div className="hidden items-center gap-1.5 sm:flex">
              <span className="rounded-full bg-sky-500/10 px-2.5 py-1 text-[11px] font-medium text-sky-300 ring-1 ring-sky-500/20">
                {custCount} Customer
              </span>
              <span className="rounded-full bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-300 ring-1 ring-amber-500/20">
                {restCount} Restaurant
              </span>
              <span className="rounded-full bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                {riderCount} Riders
              </span>
            </div>
          )}

          <div
            className={`inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium ring-1 ${
              isChecking
                ? 'bg-amber-500/10 text-amber-300 ring-amber-500/30'
                : isOnline
                  ? 'bg-emerald-500/10 text-emerald-300 ring-emerald-500/30'
                  : 'bg-rose-500/10 text-rose-300 ring-rose-500/30'
            }`}
          >
            <Activity className="h-3.5 w-3.5" />
            <span>
              {isChecking
                ? 'Checking API...'
                : isOnline
                  ? 'API Online'
                  : 'API Offline'}
            </span>
            <button
              type="button"
              onClick={onRefreshHealth}
              disabled={isChecking}
              title="Refresh API health"
              className="rounded-full p-0.5 text-current opacity-80 transition hover:bg-white/10 hover:opacity-100 disabled:opacity-40"
            >
              <RefreshCw
                className={`h-3 w-3 ${isChecking ? 'animate-spin' : ''}`}
              />
            </button>
          </div>

          <button
            type="button"
            onClick={onSeedActors}
            disabled={seeding}
            className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-rose-500 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60"
          >
            {seeding ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Users className="h-3.5 w-3.5" />
            )}
            {seeding ? 'Seeding...' : 'Seed Demo Actors'}
          </button>
        </div>
      </div>
    </header>
  );
}
