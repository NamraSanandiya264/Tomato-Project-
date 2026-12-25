import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, X } from 'lucide-react';
import {
  API_BASE_URL,
  checkHealth,
  getOrder,
  seedEvalActors,
  simulatePaymentWebhook,
  streamOrderTracking,
} from './api/client.js';
import Header from './components/Header.jsx';
import CustomerPanel from './components/CustomerPanel.jsx';
import RestaurantPanel from './components/RestaurantPanel.jsx';
import RiderPanel from './components/RiderPanel.jsx';
import EventLog from './components/EventLog.jsx';

export default function App() {
  const [health, setHealth] = useState({ status: 'checking', payload: null });
  const [actors, setActors] = useState({
    riders: [],
    restaurants: [],
    customers: [],
  });
  const [seeding, setSeeding] = useState(false);
  const [activeOrder, setActiveOrder] = useState(null);
  const [trackingState, setTrackingState] = useState({
    status: null,
    eta_minutes: null,
    rider_id: null,
    rider_location: null,
    connected: false,
  });
  const [selectedRiderId, setSelectedRiderId] = useState(null);
  const [logs, setLogs] = useState([]);
  const [error, setError] = useState(null);

  const appendLog = useCallback((entry) => {
    const timestamp = new Date().toLocaleTimeString();
    setLogs((prev) =>
      [
        {
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp,
          ...entry,
        },
        ...prev,
      ].slice(0, 25),
    );
  }, []);

  const refreshHealth = useCallback(async () => {
    setHealth((prev) => ({ ...prev, status: 'checking' }));
    try {
      const data = await checkHealth(appendLog);
      setHealth({ status: 'online', payload: data });
    } catch (err) {
      setHealth({ status: 'offline', payload: null });
      setError(`Health check failed: ${err.message}`);
    }
  }, [appendLog]);

  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  const handleSeedActors = useCallback(async () => {
    setSeeding(true);
    setError(null);
    try {
      const seeded = await seedEvalActors(appendLog);
      setActors(seeded);
      setSelectedRiderId(seeded?.riders?.[0]?.id || null);
      setActiveOrder(null);
      setTrackingState({
        status: null,
        eta_minutes: null,
        rider_id: null,
        rider_location: null,
        connected: false,
      });
    } catch (err) {
      setError(`Seed actors failed (${err.status || 'NET'}): ${err.message}`);
    } finally {
      setSeeding(false);
    }
  }, [appendLog]);

  const customerToken = actors?.customers?.[0]?.token || null;
  const activeOrderId = activeOrder?.id || null;

  const handleSimulatePayment = useCallback(
    async (secret) => {
      if (!activeOrder) return;
      setError(null);
      await simulatePaymentWebhook(activeOrder, secret, appendLog);
      if (customerToken) {
        const refreshed = await getOrder(activeOrder.id, customerToken, appendLog);
        setActiveOrder(refreshed);
      }
    },
    [activeOrder, customerToken, appendLog],
  );

  useEffect(() => {
    if (!activeOrderId || !customerToken) {
      setTrackingState((prev) => ({ ...prev, connected: false }));
      return undefined;
    }

    const controller = new AbortController();
    streamOrderTracking(activeOrderId, customerToken, {
      signal: controller.signal,
      onLog: appendLog,
      onOpen: () => {
        setTrackingState((prev) => ({ ...prev, connected: true }));
      },
      onEvent: ({ event, data }) => {
        if (!data || typeof data !== 'object') return;
        setTrackingState((prev) => ({
          ...prev,
          connected: true,
          status: data.status ?? prev.status,
          eta_minutes:
            data.eta_minutes !== undefined ? data.eta_minutes : prev.eta_minutes,
          rider_id: data.rider_id ?? prev.rider_id,
          rider_location:
            event === 'location' &&
            data.lat !== undefined &&
            data.lng !== undefined
              ? { lat: data.lat, lng: data.lng }
              : prev.rider_location,
        }));
        setActiveOrder((prev) => {
          if (!prev || prev.id !== activeOrderId) return prev;
          return {
            ...prev,
            status: data.status ?? prev.status,
            assigned_rider_id: data.rider_id ?? prev.assigned_rider_id,
            eta_minutes:
              data.eta_minutes !== undefined
                ? data.eta_minutes
                : prev.eta_minutes,
          };
        });
      },
      onError: (err) => {
        setTrackingState((prev) => ({ ...prev, connected: false }));
        setError(`SSE tracking disconnected: ${err?.message || 'Unknown error'}`);
      },
    });

    return () => {
      controller.abort();
      setTrackingState((prev) => ({ ...prev, connected: false }));
    };
  }, [activeOrderId, customerToken, appendLog]);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <Header
        health={health}
        actors={actors}
        seeding={seeding}
        onRefreshHealth={refreshHealth}
        onSeedActors={handleSeedActors}
        apiBaseUrl={API_BASE_URL}
      />

      <main className="mx-auto max-w-7xl space-y-4 px-4 py-6 sm:px-6">
        {error && (
          <div className="flex items-center justify-between gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
              <span>{error}</span>
            </div>
            <button
              type="button"
              onClick={() => setError(null)}
              className="rounded p-1 text-rose-300 transition hover:bg-rose-500/20"
              aria-label="Dismiss error"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <CustomerPanel
            actors={actors}
            activeOrder={activeOrder}
            trackingState={trackingState}
            onOrderChange={setActiveOrder}
            onLog={appendLog}
            onError={setError}
          />
          <RestaurantPanel
            actors={actors}
            activeOrder={activeOrder}
            onOrderChange={setActiveOrder}
            onSimulatePayment={handleSimulatePayment}
            onLog={appendLog}
            onError={setError}
          />
          <RiderPanel
            actors={actors}
            activeOrder={activeOrder}
            selectedRiderId={selectedRiderId}
            onSelectRider={setSelectedRiderId}
            onOrderChange={setActiveOrder}
            onLog={appendLog}
            onError={setError}
          />
        </div>

        <EventLog logs={logs} onClear={() => setLogs([])} />
      </main>
    </div>
  );
}
