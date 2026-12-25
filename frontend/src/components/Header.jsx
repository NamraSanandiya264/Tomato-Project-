import React, { useState } from 'react';
import { Activity, Loader2, Radio, RefreshCw, Users, X } from 'lucide-react';

function plural(count, singular) {
  return `${count} ${singular}${count === 1 ? '' : 's'}`;
}

export default function Header({
  health,
  actors,
  seeding,
  onRefreshHealth,
  onSeedActors,
  apiBaseUrl,
}) {
  const [modalOpen, setModalOpen] = useState(false);
  const [riders, setRiders] = useState(2);
  const [restaurants, setRestaurants] = useState(1);
  const [customers, setCustomers] = useState(1);
  const [riderCapacity, setRiderCapacity] = useState(2);
  const [lat, setLat] = useState(23.0225);
  const [lng, setLng] = useState(72.5714);
  const [randomize, setRandomize] = useState(true);

  const isOnline = health?.status === 'online';
  const isChecking = health?.status === 'checking';

  const custCount = actors?.customers?.length || 0;
  const restCount = actors?.restaurants?.length || 0;
  const riderCount = actors?.riders?.length || 0;
  const hasActors = custCount + restCount + riderCount > 0;

  async function handleSubmit(e) {
    e.preventDefault();
    const ok = await onSeedActors({
      riders: Math.max(1, Math.min(50, Number(riders) || 2)),
      restaurants: Math.max(1, Math.min(20, Number(restaurants) || 1)),
      customers: Math.max(1, Math.min(20, Number(customers) || 1)),
      rider_capacity: Math.max(1, Math.min(20, Number(riderCapacity) || 2)),
      lat: Number(lat),
      lng: Number(lng),
      randomize,
    });
    if (ok) {
      setModalOpen(false);
    }
  }

  return (
    <>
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
                  {plural(custCount, 'Customer')}
                </span>
                <span className="rounded-full bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-300 ring-1 ring-amber-500/20">
                  {plural(restCount, 'Restaurant')}
                </span>
                <span className="rounded-full bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                  {plural(riderCount, 'Rider')}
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
              onClick={() => setModalOpen(true)}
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

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <form
            onSubmit={handleSubmit}
            className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-rose-400" />
                <h2 className="text-sm font-semibold text-slate-100">
                  Seed Demo Actors
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded p-1 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
                aria-label="Close modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] font-medium text-slate-400">
                  Riders (1–50)
                </label>
                <input
                  type="number"
                  min="1"
                  max="50"
                  value={riders}
                  onChange={(e) => setRiders(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-rose-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11px] font-medium text-slate-400">
                  Restaurants (1–20)
                </label>
                <input
                  type="number"
                  min="1"
                  max="20"
                  value={restaurants}
                  onChange={(e) => setRestaurants(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-rose-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11px] font-medium text-slate-400">
                  Customers (1–20)
                </label>
                <input
                  type="number"
                  min="1"
                  max="20"
                  value={customers}
                  onChange={(e) => setCustomers(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-rose-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11px] font-medium text-slate-400">
                  Rider Capacity (1–20)
                </label>
                <input
                  type="number"
                  min="1"
                  max="20"
                  value={riderCapacity}
                  onChange={(e) => setRiderCapacity(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-rose-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11px] font-medium text-slate-400">
                  Center Lat
                </label>
                <input
                  type="number"
                  step="0.0001"
                  value={lat}
                  onChange={(e) => setLat(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-rose-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11px] font-medium text-slate-400">
                  Center Lng
                </label>
                <input
                  type="number"
                  step="0.0001"
                  value={lng}
                  onChange={(e) => setLng(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-rose-500 focus:outline-none"
                />
              </div>
            </div>

            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={randomize}
                onChange={(e) => setRandomize(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-900 accent-rose-500"
              />
              Randomize rider locations &amp; send initial GPS pings
            </label>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                disabled={seeding}
                className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={seeding}
                className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-500 disabled:opacity-60"
              >
                {seeding && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {seeding ? 'Seeding...' : 'Seed Now'}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
