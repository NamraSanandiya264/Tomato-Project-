import React, { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { ArrowLeft, Minus, Plus, ShoppingBag, Star } from 'lucide-react';
import { fetchRestaurants } from '../../api/client.js';
import { useCart } from '../../context/CartContext.jsx';
import { enrichRestaurant, getMenuForRestaurant } from '../../data/menuCatalog.js';
import { formatCurrency } from '../../utils/location.js';
import CustomerNavbar from '../../components/CustomerNavbar.jsx';

export default function RestaurantMenuPage() {
  const { id } = useParams();
  const location = useLocation();
  const {
    restaurant: cartRestaurant,
    items: cartItems,
    itemCount,
    total,
    addItem,
    decrementItem,
  } = useCart();

  const [restaurant, setRestaurant] = useState(location.state?.restaurant || null);
  const [loading, setLoading] = useState(!location.state?.restaurant);

  useEffect(() => {
    if (restaurant?.id === id) return;
    let active = true;
    setLoading(true);
    fetchRestaurants()
      .then((list) => {
        if (!active) return;
        const found = (list || []).find((r) => r.id === id);
        setRestaurant(found ? enrichRestaurant(found) : null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [id, restaurant?.id]);

  const menu = useMemo(() => getMenuForRestaurant(id), [id]);

  function getQty(dishName) {
    if (!cartRestaurant || cartRestaurant.id !== id) return 0;
    const found = cartItems.find((i) => i.name === dishName);
    return found ? found.qty : 0;
  }

  return (
    <div className="min-h-screen bg-slate-50 pb-24 text-slate-900">
      <CustomerNavbar />

      <main className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6">
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-rose-600"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to restaurants
        </Link>

        {loading ? (
          <div className="h-36 animate-pulse rounded-2xl bg-slate-200" />
        ) : !restaurant ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
            Restaurant not found.
          </div>
        ) : (
          <>
            <div
              className={`rounded-3xl bg-gradient-to-r ${restaurant.gradient} p-6 text-white shadow-sm`}
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <h1 className="text-2xl font-extrabold tracking-tight">
                    {restaurant.name}
                  </h1>
                  <p className="mt-1 text-xs text-white/90">
                    {restaurant.cuisines?.join(' · ')} · {restaurant.costForTwo}
                  </p>
                  <p className="mt-1 font-mono text-[11px] text-white/75">
                    {restaurant.lat?.toFixed(4)}, {restaurant.lng?.toFixed(4)}
                  </p>
                </div>
                <span className="inline-flex items-center gap-1 rounded-xl bg-white/20 px-3 py-1.5 text-sm font-bold backdrop-blur">
                  {restaurant.rating} <Star className="h-3.5 w-3.5 fill-white" />
                </span>
              </div>
            </div>

            <div className="space-y-3">
              <h2 className="text-base font-extrabold text-slate-900">
                Recommended Menu ({menu.length})
              </h2>
              <div className="divide-y divide-slate-200 overflow-hidden rounded-2xl border border-slate-200 bg-white">
                {menu.map((dish) => {
                  const qty = getQty(dish.name);
                  return (
                    <div
                      key={dish.id}
                      className="flex items-center justify-between gap-4 p-4"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex items-center gap-2">
                          <span
                            className={`flex h-3.5 w-3.5 items-center justify-center rounded-sm border ${
                              dish.veg ? 'border-emerald-600' : 'border-rose-600'
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                dish.veg ? 'bg-emerald-600' : 'bg-rose-600'
                              }`}
                            />
                          </span>
                          <span className="text-sm font-bold text-slate-900">
                            {dish.name}
                          </span>
                        </div>
                        <p className="text-xs font-semibold text-slate-800">
                          {formatCurrency(dish.price)}
                        </p>
                        <p className="text-xs text-slate-500">{dish.description}</p>
                      </div>

                      {qty === 0 ? (
                        <button
                          type="button"
                          onClick={() => addItem(restaurant, dish)}
                          className="shrink-0 rounded-xl border border-rose-200 bg-rose-50 px-5 py-2 text-xs font-extrabold text-rose-600 transition hover:bg-rose-600 hover:text-white"
                        >
                          ADD
                        </button>
                      ) : (
                        <div className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-rose-600 px-2 py-1.5 text-white shadow-sm">
                          <button
                            type="button"
                            onClick={() => decrementItem(dish.name)}
                            className="rounded p-0.5 hover:bg-white/20"
                          >
                            <Minus className="h-3.5 w-3.5" />
                          </button>
                          <span className="min-w-[16px] text-center text-xs font-bold">
                            {qty}
                          </span>
                          <button
                            type="button"
                            onClick={() => addItem(restaurant, dish)}
                            className="rounded p-0.5 hover:bg-white/20"
                          >
                            <Plus className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </>
        )}
      </main>

      {itemCount > 0 && (
        <div className="fixed inset-x-0 bottom-4 z-40 mx-auto max-w-4xl px-4">
          <Link
            to="/checkout"
            className="flex items-center justify-between rounded-2xl bg-emerald-600 px-5 py-3.5 text-white shadow-xl transition hover:bg-emerald-700"
          >
            <div className="flex items-center gap-2 text-sm font-bold">
              <ShoppingBag className="h-4 w-4" />
              <span>
                {itemCount} item{itemCount === 1 ? '' : 's'} · {formatCurrency(total)}
              </span>
            </div>
            <span className="text-xs font-extrabold uppercase tracking-wide">
              View Cart →
            </span>
          </Link>
        </div>
      )}
    </div>
  );
}
