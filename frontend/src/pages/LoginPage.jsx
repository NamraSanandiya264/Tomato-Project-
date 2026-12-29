import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bike, ChefHat, Loader2, ShoppingBag, Terminal } from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';

const ROLE_HOME = {
  customer: '/',
  rider: '/rider',
  restaurant: '/restaurant',
};

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const user = await login(email.trim(), password);
      navigate(ROLE_HOME[user.role] || '/', { replace: true });
    } catch (err) {
      setError(err?.message || 'Unable to sign in. Please check your credentials.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-gradient-to-br from-rose-50 via-white to-amber-50 px-4 py-10 text-slate-900">
      <div className="w-full max-w-md overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-xl">
        <div className="bg-gradient-to-r from-rose-600 to-orange-500 px-6 py-7 text-white">
          <div className="flex items-center gap-2.5">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/20 text-xl font-black backdrop-blur">
              T
            </span>
            <div>
              <h1 className="text-2xl font-extrabold tracking-tight">tomato.</h1>
              <p className="text-xs text-rose-100">
                Real-time ordering, dispatch &amp; live delivery tracking
              </p>
            </div>
          </div>
          <div className="mt-5 flex gap-2 text-[11px] font-medium text-white/90">
            <span className="inline-flex items-center gap-1 rounded-full bg-white/15 px-2.5 py-1">
              <ShoppingBag className="h-3 w-3" /> Customers
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-white/15 px-2.5 py-1">
              <Bike className="h-3 w-3" /> Riders
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-white/15 px-2.5 py-1">
              <ChefHat className="h-3 w-3" /> Restaurants
            </span>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6">
          <div>
            <h2 className="text-lg font-bold text-slate-900">Welcome back</h2>
            <p className="text-xs text-slate-500">
              Sign in to continue to your Tomato Live dashboard.
            </p>
          </div>

          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs font-medium text-rose-700">
              {error}
            </div>
          )}

          <div>
            <label className="text-xs font-semibold text-slate-700">Email</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2.5 text-sm text-slate-900 focus:border-rose-500 focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label className="text-xs font-semibold text-slate-700">Password</label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter your password"
              className="mt-1 w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2.5 text-sm text-slate-900 focus:border-rose-500 focus:bg-white focus:outline-none"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-rose-700 disabled:opacity-60"
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {loading ? 'Signing in...' : 'Sign In'}
          </button>

          <p className="text-center text-xs text-slate-600">
            New to Tomato Live?{' '}
            <Link to="/signup" className="font-semibold text-rose-600 hover:underline">
              Create an account
            </Link>
          </p>
        </form>
      </div>

      <Link
        to="/console"
        className="mt-5 inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-slate-800"
      >
        <Terminal className="h-3.5 w-3.5" />
        Open Legacy Ops Demo Console (/console)
      </Link>
    </div>
  );
}
