import React, { useState } from 'react';
import { CheckCircle2, ChefHat, Loader2, Utensils, XCircle } from 'lucide-react';
import { updateOrderStatus } from '../api/client.js';

export default function RestaurantPanel({
  actors,
  activeOrder,
  onOrderChange,
  onLog,
  onError,
}) {
  const restaurant = actors?.restaurants?.[0] || null;
  const [busyStatus, setBusyStatus] = useState(null);

  const status = activeOrder?.status || null;
  const canAccept = Boolean(restaurant && activeOrder && status === 'PLACED');
  const canReady = Boolean(restaurant && activeOrder && status === 'ACCEPTED');
  const canCancel = Boolean(
    restaurant && activeOrder && (status === 'PLACED' || status === 'ACCEPTED'),
  );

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
          <h2 className="text-sm font-semibold text-slate-100">Restaurant Panel</h2>
        </div>
        <span className="rounded-md bg-slate-800 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-300">
          {restaurant ? restaurant.id : 'UNSEEDED'}
        </span>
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
              <div className="font-mono font-semibold text-emerald-300">
                ₹{Number(activeOrder.total).toFixed(2)}
              </div>
            </div>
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
          Note: Moving <span className="font-mono">PLACED → ACCEPTED</span> enforces
          server-side payment gating (<span className="font-mono">409 PAYMENT_REQUIRED</span> until paid via signed webhook).
        </p>
      </div>
    </section>
  );
}
