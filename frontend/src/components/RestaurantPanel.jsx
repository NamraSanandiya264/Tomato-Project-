import React, { useState } from 'react';
import {
  CheckCircle2,
  ChefHat,
  CreditCard,
  Loader2,
  Radar,
  RefreshCw,
  Utensils,
  XCircle,
} from 'lucide-react';
import { updateOrderStatus } from '../api/client.js';

export default function RestaurantPanel({
  actors,
  selectedRestaurantId,
  onSelectRestaurant,
  onSelectRider,
  riderOffersMap,
  scanningOffers,
  onScanAllOffers,
  activeOrder,
  onOrderChange,
  onSimulatePayment,
  onLog,
  onError,
}) {
  const restaurants = actors?.restaurants || [];
  const riders = actors?.riders || [];
  const restaurant =
    restaurants.find((r) => r.id === selectedRestaurantId) ||
    restaurants[0] ||
    null;

  const [busyStatus, setBusyStatus] = useState(null);
  const [webhookSecret, setWebhookSecret] = useState(
    import.meta.env.VITE_WEBHOOK_SECRET || '',
  );
  const [paying, setPaying] = useState(false);

  async function handlePayClick() {
    if (!onSimulatePayment || !activeOrder) return;
    setPaying(true);
    onError?.(null);
    try {
      await onSimulatePayment(webhookSecret);
    } catch (err) {
      onError?.(
        `Payment webhook failed (${err.status || 'NET'}): ${err.message}`,
      );
    } finally {
      setPaying(false);
    }
  }

  const status = activeOrder?.status || null;
  const canAccept = Boolean(restaurant && activeOrder && status === 'PLACED');
  const canReady = Boolean(restaurant && activeOrder && status === 'ACCEPTED');
  const canCancel = Boolean(
    restaurant && activeOrder && (status === 'PLACED' || status === 'ACCEPTED'),
  );

  // Dispatch status lookup when active order is READY
  const assignedIdx = activeOrder?.assigned_rider_id
    ? riders.findIndex((r) => r.id === activeOrder.assigned_rider_id)
    : -1;
  const offeredEntry =
    activeOrder?.id && status === 'READY' && !activeOrder.assigned_rider_id
      ? riders
          .map((r, idx) => ({
            rider: r,
            index: idx + 1,
            hasOffer: (riderOffersMap?.[r.id] || []).some(
              (o) => o.order_id === activeOrder.id,
            ),
          }))
          .find((item) => item.hasOffer) || null
      : null;

  async function handleTransition(nextStatus, reason = null) {
    if (!restaurant || !activeOrder?.id) return;
    setBusyStatus(nextStatus);
    onError?.(null);
    try {
      const updated = await updateOrderStatus(
        activeOrder.id,
        nextStatus,
        restaurant.token,
        reason,
        onLog,
      );
      onOrderChange?.(updated);
    } catch (err) {
      onError?.(
        `Transition to ${nextStatus} failed (${err.status || 'NET'}): ${err.message}`,
      );
    } finally {
      setBusyStatus(null);
    }
  }

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <ChefHat className="h-4 w-4 text-amber-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Restaurant Panel
          </h2>
        </div>
        <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-300">
          {restaurants.length}{' '}
          {restaurants.length === 1 ? 'RESTAURANT' : 'RESTAURANTS'}
        </span>
      </div>

      {/* Restaurant Switcher */}
      <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
          Restaurant Switcher
        </h3>
        {restaurants.length === 0 ? (
          <p className="text-xs text-slate-500">
            Seed demo actors to view and switch restaurants.
          </p>
        ) : (
          <div className="flex max-h-36 flex-wrap gap-2 overflow-y-auto pr-1">
            {restaurants.map((r, idx) => {
              const selected = r.id === restaurant?.id;
              const ownsActive = activeOrder?.restaurant_id === r.id;
              return (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => onSelectRestaurant?.(r.id)}
                  className={`min-w-[46%] flex-1 rounded-lg border px-2.5 py-2 text-left transition ${
                    selected
                      ? 'border-amber-500/60 bg-amber-500/15 text-amber-200'
                      : 'border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-xs font-semibold">
                      Restaurant {idx + 1}
                    </span>
                    {ownsActive && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-1.5 py-0.5 text-[9px] font-semibold text-emerald-300 ring-1 ring-emerald-500/30">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                        ACTIVE
                      </span>
                    )}
                  </div>
                  <div className="truncate font-mono text-[10px] opacity-80">
                    {r.id.slice(0, 12)}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Active Order Summary */}
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center gap-1.5">
          <Utensils className="h-3.5 w-3.5 text-amber-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Active Order
          </h3>
        </div>

        {activeOrder ? (
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="col-span-2 rounded-lg bg-slate-900/80 p-2">
              <div className="text-[10px] text-slate-500">Order ID</div>
              <div className="truncate font-mono text-slate-100">
                {activeOrder.id}
              </div>
            </div>
            <div className="rounded-lg bg-slate-900/80 p-2">
              <div className="text-[10px] text-slate-500">Status</div>
              <div className="font-semibold text-amber-300">
                {activeOrder.status}
              </div>
            </div>
            <div className="rounded-lg bg-slate-900/80 p-2">
              <div className="text-[10px] text-slate-500">Payment</div>
              <div
                className={`font-semibold ${
                  activeOrder.payment_status === 'SUCCEEDED'
                    ? 'text-emerald-300'
                    : 'text-rose-300'
                }`}
              >
                {activeOrder.payment_status}
              </div>
            </div>
            <div className="col-span-2 rounded-lg bg-slate-900/80 p-2">
              <div className="text-[10px] text-slate-500">Total</div>
              <div className="flex items-center justify-between">
                <span className="font-mono font-semibold text-emerald-300">
                  ₹{Number(activeOrder.total).toFixed(2)}
                </span>
                {activeOrder.payment_status === 'SUCCEEDED' && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-300 ring-1 ring-emerald-500/30">
                    <CheckCircle2 className="h-3 w-3" />
                    PAID
                  </span>
                )}
              </div>
            </div>

            {/* Dispatch Status Banner when READY */}
            {status === 'READY' && (
              <div className="col-span-2 rounded-lg border border-slate-700 bg-slate-900/90 p-2.5">
                <div className="mb-1 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                  <Radar className="h-3 w-3 text-amber-400" />
                  Dispatch Status
                </div>
                {activeOrder.assigned_rider_id ? (
                  <button
                    type="button"
                    onClick={() => onSelectRider?.(activeOrder.assigned_rider_id)}
                    className="font-mono text-[11px] font-semibold text-emerald-300 underline-offset-2 hover:underline"
                  >
                    Assigned to Rider {assignedIdx >= 0 ? assignedIdx + 1 : '?'}{' '}
                    ({activeOrder.assigned_rider_id})
                  </button>
                ) : offeredEntry ? (
                  <button
                    type="button"
                    onClick={() => onSelectRider?.(offeredEntry.rider.id)}
                    className="font-mono text-[11px] font-semibold text-amber-300 underline-offset-2 hover:underline"
                  >
                    Offered to Rider {offeredEntry.index} (
                    {offeredEntry.rider.id})
                  </button>
                ) : (
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-400">
                      Waiting for dispatch worker...
                    </span>
                    <button
                      type="button"
                      disabled={scanningOffers}
                      onClick={() => onScanAllOffers?.()}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2 py-1 text-[10px] font-semibold text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-2.5 w-2.5 ${scanningOffers ? 'animate-spin' : ''}`}
                      />
                      Scan All Riders
                    </button>
                  </div>
                )}
              </div>
            )}

            {activeOrder.payment_status === 'PENDING' && (
              <div className="col-span-2 space-y-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-300">
                  <CreditCard className="h-3.5 w-3.5" />
                  Simulate Payment
                </div>
                <input
                  type="password"
                  value={webhookSecret}
                  onChange={(e) => setWebhookSecret(e.target.value)}
                  placeholder="Enter WEBHOOK_SECRET"
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-[11px] text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
                />
                <button
                  type="button"
                  disabled={paying || !webhookSecret.trim()}
                  onClick={handlePayClick}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-amber-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {paying ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <CreditCard className="h-3.5 w-3.5" />
                  )}
                  {paying ? 'Sending Webhook...' : 'Pay Order (Webhook)'}
                </button>
              </div>
            )}
          </div>
        ) : (
          <p className="text-xs text-slate-500">
            Place an order in the Customer Panel to manage kitchen transitions.
          </p>
        )}
      </div>

      {/* Kitchen Actions */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center gap-1.5">
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Kitchen Actions
          </h3>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={!canAccept || busyStatus !== null}
            onClick={() => handleTransition('ACCEPTED')}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-amber-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
          >
            {busyStatus === 'ACCEPTED' && (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            )}
            ACCEPTED
          </button>

          <button
            type="button"
            disabled={!canReady || busyStatus !== null}
            onClick={() => handleTransition('READY')}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
          >
            {busyStatus === 'READY' && (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            )}
            READY
          </button>
        </div>

        <button
          type="button"
          disabled={!canCancel || busyStatus !== null}
          onClick={() => handleTransition('CANCELLED', 'Cancelled from console')}
          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-300 transition hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:border-slate-800 disabled:bg-slate-900 disabled:text-slate-600"
        >
          {busyStatus === 'CANCELLED' ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <XCircle className="h-3.5 w-3.5" />
          )}
          CANCELLED
        </button>

        <p className="text-[11px] text-slate-500">
          Note: Moving <span className="font-mono">PLACED → ACCEPTED</span>{' '}
          enforces server-side payment gating (
          <span className="font-mono">409 PAYMENT_REQUIRED</span> until paid via
          signed webhook).
        </p>
      </div>
    </section>
  );
}
