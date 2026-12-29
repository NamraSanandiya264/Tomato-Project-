import React, { useCallback, useEffect, useState } from 'react';
import {
  Bike,
  Loader2,
  Navigation,
  PackageCheck,
  Radar,
  RefreshCw,
  Shuffle,
} from 'lucide-react';
import {
  acceptRiderOffer,
  getOrder,
  getRiderOffers,
  sendRiderLocation,
  updateOrderStatus,
} from '../api/client.js';
import { randomNearbyLocation } from '../utils/location.js';

export default function RiderPanel({
  actors,
  activeOrder,
  seedCenter,
  riderLocations,
  riderOffersMap,
  scanningOffers,
  onScanAllOffers,
  onUpdateRiderOffers,
  onUpdateRiderLocation,
  selectedRiderId,
  onSelectRider,
  onOrderChange,
  onLog,
  onError,
}) {
  const riders = actors?.riders || [];
  const selectedRider =
    riders.find((r) => r.id === selectedRiderId) || riders[0] || null;
  const customerToken = actors?.customers?.[0]?.token || null;

  const fallbackLat = seedCenter?.lat ?? 23.0225;
  const fallbackLng = seedCenter?.lng ?? 72.5714;
  const selectedLoc =
    (selectedRider && riderLocations?.[selectedRider.id]) || {
      lat: fallbackLat,
      lng: fallbackLng,
    };

  const [lat, setLat] = useState(selectedLoc.lat);
  const [lng, setLng] = useState(selectedLoc.lng);
  const [autoPing, setAutoPing] = useState(false);
  const [pinging, setPinging] = useState(false);
  const [onlyWithOffers, setOnlyWithOffers] = useState(false);

  const [loadingOffers, setLoadingOffers] = useState(false);
  const [acceptingId, setAcceptingId] = useState(null);
  const [busyStatus, setBusyStatus] = useState(null);

  const offers = (selectedRider && riderOffersMap?.[selectedRider.id]) || [];

  useEffect(() => {
    if (!selectedRider) return;
    const loc = riderLocations?.[selectedRider.id];
    if (loc) {
      setLat(loc.lat);
      setLng(loc.lng);
    }
  }, [selectedRider, riderLocations]);

  const handleSendPing = useCallback(async () => {
    if (!selectedRider) return;
    const nextLat = Number(lat);
    const nextLng = Number(lng);
    setPinging(true);
    try {
      await sendRiderLocation(
        selectedRider.id,
        nextLat,
        nextLng,
        selectedRider.token,
        onLog,
      );
      onUpdateRiderLocation?.(selectedRider.id, nextLat, nextLng);
    } catch (err) {
      onError?.(`GPS ping failed (${err.status || 'NET'}): ${err.message}`);
    } finally {
      setPinging(false);
    }
  }, [selectedRider, lat, lng, onLog, onError, onUpdateRiderLocation]);

  function handleRandomize() {
    if (!selectedRider) return;
    const next = randomNearbyLocation(fallbackLat, fallbackLng);
    setLat(next.lat);
    setLng(next.lng);
    onUpdateRiderLocation?.(selectedRider.id, next.lat, next.lng);
  }

  useEffect(() => {
    if (!autoPing || !selectedRider) return undefined;
    handleSendPing();
    const timer = setInterval(() => {
      handleSendPing();
    }, 5000);
    return () => clearInterval(timer);
  }, [autoPing, selectedRider, handleSendPing]);

  async function handleRefreshOffers() {
    if (!selectedRider) return;
    setLoadingOffers(true);
    onError?.(null);
    try {
      const data = await getRiderOffers(
        selectedRider.id,
        selectedRider.token,
        onLog,
      );
      onUpdateRiderOffers?.(selectedRider.id, data?.offers || []);
    } catch (err) {
      onError?.(`Fetch offers failed (${err.status || 'NET'}): ${err.message}`);
    } finally {
      setLoadingOffers(false);
    }
  }

  async function handleAcceptOffer(offer) {
    if (!selectedRider) return;
    setAcceptingId(offer.offer_id);
    onError?.(null);
    try {
      await acceptRiderOffer(
        selectedRider.id,
        offer.offer_id,
        selectedRider.token,
        onLog,
      );
      onUpdateRiderOffers?.(
        selectedRider.id,
        offers.filter((o) => o.offer_id !== offer.offer_id),
      );
      const orderResp = await getOrder(
        offer.order_id,
        selectedRider.token || customerToken,
        onLog,
      );
      onOrderChange?.(orderResp);
    } catch (err) {
      onError?.(`Accept offer failed (${err.status || 'NET'}): ${err.message}`);
    } finally {
      setAcceptingId(null);
    }
  }

  async function handleDeliveryAction(nextStatus) {
    if (!selectedRider || !activeOrder?.id) return;
    setBusyStatus(nextStatus);
    onError?.(null);
    try {
      const updated = await updateOrderStatus(
        activeOrder.id,
        nextStatus,
        selectedRider.token,
        null,
        onLog,
      );
      onOrderChange?.(updated);
    } catch (err) {
      onError?.(
        `Rider transition to ${nextStatus} failed (${err.status || 'NET'}): ${err.message}`,
      );
    } finally {
      setBusyStatus(null);
    }
  }

  const isAssignedToSelected = Boolean(
    selectedRider &&
      activeOrder &&
      activeOrder.assigned_rider_id === selectedRider.id,
  );
  const canPickUp = isAssignedToSelected && activeOrder.status === 'READY';
  const canDeliver = isAssignedToSelected && activeOrder.status === 'PICKED_UP';

  const displayedRiders = riders
    .map((rider, idx) => ({
      rider,
      labelIndex: idx + 1,
      offerCount: (riderOffersMap?.[rider.id] || []).length,
    }))
    .filter((item) => (!onlyWithOffers ? true : item.offerCount > 0));

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <Bike className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold text-slate-100">Rider Panel</h2>
        </div>
        <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-300">
          {riders.length} {riders.length === 1 ? 'RIDER' : 'RIDERS'}
        </span>
      </div>

      {/* Rider Switcher */}
      <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Rider Switcher
          </h3>
          {riders.length > 4 && (
            <button
              type="button"
              onClick={() => setOnlyWithOffers((prev) => !prev)}
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 transition ${
                onlyWithOffers
                  ? 'bg-amber-500/20 text-amber-200 ring-amber-400/50'
                  : 'bg-slate-900 text-slate-400 ring-slate-700 hover:text-slate-200'
              }`}
            >
              Show Only With Offers
            </button>
          )}
        </div>

        {riders.length === 0 ? (
          <p className="text-xs text-slate-500">
            Seed demo actors to switch between riders.
          </p>
        ) : displayedRiders.length === 0 ? (
          <p className="text-xs text-slate-500">
            No riders currently have pending offers.
          </p>
        ) : (
          <div className="flex max-h-48 flex-wrap gap-2 overflow-y-auto pr-1">
            {displayedRiders.map(({ rider, labelIndex, offerCount }) => {
              const active = rider.id === selectedRider?.id;
              const hasOffer = offerCount > 0;
              const loc = riderLocations?.[rider.id];
              return (
                <button
                  key={rider.id}
                  type="button"
                  onClick={() => onSelectRider?.(rider.id)}
                  className={`min-w-[46%] flex-1 rounded-lg border px-2.5 py-2 text-left transition ${
                    hasOffer
                      ? 'border-amber-400/80 bg-amber-500/15 text-amber-100 ring-1 ring-amber-400/40'
                      : active
                        ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-200'
                        : 'border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-xs font-semibold">
                      Rider {labelIndex}
                    </span>
                    {hasOffer ? (
                      <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[9px] font-bold uppercase text-slate-950">
                        OFFER {offerCount > 1 ? `(${offerCount})` : ''}
                      </span>
                    ) : (
                      <span className="font-mono text-[10px] opacity-75">
                        cap {rider.capacity}
                      </span>
                    )}
                  </div>
                  <div className="truncate font-mono text-[10px] opacity-80">
                    {rider.id.slice(0, 10)}
                  </div>
                  {loc && (
                    <div className="mt-0.5 truncate font-mono text-[9px] text-sky-300/90">
                      {Number(loc.lat).toFixed(4)}, {Number(loc.lng).toFixed(4)}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* GPS Ping */}
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <Navigation className="h-3.5 w-3.5 text-sky-400" />
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
              Location &amp; Heartbeat
            </h3>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-300">
            <input
              type="checkbox"
              checked={autoPing}
              disabled={!selectedRider}
              onChange={(e) => setAutoPing(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-900 accent-emerald-500"
            />
            Auto-ping (5s)
          </label>
        </div>

        <div className="flex items-end gap-2">
          <div className="min-w-0 flex-1">
            <label className="text-[10px] text-slate-500">Lat</label>
            <input
              type="number"
              step="0.0001"
              value={lat}
              onChange={(e) => setLat(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </div>
          <div className="min-w-0 flex-1">
            <label className="text-[10px] text-slate-500">Lng</label>
            <input
              type="number"
              step="0.0001"
              value={lng}
              onChange={(e) => setLng(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </div>
          <button
            type="button"
            disabled={!selectedRider}
            onClick={handleRandomize}
            title="Jump rider to a new random nearby location"
            className="inline-flex shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-900 p-2 text-slate-300 transition hover:bg-slate-800 hover:text-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Shuffle className="h-3.5 w-3.5" />
          </button>
        </div>

        <button
          type="button"
          disabled={!selectedRider || pinging}
          onClick={handleSendPing}
          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {pinging && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          Send GPS Ping
        </button>
      </div>

      {/* Pending Offers */}
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <Radar className="h-3.5 w-3.5 text-amber-400" />
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
              Pending Offers
            </h3>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={riders.length === 0 || scanningOffers}
              onClick={() => onScanAllOffers?.()}
              className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[10px] font-semibold text-amber-200 transition hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Radar
                className={`h-3 w-3 ${scanningOffers ? 'animate-spin' : ''}`}
              />
              Scan All Riders
            </button>
            <button
              type="button"
              disabled={!selectedRider || loadingOffers}
              onClick={handleRefreshOffers}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[10px] font-medium text-slate-200 transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <RefreshCw
                className={`h-3 w-3 ${loadingOffers ? 'animate-spin' : ''}`}
              />
              Refresh Offers
            </button>
          </div>
        </div>

        {offers.length === 0 ? (
          <p className="text-xs text-slate-500">No pending offers loaded.</p>
        ) : (
          <div className="space-y-2">
            {offers.map((offer) => (
              <div
                key={offer.offer_id}
                className="flex items-center justify-between gap-2 rounded-lg bg-slate-900/90 p-2 ring-1 ring-slate-800"
              >
                <div className="min-w-0 font-mono text-[11px]">
                  <div className="truncate text-amber-300">
                    {offer.offer_id}
                  </div>
                  <div className="truncate text-slate-400">
                    order: {offer.order_id}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={acceptingId === offer.offer_id}
                  onClick={() => handleAcceptOffer(offer)}
                  className="inline-flex shrink-0 items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1.5 text-[11px] font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
                >
                  {acceptingId === offer.offer_id && (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  )}
                  Accept Offer
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Delivery Actions */}
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center gap-1.5">
          <PackageCheck className="h-3.5 w-3.5 text-emerald-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Delivery Actions
          </h3>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={!canPickUp || busyStatus !== null}
            onClick={() => handleDeliveryAction('PICKED_UP')}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
          >
            {busyStatus === 'PICKED_UP' && (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            )}
            PICKED_UP
          </button>
          <button
            type="button"
            disabled={!canDeliver || busyStatus !== null}
            onClick={() => handleDeliveryAction('DELIVERED')}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
          >
            {busyStatus === 'DELIVERED' && (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            )}
            DELIVERED
          </button>
        </div>
      </div>
    </section>
  );
}
