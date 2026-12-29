import React, { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Clock, Star, Utensils } from 'lucide-react';
import { fetchOrders, fetchRestaurants } from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { CATEGORIES, enrichRestaurant } from '../../data/menuCatalog.js';
import CustomerNavbar from '../../components/CustomerNavbar.jsx';

const ACTIVE_STATUSES = new Set(['PLACED', 'ACCEPTED', 'READY', 'PICKED_UP']);

export default function HomePage() {
  const { isAuthenticated, token, user } = useAuth();
  const [restaurants, setRestaurants] = useState([]);
  const [activeOrder, setActiveOrder] = useState(null);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('All');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const list = await fetchRestaurants();
        if (active) {
          setRestaurants((list || []).map(enrichRestaurant));
        }
      } catch {
        if (active) setRestaurants([]);
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!isAuthenticated || user?.role !== 'customer' || !token) return;
    let active = true;
    fetchOrders(token)
      .then((list) => {
        if (!active) return;
        const found = (list || []).find((o) => ACTIVE_STATUSES.has(o.status));
        setActiveOrder(found || null);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [isAuthenticated, user?.role, token]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return restaurants.filter((r) => {
      const matchesCat =
        category === 'All' ||
        r.cuisines.some((c) => c.toLowerCase() === category.toLowerCase());
      const matchesQuery =
        !q ||
        r.name.toLowerCase().includes(q) ||
        r.cuisines.some((c) => c.toLowerCase().includes(q));
      return matchesCat && matchesQuery;
    });
  }, [restaurants, search, category]);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <CustomerNavbar searchValue={search} onSearchChange={setSearch} />

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        {activeOrder && (
          <Link
            to={`/orders/${activeOrder.id}`}
            className="flex items-center justify-between gap-4 rounded-2xl bg-gradient-to-r from-emerald-600 to-teal-600 px-5 py-4 text-white shadow-md transition hover:shadow-lg"
          >
            <div>
              <div className="text-[11px] font-bold uppercase tracking-wider text-emerald-100">
                Active Order · {activeOrder.status}
              </div>
              <div className="mt-0.5 text-sm font-semibold">
                Order <span className="font-mono">{activeOrder.id}</span> is in progress
              </div>
            </div>
            <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-white/20 px-3 py-1.5 text-xs font-bold">
              Track Live <ArrowRight className="h-3.5 w-3.5" />
            </span>
          </Link>
        )}

        <section className="rounded-3xl bg-gradient-to-r from-rose-600 via-rose-500 to-orange-500 px-6 py-8 text-white shadow-sm">
          <p className="text-xs font-bold uppercase tracking-widest text-rose-100">
            Fresh &amp; Fast Delivery
          </p>
          <h1 className="mt-1 text-2xl font-extrabold tracking-tight sm:text-3xl">
            Craving something delicious?
          </h1>
          <p className="mt-1.5 max-w-xl text-sm text-rose-100">
            Order from live restaurants near you and watch your rider arrive in real time via SSE tracking.
          </p>
        </section>

        {/* Category Pills */}
        <div className="flex gap-2 overflow-x-auto pb-1">
          {CATEGORIES.map((cat) => {
            const active = category === cat;
            return (
              <button
                key={cat}
                type="button"
                onClick={() => setCategory(cat)}
                className={`shrink-0 rounded-full px-4 py-1.5 text-xs font-semibold transition ${
                  active
                    ? 'bg-slate-900 text-white shadow-sm'
                    : 'border border-slate-200 bg-white text-slate-700 hover:border-slate-300'
                }`}
              >
                {cat}
              </button>
            );
          })}
        </div>

        {/* Restaurant Grid */}
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-extrabold text-slate-900">
              Restaurants near you
            </h2>
            <span className="text-xs font-medium text-slate-500">
              {filtered.length} open
            </span>
          </div>

          {loading ? (
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {[1, 2, 3].map((n) => (
                <div
                  key={n}
                  className="h-64 animate-pulse rounded-2xl border border-slate-200 bg-white"
                />
              ))}
            </div>
          ) : filtered.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
              <Utensils className="mx-auto h-8 w-8 text-slate-300" />
              <h3 className="mt-3 text-sm font-bold text-slate-800">
                No restaurants found
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                Sign up as a Restaurant account or seed demo actors in{' '}
                <Link to="/console" className="font-semibold text-rose-600 hover:underline">
                  /console
                </Link>
                .
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {filtered.map((rest) => (
                <Link
                  key={rest.id}
                  to={`/restaurants/${rest.id}`}
                  state={{ restaurant: rest }}
                  className="group overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
                >
                  <div
                    className={`relative flex h-36 items-end bg-gradient-to-br ${rest.gradient} p-4 text-white`}
                  >
                    <span className="rounded-lg bg-black/30 px-2.5 py-1 text-xs font-extrabold backdrop-blur">
                      {rest.offer}
                    </span>
                  </div>
                  <div className="space-y-1.5 p-4">
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="truncate text-base font-bold text-slate-900 group-hover:text-rose-600">
                        {rest.name}
                      </h3>
                      <span className="inline-flex shrink-0 items-center gap-0.5 rounded-md bg-emerald-600 px-1.5 py-0.5 text-[11px] font-bold text-white">
                        {rest.rating}
                        <Star className="h-2.5 w-2.5 fill-white" />
                      </span>
                    </div>
                    <p className="truncate text-xs text-slate-500">
                      {rest.cuisines.join(', ')}
                    </p>
                    <div className="flex items-center justify-between pt-1 text-xs font-medium text-slate-600">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3.5 w-3.5 text-slate-400" />
                        {rest.eta}
                      </span>
                      <span>{rest.costForTwo}</span>
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
