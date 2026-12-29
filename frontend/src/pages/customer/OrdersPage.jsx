import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Package } from 'lucide-react';
import { fetchOrders } from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { formatCurrency } from '../../utils/location.js';
import CustomerNavbar from '../../components/CustomerNavbar.jsx';

const STATUS_STYLE = {
  PLACED: 'bg-sky-50 text-sky-700 ring-sky-200',
  ACCEPTED: 'bg-amber-50 text-amber-700 ring-amber-200',
  READY: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
  PICKED_UP: 'bg-violet-50 text-violet-700 ring-violet-200',
  DELIVERED: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  CANCELLED: 'bg-rose-50 text-rose-700 ring-rose-200',
};

export default function OrdersPage() {
  const { token } = useAuth();
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    fetchOrders(token)
      .then((list) => {
        if (active) setOrders(list || []);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <CustomerNavbar />

      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <h1 className="text-2xl font-extrabold text-slate-900">Your Orders</h1>

        {loading ? (
          <div className="mt-6 space-y-3">
            {[1, 2, 3].map((n) => (
              <div key={n} className="h-24 animate-pulse rounded-2xl bg-slate-200" />
            ))}
          </div>
        ) : orders.length === 0 ? (
          <div className="mt-6 rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
            <Package className="mx-auto h-9 w-9 text-slate-300" />
            <p className="mt-3 text-sm font-bold text-slate-800">No orders yet</p>
            <Link
              to="/"
              className="mt-4 inline-flex rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white hover:bg-rose-700"
            >
              Order Now
            </Link>
          </div>
        ) : (
          <div className="mt-6 space-y-3">
            {orders.map((order) => (
              <Link
                key={order.id}
                to={`/orders/${order.id}`}
                className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-rose-300 hover:shadow-md"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-slate-900">
                      {order.id}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ring-1 ${
                        STATUS_STYLE[order.status] || 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      {order.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500">
                    Total {formatCurrency(order.total)} · Payment{' '}
                    <span className="font-semibold">{order.payment_status}</span>
                  </p>
                </div>
                <span className="inline-flex items-center gap-1 text-xs font-bold text-rose-600">
                  Track Order <ArrowRight className="h-3.5 w-3.5" />
                </span>
              </Link>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
