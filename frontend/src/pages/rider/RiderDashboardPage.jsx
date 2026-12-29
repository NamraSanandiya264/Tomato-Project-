import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Bike,
  CheckCircle2,
  Loader2,
  LogOut,
  MapPin,
  Navigation,
  Power,
  Radar,
  RefreshCw,
  Terminal,
} from 'lucide-react';
import {
  acceptRiderOffer,
  fetchRiderOrders,
  getRiderOffers,
  sendRiderLocation,
  updateOrderStatus,
} from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { formatCurrency } from '../../utils/location.js';

export default function RiderDashboardPage() {
  const { user, token, logout, refreshProfile } = useAuth();
  const navigate = useNavigate();

  const [online, setOnline] = useState(false);
  const [location, setLocation] = useState(null);
  const [locating, setLocating] = useState(false);
  const [pinging, setPinging] = useState(false);
  const [lastPingAt, setLastPingAt] = useState(null);

  const [offers, setOffers] = useState([]);
  const [orders, setOrders] = useState([]);
  const [tab, setTab] = useState('offers');
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState(null);

  const fetchBrowserLocationAndPing = useCallback(async () => {
    if (!user?.id || !token) return;
    if (!navigator.geolocation) {
      setError('Geolocation is not supported by your browser.');
      return;
    }

    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const next = {
          lat: Number(pos.coords.latitude.toFixed(6)),
          lng: Number(pos.coords.longitude.toFixed(6)),
        };
        setLocation(next);
        setLocating(false);
        setPinging(true);
        try {
          await sendRiderLocation(user.id, next.lat, next.lng, token);
          setLastPingAt(new Date().toLocaleTimeString());
          setError(null);
        } catch (err) {
          setError(err?.message || 'GPS ping failed.');
        } finally {
          setPinging(false);
        }
      },
      (err) => {
        setLocating(false);
        setError(
          err.code === err.PERMISSION_DENIED
            ? 'Location permission denied. Please allow location access in your browser.'
            : 'Unable to fetch your live location. Please try again.',
        );
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 5000 },
    );
  }, [user?.id, token]);

  const loadOffers = useCallback(async () => {
    if (!user?.id || !token) return;
    try {
      const data = await getRiderOffers(user.id, token);
      setOffers(data?.offers || []);
    } catch {
      // Ignore transient poll errors
    }
  }, [user?.id, token]);

  const loadOrders = useCallback(async () => {
    if (!user?.id || !token) return;
    try {
      const list = await fetchRiderOrders(user.id, token);
      setOrders(list || []);
    } catch {
      // Ignore transient poll errors
    }
  }, [user?.id, token]);

  useEffect(() => {
    loadOrders();
    loadOffers();
  }, [loadOrders, loadOffers]);

  // 5s live GPS heartbeat + 3s offer poll when online
  useEffect(() => {
    if (!online) return undefined;
    fetchBrowserLocationAndPing();
    loadOffers();
    const pingTimer = setInterval(() => fetchBrowserLocationAndPing(), 5000);
    const offerTimer = setInterval(() => loadOffers(), 3000);
    return () => {
      clearInterval(pingTimer);
      clearInterval(offerTimer);
    };
  }, [online, fetchBrowserLocationAndPing, loadOffers]);

  async function handleAccept(offer) {
    setBusyId(offer.offer_id);
    setError(null);
    try {
      await acceptRiderOffer(user.id, offer.offer_id, token);
      await Promise.all([loadOffers(), loadOrders(), refreshProfile()]);
      setTab('active');
    } catch (err) {
      setError(err?.message || 'Offer could not be accepted.');
      loadOffers();
    } finally {
      setBusyId(null);
    }
  }

  async function handleStatus(orderId, nextStatus) {
    setBusyId(orderId);
    setError(null);
    try {
      await updateOrderStatus(orderId, nextStatus, token);
      await Promise.all([loadOrders(), refreshProfile()]);
    } catch (err) {
      setError(err?.message || `Failed to mark ${nextStatus}.`);
    } finally {
      setBusyId(null);
    }
  }

  const activeOrders = orders.filter(
    (o) => o.status === 'READY' || o.status === 'PICKED_UP',
  );
  const completedOrders = orders.filter((o) => o.status === 'DELIVERED');

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900/95 backdrop-blur">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/20 text-emerald-400 ring-1 ring-emerald-500/30">
              <Bike className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-extrabold tracking-tight">
                Tomato Partner · {user?.name || 'Rider'}
              </h1>
              <p className="font-mono text-[11px] text-slate-400">
                {user?.id} · Capacity {user?.active_order_count ?? activeOrders.length}/
                {user?.capacity ?? 2}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setOnline((prev) => !prev)}
              className={`inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-xs font-extrabold transition ${
                online
                  ? 'bg-emerald-500 text-slate-950 shadow-lg shadow-emerald-500/20'
                  : 'bg-slate-800 text-slate-300 ring-1 ring-slate-700 hover:bg-slate-700'
              }`}
            >
              <Power className="h-3.5 w-3.5" />
              {online ? 'ONLINE' : 'GO ONLINE'}
            </button>
            <Link
              to="/console"
              title="Demo Console"
              className="rounded-lg p-2 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
            >
              <Terminal className="h-4 w-4" />
            </Link>
            <button
              type="button"
              onClick={() => {
                logout();
                navigate('/login');
              }}
              className="rounded-lg p-2 text-slate-400 hover:bg-rose-500/20 hover:text-rose-300"
              title="Sign out"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6">
        {error && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            {error}
          </div>
        )}

        {/* Live Geolocation Heartbeat */}
        <section className="rounded-2xl border border-slate-800 bg-slate-900 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-slate-400">
              <Navigation className="h-4 w-4 text-sky-400" />
              Live GPS Location
            </div>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                online
                  ? 'bg-emerald-500/15 text-emerald-300'
                  : 'bg-slate-800 text-slate-400'
              }`}
            >
              {online ? 'Auto-pinging every 5s' : 'Heartbeat paused'}
            </span>
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/70 px-4 py-3">
            <div className="flex items-center gap-2.5">
              <MapPin className="h-4 w-4 shrink-0 text-emerald-400" />
              {location ? (
                <div>
                  <div className="font-mono text-xs font-semibold text-slate-100">
                    {location.lat}, {location.lng}
                  </div>
                  <div className="text-[10px] text-slate-500">
                    {lastPingAt ? `Last ping sent at ${lastPingAt}` : 'Location captured'}
                  </div>
                </div>
              ) : (
                <span className="text-xs text-slate-400">
                  No live location shared yet.
                </span>
              )}
            </div>

            <button
              type="button"
              disabled={locating || pinging}
              onClick={fetchBrowserLocationAndPing}
              className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2 text-xs font-bold text-white transition hover:bg-sky-500 disabled:opacity-60"
            >
              {locating || pinging ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <MapPin className="h-3.5 w-3.5" />
              )}
              {locating
                ? 'Locating...'
                : pinging
                  ? 'Pinging...'
                  : 'Share Live Location'}
            </button>
          </div>
        </section>

        {/* Tabs */}
        <div className="flex gap-2">
          {[
            { id: 'offers', label: `Offers (${offers.length})` },
            { id: 'active', label: `Active (${activeOrders.length})` },
            { id: 'history', label: `Completed (${completedOrders.length})` },
          ].map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={`rounded-full px-4 py-2 text-xs font-bold transition ${
                tab === item.id
                  ? 'bg-emerald-500 text-slate-950'
                  : 'bg-slate-900 text-slate-400 ring-1 ring-slate-800 hover:text-slate-200'
              }`}
            >
              {item.label}
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              loadOffers();
              loadOrders();
            }}
            className="ml-auto inline-flex items-center gap-1 rounded-full bg-slate-900 px-3 py-2 text-xs font-medium text-slate-300 ring-1 ring-slate-800 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>

        {/* Tab Body */}
        {tab === 'offers' && (
          <div className="space-y-3">
            {offers.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/60 p-10 text-center">
                <Radar className="mx-auto h-8 w-8 text-slate-600" />
                <p className="mt-2 text-sm font-semibold text-slate-300">
                  {online
                    ? 'Listening for nearby orders...'
                    : 'Go online to start receiving delivery offers'}
                </p>
              </div>
            ) : (
              offers.map((offer) => (
                <div
                  key={offer.offer_id}
                  className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4"
                >
                  <div>
                    <span className="rounded-full bg-amber-500 px-2 py-0.5 text-[10px] font-black uppercase text-slate-950">
                      New Delivery Offer
                    </span>
                    <div className="mt-2 font-mono text-sm font-bold text-slate-100">
                      Order: {offer.order_id}
                    </div>
                    <div className="font-mono text-xs text-slate-400">
                      Offer: {offer.offer_id}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={busyId === offer.offer_id}
                    onClick={() => handleAccept(offer)}
                    className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-5 py-3 text-sm font-extrabold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
                  >
                    {busyId === offer.offer_id && (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    )}
                    Accept Delivery
                  </button>
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'active' && (
          <div className="space-y-3">
            {activeOrders.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/60 p-10 text-center text-sm text-slate-400">
                No active deliveries right now.
              </div>
            ) : (
              activeOrders.map((order) => (
                <div
                  key={order.id}
                  className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900 p-4"
                >
                  <div className="space-y-1">
                    <div className="font-mono text-sm font-bold text-slate-100">
                      {order.id}
                    </div>
                    <div className="text-xs text-slate-400">
                      Status:{' '}
                      <span className="font-bold text-amber-300">{order.status}</span>{' '}
                      · Total {formatCurrency(order.total)}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    {order.status === 'READY' && (
                      <button
                        type="button"
                        disabled={busyId === order.id}
                        onClick={() => handleStatus(order.id, 'PICKED_UP')}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2.5 text-xs font-extrabold text-white hover:bg-sky-500 disabled:opacity-50"
                      >
                        {busyId === order.id && (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        )}
                        Mark PICKED_UP
                      </button>
                    )}
                    {order.status === 'PICKED_UP' && (
                      <button
                        type="button"
                        disabled={busyId === order.id}
                        onClick={() => handleStatus(order.id, 'DELIVERED')}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2.5 text-xs font-extrabold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
                      >
                        {busyId === order.id && (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        )}
                        Mark DELIVERED
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {tab === 'history' && (
          <div className="space-y-2.5">
            {completedOrders.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/60 p-10 text-center text-sm text-slate-400">
                Completed deliveries will appear here.
              </div>
            ) : (
              completedOrders.map((order) => (
                <div
                  key={order.id}
                  className="flex items-center justify-between rounded-2xl border border-slate-800 bg-slate-900 p-4"
                >
                  <div className="flex items-center gap-2.5">
                    <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    <div>
                      <div className="font-mono text-xs font-bold text-slate-200">
                        {order.id}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        Delivered · {formatCurrency(order.total)}
                      </div>
                    </div>
                  </div>
                  <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[10px] font-bold text-emerald-300">
                    DONE
                  </span>
                </div>
              ))
            )}
          </div>
        )}
      </main>
    </div>
  );
}
