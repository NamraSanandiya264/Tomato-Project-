import React from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  LogOut,
  MapPin,
  Package,
  Search,
  ShoppingBag,
  Terminal,
  User,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext.jsx';
import { useCart } from '../context/CartContext.jsx';

export default function CustomerNavbar({ searchValue, onSearchChange }) {
  const { user, isAuthenticated, logout } = useAuth();
  const { itemCount } = useCart();
  const navigate = useNavigate();

  function handleLogout() {
    logout();
    navigate('/login');
  }

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-4">
          <Link to="/" className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-rose-600 text-lg font-black text-white shadow-sm">
              T
            </span>
            <span className="text-xl font-extrabold tracking-tight text-slate-900">
              tomato<span className="text-rose-600">.</span>
            </span>
          </Link>

          <div className="hidden items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700 md:flex">
            <MapPin className="h-3.5 w-3.5 text-rose-600" />
            <span>Ahmedabad</span>
          </div>
        </div>

        {onSearchChange && (
          <div className="relative order-3 w-full sm:order-2 sm:max-w-sm">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchValue}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Search restaurants or cuisines..."
              className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pl-9 pr-3 text-sm text-slate-900 placeholder-slate-400 focus:border-rose-500 focus:bg-white focus:outline-none"
            />
          </div>
        )}

        <nav className="order-2 flex items-center gap-2 sm:order-3">
          {isAuthenticated ? (
            <>
              <Link
                to="/orders"
                className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
              >
                <Package className="h-4 w-4 text-slate-500" />
                <span className="hidden sm:inline">Orders</span>
              </Link>
              <Link
                to="/checkout"
                className="relative inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
              >
                <ShoppingBag className="h-4 w-4 text-rose-600" />
                <span className="hidden sm:inline">Cart</span>
                {itemCount > 0 && (
                  <span className="flex h-5 min-w-[20px] items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">
                    {itemCount}
                  </span>
                )}
              </Link>
              <div className="hidden items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1.5 text-xs font-medium text-slate-700 md:flex">
                <User className="h-3.5 w-3.5 text-slate-500" />
                <span className="max-w-[100px] truncate">
                  {user?.name || user?.email}
                </span>
              </div>
              <button
                type="button"
                onClick={handleLogout}
                title="Sign out"
                className="inline-flex items-center rounded-lg p-2 text-slate-500 transition hover:bg-rose-50 hover:text-rose-600"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </>
          ) : (
            <>
              <Link
                to="/login"
                className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
              >
                Log in
              </Link>
              <Link
                to="/signup"
                className="rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-rose-700"
              >
                Sign up
              </Link>
            </>
          )}
          <Link
            to="/console"
            title="Open Demo Ops Console"
            className="hidden items-center rounded-lg p-2 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 lg:inline-flex"
          >
            <Terminal className="h-4 w-4" />
          </Link>
        </nav>
      </div>
    </header>
  );
}
