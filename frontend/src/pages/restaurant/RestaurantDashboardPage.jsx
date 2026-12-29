import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ChefHat,
  Loader2,
  LogOut,
  RefreshCw,
  Terminal,
} from 'lucide-react';
import { fetchOrders, updateOrderStatus } from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { formatCurrency } from '../../utils/location.js';

const COLUMNS = [
  { status: 'PLACED', title: 'New Orders', color: 'border-sky-400/50 text-sky-300' },
  { status: 'ACCEPTED', title: 'Preparing', color: 'border-amber-400/50 text-amber-300' },
  { status: 'READY', title: 'Ready for Pickup', color: 'border-emerald-400/50 text-emerald-300' },
  { status: 'DONE', title: 'Dispatched / Done', color: 'border-slate-700 text-slate-400' },
];

export default function RestaurantDashboardPage() {
  const { user, token, logout } = useAuth();
  const navigate = useNavigate();

  const [orders, setOrders] = useState([]);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState(null);

  const loadOrders = useCallback(async () => {
    if (!token) return;
    try {
      const list = await fetchOrders(token);
      setOrders(list || []);
    } catch (err) {
      setError(err?.message || 'Failed to load orders.');
    }
  }, [token]);

  useEffect(() => {
    loadOrders();
    const timer = setInterval(loadOrders, 4000);
    return () => clearInterval(timer);
  }, [loadOrders]);

  async function handleAction(orderId, nextStatus) {
    setBusyId(orderId);
    setError(null);
    try {
      await updateOrderStatus(orderId, nextStatus, token);
      await loadOrders();
    } catch (err) {
      setError(err?.message || `Failed to move order to ${nextStatus}.`);
    } finally {
      setBusyId(null);
    }
  }

  function ordersForColumn(colStatus) {
    if (colStatus === 'DONE') {
      return orders.filter((o) =>
        ['PICKED_UP', 'DELIVERED', 'CANCELLED'].includes(o.status),
      );
    }
    return orders.filter((o) => o.status === colStatus);
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-900/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-500/20 text-amber-400 ring-1 ring-amber-500/30">
              <ChefHat className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-extrabold">
                Kitchen Portal · {user?.name || 'Restaurant'}
              </h1>
              <p className="font-mono text-[11px] text-slate-400">{user?.id}</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={loadOrders}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-semibold hover:bg-slate-700"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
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

      <main className="mx-auto max-w-7xl space-y-4 px-4 py-6 sm:px-6">
        {error && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            {error}
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
          {COLUMNS.map((col) => {
            const items = ordersForColumn(col.status);
            return (
              <section
                key={col.status}
                className={`rounded-2xl border-t-2 border-x border-b border-slate-800 bg-slate-900/70 p-3 ${col.color}`}
              >
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-xs font-extrabold uppercase tracking-wide">
                    {col.title}
                  </h2>
                  <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-slate-300">
                    {items.length}
                  </span>
                </div>

                <div className="space-y-2.5 text-slate-100">
                  {items.length === 0 ? (
                    <p className="rounded-xl border border-dashed border-slate-800 p-4 text-center text-[11px] text-slate-500">
                      No orders
                    </p>
                  ) : (
                    items.map((order) => (
                      <div
                        key={order.id}
                        className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/70 p-3"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-mono text-xs font-bold">
                            {order.id}
                          </span>
                          <span className="text-xs font-bold text-emerald-300">
                            {formatCurrency(order.total)}
                          </span>
                        </div>
                        <div className="flex items-center justify-between text-[10px] text-slate-400">
                          <span>Payment: {order.payment_status}</span>
                          <span>{order.status}</span>
                        </div>

                        {order.status === 'PLACED' && (
                          <div className="flex gap-1.5 pt-1">
                            <button
                              type="button"
                              disabled={busyId === order.id}
                              onClick={() => handleAction(order.id, 'ACCEPTED')}
                              className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-amber-600 px-2 py-1.5 text-[11px] font-bold text-white hover:bg-amber-500 disabled:opacity-50"
                            >
                              {busyId === order.id && (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              )}
                              Accept
                            </button>
                            <button
                              type="button"
                              disabled={busyId === order.id}
                              onClick={() => handleAction(order.id, 'CANCELLED')}
                              className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] font-semibold text-rose-300 hover:bg-rose-500/20"
                            >
                              Cancel
                            </button>
                          </div>
                        )}

                        {order.status === 'ACCEPTED' && (
                          <button
                            type="button"
                            disabled={busyId === order.id}
                            onClick={() => handleAction(order.id, 'READY')}
                            className="inline-flex w-full items-center justify-center gap-1 rounded-lg bg-emerald-600 px-2 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-500 disabled:opacity-50"
                          >
                            {busyId === order.id && (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            )}
                            Mark Ready
                          </button>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </section>
            );
          })}
        </div>
      </main>
    </div>
  );
}
