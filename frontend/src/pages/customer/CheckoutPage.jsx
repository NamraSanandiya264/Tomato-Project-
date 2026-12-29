import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CreditCard, Loader2, MapPin, ShoppingBag } from 'lucide-react';
import { checkoutPayment, createOrder } from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { useCart } from '../../context/CartContext.jsx';
import { formatCurrency } from '../../utils/location.js';
import CustomerNavbar from '../../components/CustomerNavbar.jsx';

export default function CheckoutPage() {
  const { token } = useAuth();
  const { restaurant, items, total, clearCart } = useCart();
  const navigate = useNavigate();

  const [lat, setLat] = useState(23.03);
  const [lng, setLng] = useState(72.58);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  async function handlePlaceAndPay(e) {
    e.preventDefault();
    if (!restaurant || items.length === 0) return;
    setSubmitting(true);
    setError(null);
    try {
      const idempotencyKey =
        typeof crypto !== 'undefined' && crypto.randomUUID
          ? crypto.randomUUID()
          : `chk-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

      const order = await createOrder(
        {
          restaurant_id: restaurant.id,
          items: items.map(({ name, qty, price }) => ({ name, qty, price })),
          total,
          delivery_location: { lat: Number(lat), lng: Number(lng) },
        },
        token,
        idempotencyKey,
      );
      await checkoutPayment(order.id, token);
      clearCart();
      navigate(`/orders/${order.id}`, { replace: true });
    } catch (err) {
      setError(err?.message || 'Checkout failed. Please try again.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <CustomerNavbar />

      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6">
        <h1 className="text-2xl font-extrabold text-slate-900">Checkout</h1>

        {items.length === 0 || !restaurant ? (
          <div className="mt-6 rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
            <ShoppingBag className="mx-auto h-9 w-9 text-slate-300" />
            <h2 className="mt-3 text-sm font-bold text-slate-800">
              Your cart is empty
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Add delicious dishes from a restaurant to place an order.
            </p>
            <Link
              to="/"
              className="mt-4 inline-flex rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white hover:bg-rose-700"
            >
              Browse Restaurants
            </Link>
          </div>
        ) : (
          <form onSubmit={handlePlaceAndPay} className="mt-6 space-y-5">
            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700">
                {error}
              </div>
            )}

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <h2 className="text-sm font-bold text-slate-900">
                Order from {restaurant.name}
              </h2>
              <div className="mt-3 divide-y divide-slate-100">
                {items.map((item) => (
                  <div
                    key={item.name}
                    className="flex items-center justify-between py-2.5 text-sm"
                  >
                    <div>
                      <span className="font-semibold text-slate-900">
                        {item.name}
                      </span>
                      <span className="ml-2 text-xs text-slate-500">
                        × {item.qty}
                      </span>
                    </div>
                    <span className="font-mono text-xs font-semibold text-slate-800">
                      {formatCurrency(item.price * item.qty)}
                    </span>
                  </div>
                ))}
              </div>
              <div className="mt-3 flex items-center justify-between border-t border-slate-200 pt-3 text-base font-extrabold">
                <span>Total to Pay</span>
                <span className="text-emerald-700">{formatCurrency(total)}</span>
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center gap-2">
                <MapPin className="h-4 w-4 text-rose-600" />
                <h2 className="text-sm font-bold text-slate-900">
                  Delivery Location (WGS84 Coordinates)
                </h2>
              </div>
              <div className="mt-3 grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-medium text-slate-600">
                    Latitude
                  </label>
                  <input
                    type="number"
                    step="0.0001"
                    required
                    value={lat}
                    onChange={(e) => setLat(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono text-xs focus:border-rose-500 focus:bg-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">
                    Longitude
                  </label>
                  <input
                    type="number"
                    step="0.0001"
                    required
                    value={lng}
                    onChange={(e) => setLng(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-mono text-xs focus:border-rose-500 focus:bg-white focus:outline-none"
                  />
                </div>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-emerald-600 px-5 py-3.5 text-sm font-extrabold text-white shadow-md transition hover:bg-emerald-700 disabled:opacity-60"
            >
              {submitting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CreditCard className="h-4 w-4" />
              )}
              {submitting
                ? 'Placing order & confirming payment...'
                : `Pay ${formatCurrency(total)} & Place Order`}
            </button>
          </form>
        )}
      </main>
    </div>
  );
}
