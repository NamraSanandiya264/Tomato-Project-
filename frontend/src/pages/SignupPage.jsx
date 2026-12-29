import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Bike,
  CheckCircle2,
  ChefHat,
  Loader2,
  MapPin,
  ShoppingBag,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';

const ROLES = [
  { id: 'customer', label: 'Customer', desc: 'Order & track food', icon: ShoppingBag },
  { id: 'rider', label: 'Rider', desc: 'Deliver & earn', icon: Bike },
  { id: 'restaurant', label: 'Restaurant', desc: 'Manage kitchen', icon: ChefHat },
];

const ROLE_HOME = {
  customer: '/',
  rider: '/rider',
  restaurant: '/restaurant',
};

const DEFAULT_RIDER_CAPACITY = 2;

export default function SignupPage() {
  const { register } = useAuth();
  const navigate = useNavigate();

  const [role, setRole] = useState('customer');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [location, setLocation] = useState(null);
  const [locating, setLocating] = useState(false);
  const [locationError, setLocationError] = useState(null);
  const [loading, setLoading] = useState(false);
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
            ? 'Location permission denied. Please allow access in your browser.'
            : 'Unable to fetch your live location. Please try again.',
        );
        setLocating(false);
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 },
    );
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError(null);

    if (role === 'restaurant' && !location) {
      setError('Please share your restaurant live location before signing up.');
      return;
    }

    setLoading(true);
    try {
      const payload = {
        name: name.trim(),
        email: email.trim(),
        password,
        role,
      };
      if (role === 'rider') {
        payload.capacity = DEFAULT_RIDER_CAPACITY;
      }
      if (role === 'restaurant' && location) {
        payload.lat = location.lat;
        payload.lng = location.lng;
      }
      const user = await register(payload);
      navigate(ROLE_HOME[user.role] || '/', { replace: true });
    } catch (err) {
      setError(err?.message || 'Registration failed. Please try again.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-gradient-to-br from-rose-50 via-white to-amber-50 px-4 py-10 text-slate-900">
      <div className="w-full max-w-lg overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-xl">
        <div className="bg-gradient-to-r from-rose-600 to-orange-500 px-6 py-6 text-white">
          <Link to="/" className="text-2xl font-extrabold tracking-tight">
            tomato.
          </Link>
          <p className="mt-1 text-xs text-rose-100">
            Create a customer, rider partner, or restaurant account.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6">
          <div>
            <label className="text-xs font-semibold text-slate-700">
              I want to join as
            </label>
            <div className="mt-2 grid grid-cols-3 gap-2">
              {ROLES.map((item) => {
                const Icon = item.icon;
                const active = role === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setRole(item.id);
                      setError(null);
                    }}
                    className={`rounded-xl border p-3 text-left transition ${
                      active
                        ? 'border-rose-500 bg-rose-50 text-rose-700 ring-1 ring-rose-500/30'
                        : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-300'
                    }`}
                  >
                    <Icon
                      className={`h-4 w-4 ${active ? 'text-rose-600' : 'text-slate-400'}`}
                    />
                    <div className="mt-1.5 text-xs font-bold">{item.label}</div>
                    <div className="text-[10px] opacity-75">{item.desc}</div>
                  </button>
                );
              })}
            </div>
          </div>

          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs font-medium text-rose-700">
              {error}
            </div>
          )}

          <div>
            <label className="text-xs font-semibold text-slate-700">
              {role === 'restaurant' ? 'Restaurant Name' : 'Full Name'}
            </label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={role === 'restaurant' ? 'Pizza Point' : 'Aarav Patel'}
              className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2.5 text-sm focus:border-rose-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="text-xs font-semibold text-slate-700">Email</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2.5 text-sm focus:border-rose-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700">
                Password
              </label>
              <input
                type="password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Min 6 characters"
                className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2.5 text-sm focus:border-rose-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          {role === 'restaurant' && (
            <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center justify-between gap-2">
                <label className="text-xs font-semibold text-slate-700">
                  Restaurant Location
                </label>
                {location && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                    <CheckCircle2 className="h-3 w-3" /> Captured
                  </span>
                )}
              </div>

              <button
                type="button"
                disabled={locating}
                onClick={handleShareLocation}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-rose-200 bg-white px-3 py-2.5 text-xs font-bold text-rose-600 transition hover:bg-rose-50 disabled:opacity-60"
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
                <p className="text-center font-mono text-[11px] text-slate-600">
                  {location.lat}, {location.lng}
                </p>
              )}

              {locationError && (
                <p className="text-xs font-medium text-rose-600">
                  {locationError}
                </p>
              )}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-rose-700 disabled:opacity-60"
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {loading
              ? 'Creating account...'
              : `Join as ${ROLES.find((r) => r.id === role)?.label}`}
          </button>

          <p className="text-center text-xs text-slate-600">
            Already have an account?{' '}
            <Link
              to="/login"
              className="font-semibold text-rose-600 hover:underline"
            >
              Sign in
            </Link>
          </p>
        </form>
      </div>
    </div>
  );
}
