import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from 'react';
import { fetchMe, loginUser, registerUser } from '../api/client.js';

const STORAGE_KEY = 'tomato_auth';
const AuthContext = createContext(null);

function readStoredAuth() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.token) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }) {
  const [auth, setAuth] = useState(() => readStoredAuth());
  const [authReady, setAuthReady] = useState(false);

  const persist = useCallback((next) => {
    setAuth(next);
    if (next) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  }, []);

  useEffect(() => {
    let active = true;
    async function hydrate() {
      const stored = readStoredAuth();
      if (!stored?.token) {
        if (active) setAuthReady(true);
        return;
      }
      try {
        const user = await fetchMe(stored.token);
        if (active) persist({ token: stored.token, user });
      } catch (err) {
        if (active && err?.status === 401) {
          persist(null);
        }
      } finally {
        if (active) setAuthReady(true);
      }
    }
    hydrate();
    return () => {
      active = false;
    };
  }, [persist]);

  const login = useCallback(
    async (email, password) => {
      const data = await loginUser(email, password);
      persist({ token: data.token, user: data.user });
      return data.user;
    },
    [persist],
  );

  const register = useCallback(
    async (payload) => {
      const data = await registerUser(payload);
      persist({ token: data.token, user: data.user });
      return data.user;
    },
    [persist],
  );

  const refreshProfile = useCallback(async () => {
    if (!auth?.token) return null;
    const user = await fetchMe(auth.token);
    persist({ token: auth.token, user });
    return user;
  }, [auth?.token, persist]);

  const logout = useCallback(() => {
    persist(null);
  }, [persist]);

  return (
    <AuthContext.Provider
      value={{
        token: auth?.token || null,
        user: auth?.user || null,
        isAuthenticated: Boolean(auth?.token && auth?.user),
        authReady,
        login,
        register,
        logout,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
