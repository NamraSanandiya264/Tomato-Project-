import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Bike,
  Bot,
  CheckCircle2,
  Loader2,
  MapPin,
  Radio,
  Send,
} from 'lucide-react';
import {
  askSupport,
  getOrder,
  streamOrderTracking,
} from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { formatCurrency } from '../../utils/location.js';
import CustomerNavbar from '../../components/CustomerNavbar.jsx';

const STEPS = ['PLACED', 'ACCEPTED', 'READY', 'PICKED_UP', 'DELIVERED'];

const DELAY_BADGE = {
  NONE: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  PAYMENT_PENDING: 'bg-amber-50 text-amber-700 ring-amber-200',
  RESTAURANT_PREP_DELAY: 'bg-orange-50 text-orange-700 ring-orange-200',
  DISPATCH_WAITING_FOR_RIDER: 'bg-sky-50 text-sky-700 ring-sky-200',
  TRANSIT_DELAY: 'bg-rose-50 text-rose-700 ring-rose-200',
};

export default function OrderTrackingPage() {
  const { id } = useParams();
  const { token } = useAuth();

  const [order, setOrder] = useState(null);
  const [tracking, setTracking] = useState({
    status: null,
    eta_minutes: null,
    rider_id: null,
    rider_location: null,
    connected: false,
  });
  const [error, setError] = useState(null);

  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [supportResp, setSupportResp] = useState(null);

  useEffect(() => {
    let active = true;
    getOrder(id, token)
      .then((data) => {
        if (!active) return;
        setOrder(data);
        setTracking((prev) => ({
          ...prev,
          status: data.status,
          rider_id: data.assigned_rider_id,
          eta_minutes: data.eta_minutes ?? null,
        }));
      })
      .catch((err) => {
        if (active) setError(err?.message || 'Unable to load order.');
      });
    return () => {
      active = false;
    };
  }, [id, token]);

  useEffect(() => {
    if (!id || !token) return undefined;
    const controller = new AbortController();
    streamOrderTracking(id, token, {
      signal: controller.signal,
      onOpen: () => setTracking((prev) => ({ ...prev, connected: true })),
      onEvent: ({ event, data }) => {
        if (!data || typeof data !== 'object') return;
        setTracking((prev) => ({
          ...prev,
          connected: true,
          status: data.status ?? prev.status,
          eta_minutes:
            data.eta_minutes !== undefined ? data.eta_minutes : prev.eta_minutes,
          rider_id: data.rider_id ?? prev.rider_id,
          rider_location:
            event === 'location' &&
            data.lat !== undefined &&
            data.lng !== undefined
              ? { lat: data.lat, lng: data.lng }
              : prev.rider_location,
        }));
        setOrder((prev) =>
          prev
            ? {
                ...prev,
                status: data.status ?? prev.status,
                assigned_rider_id: data.rider_id ?? prev.assigned_rider_id,
              }
            : prev,
        );
      },
      onError: () => setTracking((prev) => ({ ...prev, connected: false })),
    });
    return () => controller.abort();
  }, [id, token]);

  async function handleAsk(e) {
    e.preventDefault();
    const text = question.trim() || 'Where is my order and why is it delayed?';
    setAsking(true);
    try {
      const resp = await askSupport(id, text, token);
      setSupportResp(resp);
    } catch (err) {
      setError(err?.message || 'Support request failed.');
    } finally {
      setAsking(false);
    }
  }

  const status = tracking.status || order?.status || 'PLACED';
  const activeIdx = STEPS.indexOf(status);
  const isCancelled = status === 'CANCELLED';

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <CustomerNavbar />

      <main className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6">
        <Link
          to="/orders"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-rose-600"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> All Orders
        </Link>

        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700">
            {error}
          </div>
        )}

        {/* Live Hero Card */}
        <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="font-mono text-xs text-slate-500">Order {id}</p>
              <h1 className="mt-0.5 text-2xl font-extrabold text-slate-900">
                {isCancelled
                  ? 'Order Cancelled'
                  : status === 'DELIVERED'
                    ? 'Delivered!'
                    : status === 'PICKED_UP'
                      ? 'Your rider is on the way'
                      : status === 'READY'
                        ? 'Food is ready for pickup'
                        : status === 'ACCEPTED'
                          ? 'Restaurant is preparing your food'
                          : 'Order placed'}
              </h1>
            </div>
            <div className="flex items-center gap-2">
              {tracking.eta_minutes !== null && status !== 'DELIVERED' && !isCancelled && (
                <span className="rounded-full bg-emerald-600 px-3.5 py-1.5 text-xs font-extrabold text-white">
                  ETA {tracking.eta_minutes} min
                </span>
              )}
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold ring-1 ${
                  tracking.connected
                    ? 'bg-emerald-50 text-emerald-700 ring-emerald-200'
                    : 'bg-slate-100 text-slate-500 ring-slate-200'
                }`}
              >
                <Radio className="h-3 w-3" />
                {tracking.connected ? 'Live' : 'Connecting'}
              </span>
            </div>
          </div>

          {!isCancelled && (
            <div className="mt-6 grid grid-cols-5 gap-2">
              {STEPS.map((step, idx) => {
                const done = activeIdx >= idx;
                return (
                  <div key={step} className="space-y-2 text-center">
                    <div
                      className={`h-2 rounded-full transition ${
                        done ? 'bg-emerald-500' : 'bg-slate-200'
                      }`}
                    />
                    <div
                      className={`inline-flex items-center justify-center gap-1 text-[10px] font-bold sm:text-xs ${
                        done ? 'text-emerald-700' : 'text-slate-400'
                      }`}
                    >
                      {done && <CheckCircle2 className="hidden h-3 w-3 sm:inline" />}
                      {step.replace('_', ' ')}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-xl bg-slate-50 p-3.5">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500">
                <Bike className="h-3.5 w-3.5 text-emerald-600" /> Assigned Rider
              </div>
              <div className="mt-1 font-mono text-xs font-bold text-slate-900">
                {tracking.rider_id || 'Finding nearby rider...'}
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-500">
                <MapPin className="h-3.5 w-3.5 text-rose-600" /> Live Coordinates
              </div>
              <div className="mt-1 font-mono text-xs font-bold text-slate-900">
                {tracking.rider_location
                  ? `${Number(tracking.rider_location.lat).toFixed(4)}, ${Number(tracking.rider_location.lng).toFixed(4)}`
                  : 'Waiting for GPS ping'}
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5">
              <div className="text-[11px] font-semibold text-slate-500">
                Order Total
              </div>
              <div className="mt-1 text-sm font-extrabold text-slate-900">
                {order ? formatCurrency(order.total) : '—'}
                {order?.payment_status === 'SUCCEEDED' && (
                  <span className="ml-2 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                    PAID
                  </span>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* Grounded AI Support */}
        <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2">
            <Bot className="h-5 w-5 text-violet-600" />
            <h2 className="text-base font-extrabold text-slate-900">
              AI Order Support
            </h2>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Powered by Gemini 2.5 Flash reading live PostgreSQL status &amp; Redis ETA.
          </p>

          <form onSubmit={handleAsk} className="mt-4 flex gap-2">
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Where is my order and why is it delayed?"
              className="min-w-0 flex-1 rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-sm focus:border-violet-500 focus:bg-white focus:outline-none"
            />
            <button
              type="submit"
              disabled={asking}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-violet-700 disabled:opacity-60"
            >
              {asking ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              Ask
            </button>
          </form>

          {supportResp && (
            <div className="mt-4 space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
                  Delay Classification
                </span>
                <span
                  className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] font-bold ring-1 ${
                    DELAY_BADGE[supportResp.delay_classification] ||
                    'bg-slate-200 text-slate-700'
                  }`}
                >
                  {supportResp.delay_classification}
                </span>
              </div>
              <p className="text-sm leading-relaxed text-slate-800">
                {supportResp.answer}
              </p>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
