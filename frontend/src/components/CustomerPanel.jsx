import React, { useState } from 'react';
import {
  Bot,
  Loader2,
  MapPin,
  Radar,
  Radio,
  RotateCcw,
  Send,
  ShoppingBag,
} from 'lucide-react';
import { askSupport, createOrder } from '../api/client.js';

const STEPS = ['PLACED', 'ACCEPTED', 'READY', 'PICKED_UP', 'DELIVERED'];

const DELAY_BADGE_STYLES = {
  NONE: 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30',
  PAYMENT_PENDING: 'bg-amber-500/15 text-amber-300 ring-amber-500/30',
  RESTAURANT_PREP_DELAY: 'bg-orange-500/15 text-orange-300 ring-orange-500/30',
  DISPATCH_WAITING_FOR_RIDER: 'bg-sky-500/15 text-sky-300 ring-sky-500/30',
  TRANSIT_DELAY: 'bg-rose-500/15 text-rose-300 ring-rose-500/30',
};

function generateKey() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `key-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export default function CustomerPanel({
  actors,
  selectedCustomerId,
  onSelectCustomer,
  selectedRestaurantId,
  onSelectRestaurant,
  onSelectRider,
  riderOffersMap,
  activeOrder,
  trackingState,
  onOrderChange,
  onLog,
  onError,
}) {
  const customers = actors?.customers || [];
  const restaurants = actors?.restaurants || [];
  const riders = actors?.riders || [];

  const customer =
    customers.find((c) => c.id === selectedCustomerId) || customers[0] || null;
  const restaurant =
    restaurants.find((r) => r.id === selectedRestaurantId) ||
    restaurants[0] ||
    null;
  const seeded = Boolean(customer && restaurant);

  const [itemName, setItemName] = useState('Margherita Pizza');
  const [itemQty, setItemQty] = useState(1);
  const [itemPrice, setItemPrice] = useState(299);
  const [lat, setLat] = useState(23.03);
  const [lng, setLng] = useState(72.58);
  const [lastKey, setLastKey] = useState('');
  const [creating, setCreating] = useState(false);

  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [supportResp, setSupportResp] = useState(null);

  const parsedQty = Math.max(1, Number(itemQty) || 1);
  const parsedPrice = Math.max(0, Number(itemPrice) || 0);
  const computedTotal = Number((parsedQty * parsedPrice).toFixed(2));

  async function submitOrder(idempotencyKey) {
    if (!seeded) return;
    setCreating(true);
    onError?.(null);
    try {
      const payload = {
        restaurant_id: restaurant.id,
        items: [
          {
            name: itemName.trim() || 'Margherita Pizza',
            qty: parsedQty,
            price: parsedPrice,
          },
        ],
        total: computedTotal,
        delivery_location: { lat: Number(lat), lng: Number(lng) },
      };
      const order = await createOrder(
        payload,
        customer.token,
        idempotencyKey,
        onLog,
      );
      setLastKey(idempotencyKey);
      onOrderChange?.(order);
    } catch (err) {
      onError?.(`Create order failed (${err.status || 'NET'}): ${err.message}`);
    } finally {
      setCreating(false);
    }
  }

  const currentStatus = trackingState?.status || activeOrder?.status || null;
  const isCancelled = currentStatus === 'CANCELLED';
  const activeStepIdx = currentStatus ? STEPS.indexOf(currentStatus) : -1;
  const etaMinutes =
    trackingState?.eta_minutes ?? activeOrder?.eta_minutes ?? null;
  const riderId =
    trackingState?.rider_id || activeOrder?.assigned_rider_id || null;
  const riderLoc = trackingState?.rider_location || null;

  // Find riders currently holding a pending offer for activeOrder.id
  const offeredRiders =
    activeOrder?.id && activeOrder?.status === 'READY' && !riderId
      ? riders
          .map((r, idx) => ({
            rider: r,
            index: idx + 1,
            hasOffer: (riderOffersMap?.[r.id] || []).some(
              (o) => o.order_id === activeOrder.id,
            ),
          }))
          .filter((item) => item.hasOffer)
      : [];

  async function handleAskSupport(e) {
    e.preventDefault();
    if (!customer || !activeOrder?.id) return;
    const owner =
      customers.find((c) => c.id === activeOrder.customer_id) || customer;
    const text = question.trim() || 'Where is my order and why is it delayed?';
    setAsking(true);
    onError?.(null);
    try {
      const resp = await askSupport(activeOrder.id, text, owner.token, onLog);
      setSupportResp(resp);
    } catch (err) {
      onError?.(`AI support failed (${err.status || 'NET'}): ${err.message}`);
    } finally {
      setAsking(false);
    }
  }

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-sky-400" />
          <h2 className="text-sm font-semibold text-slate-100">
            Customer Panel
          </h2>
        </div>
        <span
          className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
            isCancelled
              ? 'bg-rose-500/20 text-rose-300'
              : 'bg-slate-800 text-slate-300'
          }`}
        >
          {currentStatus || 'IDLE'}
        </span>
      </div>

      {/* Create Order Form */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            Create Order
          </h3>
          {lastKey && (
            <span
              className="max-w-[170px] truncate rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-sky-300"
              title={`Idempotency-Key: ${lastKey}`}
            >
              key: {lastKey}
            </span>
          )}
        </div>

        {/* Customer & Restaurant Dropdowns */}
        <div className="grid grid-cols-1 gap-2">
          <div>
            <label className="text-[10px] text-slate-500">Customer</label>
            <select
              disabled={customers.length === 0}
              value={customer?.id || ''}
              onChange={(e) => onSelectCustomer?.(e.target.value)}
              className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none disabled:opacity-50"
            >
              {customers.length === 0 ? (
                <option value="">Seed actors first</option>
              ) : (
                customers.map((c, idx) => (
                  <option key={c.id} value={c.id}>
                    Customer {idx + 1} ({c.id})
                  </option>
                ))
              )}
            </select>
          </div>

          <div>
            <label className="text-[10px] text-slate-500">Restaurant</label>
            <select
              disabled={restaurants.length === 0}
              value={restaurant?.id || ''}
              onChange={(e) => onSelectRestaurant?.(e.target.value)}
              className="mt-0.5 w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none disabled:opacity-50"
            >
              {restaurants.length === 0 ? (
                <option value="">Seed actors first</option>
              ) : (
                restaurants.map((r, idx) => (
                  <option key={r.id} value={r.id}>
                    Restaurant {idx + 1} ({r.id})
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2">
          <input
            type="text"
            value={itemName}
            onChange={(e) => setItemName(e.target.value)}
            placeholder="Item name"
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
          />
          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="text-[10px] text-slate-500">Qty</label>
              <input
                type="number"
                min="1"
                value={itemQty}
                onChange={(e) => setItemQty(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-[10px] text-slate-500">Price (₹)</label>
              <input
                type="number"
                min="0"
                step="1"
                value={itemPrice}
                onChange={(e) => setItemPrice(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-[10px] text-slate-500">Total (₹)</label>
              <div className="rounded-lg border border-slate-800 bg-slate-900/50 px-2 py-1.5 font-mono text-xs text-emerald-300">
                {computedTotal}
              </div>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[10px] text-slate-500">Delivery Lat</label>
              <input
                type="number"
                step="0.0001"
                value={lat}
                onChange={(e) => setLat(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="text-[10px] text-slate-500">Delivery Lng</label>
              <input
                type="number"
                step="0.0001"
                value={lng}
                onChange={(e) => setLng(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
              />
            </div>
          </div>
        </div>

        <div className="flex gap-2">
          <button
            type="button"
            disabled={!seeded || creating}
            onClick={() => submitOrder(generateKey())}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Place Order
          </button>
          <button
            type="button"
            disabled={!seeded || !lastKey || creating}
            onClick={() => submitOrder(lastKey)}
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
            title="Reuse the last Idempotency-Key (expect 200 OK)"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Retry Same Key
          </button>
        </div>
      </div>

      {/* Live Tracking Stepper */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <MapPin className="h-3.5 w-3.5 text-emerald-400" />
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
              Live Tracking
            </h3>
          </div>
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ring-1 ${
              trackingState?.connected
                ? 'bg-emerald-500/10 text-emerald-300 ring-emerald-500/30'
                : 'bg-slate-800 text-slate-400 ring-slate-700'
            }`}
          >
            <Radio className="h-2.5 w-2.5" />
            {trackingState?.connected ? 'SSE Connected' : 'SSE Idle'}
          </span>
        </div>

        {isCancelled ? (
          <div className="rounded-lg bg-rose-500/15 px-3 py-2 text-center text-xs font-semibold text-rose-300 ring-1 ring-rose-500/30">
            CANCELLED
          </div>
        ) : (
          <div className="grid grid-cols-5 gap-1">
            {STEPS.map((step, idx) => {
              const done = activeStepIdx >= idx;
              const current = activeStepIdx === idx;
              return (
                <div key={step} className="flex flex-col items-center gap-1">
                  <div
                    className={`h-1.5 w-full rounded-full transition ${
                      done ? 'bg-emerald-500' : 'bg-slate-800'
                    }`}
                  />
                  <span
                    className={`text-center text-[9px] font-semibold tracking-tight ${
                      current
                        ? 'text-emerald-300'
                        : done
                          ? 'text-slate-300'
                          : 'text-slate-600'
                    }`}
                  >
                    {step.replace('_', ' ')}
                  </span>
                </div>
              );
            })}
          </div>
        )}

        {offeredRiders.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-2">
            <Radar className="h-3.5 w-3.5 shrink-0 text-amber-300" />
            <span className="text-[10px] font-semibold uppercase tracking-wide text-amber-300">
              Dispatched To:
            </span>
            {offeredRiders.map(({ rider, index }) => (
              <button
                key={rider.id}
                type="button"
                onClick={() => onSelectRider?.(rider.id)}
                className="rounded-full bg-amber-500/20 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-200 ring-1 ring-amber-400/40 transition hover:bg-amber-500/30"
              >
                Offer sent to Rider {index} ({rider.id.slice(0, 10)})
              </button>
            ))}
          </div>
        )}

        <div className="grid grid-cols-3 gap-2 text-[11px]">
          <div className="rounded-lg bg-slate-900/80 p-2">
            <div className="text-[10px] text-slate-500">ETA</div>
            <div className="font-mono font-semibold text-slate-200">
              {etaMinutes !== null ? `${etaMinutes} min` : '—'}
            </div>
          </div>
          <div className="rounded-lg bg-slate-900/80 p-2">
            <div className="text-[10px] text-slate-500">Rider</div>
            <div
              className="truncate font-mono text-slate-200"
              title={riderId || ''}
            >
              {riderId || '—'}
            </div>
          </div>
          <div className="rounded-lg bg-slate-900/80 p-2">
            <div className="text-[10px] text-slate-500">Coords</div>
            <div className="truncate font-mono text-slate-200">
              {riderLoc
                ? `${Number(riderLoc.lat).toFixed(3)},${Number(riderLoc.lng).toFixed(3)}`
                : '—'}
            </div>
          </div>
        </div>
      </div>

      {/* AI Support Q&A */}
      <form
        onSubmit={handleAskSupport}
        className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3"
      >
        <div className="flex items-center gap-1.5">
          <Bot className="h-3.5 w-3.5 text-violet-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
            AI Support Q&amp;A
          </h3>
        </div>
        <div className="flex gap-2">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Where is my order and why is it delayed?"
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-violet-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={!customer || !activeOrder?.id || asking}
            className="inline-flex items-center gap-1 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {asking ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
            Ask Support
          </button>
        </div>

        {supportResp && (
          <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-900/80 p-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10px] font-semibold uppercase text-slate-400">
                Delay Classification
              </span>
              <span
                className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ring-1 ${
                  DELAY_BADGE_STYLES[supportResp.delay_classification] ||
                  'bg-slate-800 text-slate-300 ring-slate-700'
                }`}
              >
                {supportResp.delay_classification}
              </span>
            </div>
            <p className="text-xs leading-relaxed text-slate-200">
              {supportResp.answer}
            </p>
          </div>
        )}
      </form>
    </section>
  );
}
