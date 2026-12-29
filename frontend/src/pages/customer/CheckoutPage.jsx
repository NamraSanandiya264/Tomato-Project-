import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  CreditCard,
  Loader2,
  MapPin,
  ShoppingBag,
} from 'lucide-react';
import { checkoutPayment, createOrder } from '../../api/client.js';
import { useAuth } from '../../context/AuthContext.jsx';
import { useCart } from '../../context/CartContext.jsx';
import { formatCurrency } from '../../utils/location.js';
import CustomerNavbar from '../../components/CustomerNavbar.jsx';

export default function CheckoutPage() {
  const { token } = useAuth();
  const { restaurant, items, total, clearCart } = useCart();
  const navigate = useNavigate();

  const [location, setLocation] = useState(null);
  const [locating, setLocating] = useState(false);
  const [locationError, setLocationError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  function handleShareLocation() {
    if (!navigator.geolocation) {
      setLocationError('Geolocation is not supported by your browser.');
      return;
    }
    setLocating(true);
    setLocationError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocation({
          lat: Number(pos.coords.latitude.toFixed(6)),
          lng: Number(pos.coords.longitude.toFixed(6)),
        });
        setLocating(false);
      },
      (err) => {
        setLocationError(
          err.code === err.PERMISSION_DENIED
            ? 'Location permission denied. Please allow location access in your browser.'
            : 'Unable to fetch your live location. Please try again.',
        );
        setLocating(false);
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 },
    );
  }

  async function handlePlaceAndPay(e) {
    e.preventDefault();
    if (!restaurant || items.length === 0) return;
    if (!location) {
      setError('Please share your live delivery location before placing the order.');
      return;
    }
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
          delivery_location: { lat: location.lat, lng: location.lng },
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

            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <MapPin className="h-4 w-4 text-rose-600" />
                  <h2 className="text-sm font-bold text-slate-900">
                    Delivery Location
                  </h2>
                </div>
                {location && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-700">
                    <CheckCircle2 className="h-3 w-3" /> Captured
                  </span>
                )}
              </div>

              <button
                type="button"
                disabled={locating}
                onClick={handleShareLocation}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-600 transition hover:bg-rose-100 disabled:opacity-60"
              >
                {locating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <MapPin className="h-4 w-4" />
                )}
                {locating
                  ? 'Getting your live location...'
                  : location
                    ? 'Update Live Location'
                    : 'Share Live Location'}
              </button>

              {location && (
                <p className="text-center font-mono text-xs text-slate-600">
                  {location.lat}, {location.lng}
                </p>
              )}

              {locationError && (
                <p className="text-xs font-medium text-rose-600">
                  {locationError}
                </p>
              )}
            </div>

            <button
              type="submit"
              disabled={submitting || !location}
              className="inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-emerald-600 px-5 py-3.5 text-sm font-extrabold text-white shadow-md transition hover:bg-emerald-700 disabled:opacity-50"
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
