import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, X } from 'lucide-react';
import {
  API_BASE_URL,
  checkHealth,
  getOrder,
  getRiderOffers,
  seedEvalActors,
  sendRiderLocation,
  simulatePaymentWebhook,
  streamOrderTracking,
} from '../api/client.js';
import Header from '../components/Header.jsx';
import CustomerPanel from '../components/CustomerPanel.jsx';
import RestaurantPanel from '../components/RestaurantPanel.jsx';
import RiderPanel from '../components/RiderPanel.jsx';
import EventLog from '../components/EventLog.jsx';

export function randomNearbyLocation(
  centerLat = 23.0225,
  centerLng = 72.5714,
  maxOffsetDeg = 0.025,
) {
  const angle = Math.random() * 2 * Math.PI;
  const radius = Math.sqrt(Math.random()) * maxOffsetDeg;
  const dLat = Math.sin(angle) * radius;
  const dLng = Math.cos(angle) * radius;
  return {
    lat: Number(Math.max(-90, Math.min(90, centerLat + dLat)).toFixed(6)),
    lng: Number(Math.max(-180, Math.min(180, centerLng + dLng)).toFixed(6)),
  };
}

export default function App() {
  const [health, setHealth] = useState({ status: 'checking', payload: null });
  const [actors, setActors] = useState({
    riders: [],
    restaurants: [],
    customers: [],
  });
  const [seedCenter, setSeedCenter] = useState({ lat: 23.0225, lng: 72.5714 });
  const [riderLocations, setRiderLocations] = useState({});
  const [seeding, setSeeding] = useState(false);

  const [selectedCustomerId, setSelectedCustomerId] = useState(null);
  const [selectedRestaurantId, setSelectedRestaurantId] = useState(null);
  const [selectedRiderId, setSelectedRiderId] = useState(null);

  const [riderOffersMap, setRiderOffersMap] = useState({});
  const [scanningOffers, setScanningOffers] = useState(false);

  const [activeOrder, setActiveOrder] = useState(null);
  const [trackingState, setTrackingState] = useState({
    status: null,
    eta_minutes: null,
    rider_id: null,
    rider_location: null,
    connected: false,
  });
  const [logs, setLogs] = useState([]);
  const [error, setError] = useState(null);

  const actorsRef = useRef(actors);
  useEffect(() => {
    actorsRef.current = actors;
  }, [actors]);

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

  const scanAllRiderOffers = useCallback(async () => {
    const riders = actorsRef.current?.riders || [];
    if (riders.length === 0) {
      setRiderOffersMap({});
      return [];
    }
    setScanningOffers(true);
    const startedAt = performance.now();
    try {
      const results = await Promise.allSettled(
        riders.map((r) => getRiderOffers(r.id, r.token)),
      );
      const nextMap = {};
      const withOffers = [];
      results.forEach((result, idx) => {
        const rider = riders[idx];
        if (result.status === 'fulfilled') {
          const offers = result.value?.offers || [];
          nextMap[rider.id] = offers;
          if (offers.length > 0) {
            withOffers.push({ rider, index: idx + 1, offers });
          }
        } else {
          nextMap[rider.id] = [];
        }
      });
      setRiderOffersMap(nextMap);
      const durationMs = Math.round(performance.now() - startedAt);
      const totalOffers = withOffers.reduce((sum, item) => sum + item.offers.length, 0);
      appendLog({
        type: 'http',
        method: 'SCAN',
        path: `/api/riders/*/offers`,
        status: 200,
        durationMs,
        message: `${totalOffers} offer(s) across ${withOffers.length}/${riders.length} rider(s)`,
      });
      return withOffers;
    } finally {
      setScanningOffers(false);
    }
  }, [appendLog]);

  const updateRiderOffers = useCallback((riderId, offers) => {
    setRiderOffersMap((prev) => ({
      ...prev,
      [riderId]: offers,
    }));
  }, []);

  const handleSeedActors = useCallback(
    async (config = {}) => {
      setSeeding(true);
      setError(null);
      const centerLat = Number(config.lat ?? 23.0225);
      const centerLng = Number(config.lng ?? 72.5714);
      const randomize = config.randomize !== false;

      try {
        const seeded = await seedEvalActors(config, appendLog);
        const riders = seeded?.riders || [];
        const restaurants = seeded?.restaurants || [];
        const customers = seeded?.customers || [];

        const nextLocations = {};
        for (const r of riders) {
          nextLocations[r.id] = randomize
            ? randomNearbyLocation(centerLat, centerLng)
            : { lat: centerLat, lng: centerLng };
        }

        setSeedCenter({ lat: centerLat, lng: centerLng });
        setActors(seeded);
        setRiderLocations(nextLocations);
        setRiderOffersMap({});
        setSelectedCustomerId(customers[0]?.id || null);
        setSelectedRestaurantId(restaurants[0]?.id || null);
        setSelectedRiderId(riders[0]?.id || null);
        setActiveOrder(null);
        setTrackingState({
          status: null,
          eta_minutes: null,
          rider_id: null,
          rider_location: null,
          connected: false,
        });

        if (randomize && riders.length > 0) {
          await Promise.allSettled(
            riders.map((r) => {
              const loc = nextLocations[r.id];
              return sendRiderLocation(r.id, loc.lat, loc.lng, r.token);
            }),
          );
          appendLog({
            type: 'http',
            method: 'POST',
            path: '/api/riders/*/location',
            status: 200,
            message: `Initialized GPS for ${riders.length} rider(s)`,
          });
        }
        return true;
      } catch (err) {
        setError(`Seed actors failed (${err.status || 'NET'}): ${err.message}`);
        return false;
      } finally {
        setSeeding(false);
      }
    },
    [appendLog],
  );

  const handleUpdateRiderLocation = useCallback((riderId, lat, lng) => {
    if (!riderId) return;
    setRiderLocations((prev) => ({
      ...prev,
      [riderId]: { lat: Number(lat), lng: Number(lng) },
    }));
  }, []);

  // Auto-scan all riders when an order moves to READY and is not yet assigned
  useEffect(() => {
    if (
      !activeOrder?.id ||
      activeOrder.status !== 'READY' ||
      activeOrder.assigned_rider_id
    ) {
      return undefined;
    }

    let cancelled = false;
    let secondTimer = null;

    const firstTimer = setTimeout(async () => {
      if (cancelled) return;
      const withOffers = await scanAllRiderOffers();
      const matched = withOffers.some((item) =>
        item.offers.some((o) => o.order_id === activeOrder.id),
      );
      if (!matched && !cancelled) {
        secondTimer = setTimeout(() => {
          if (!cancelled) {
            scanAllRiderOffers();
          }
        }, 2500);
      }
    }, 1500);

    return () => {
      cancelled = true;
      clearTimeout(firstTimer);
      if (secondTimer) clearTimeout(secondTimer);
    };
  }, [
    activeOrder?.id,
    activeOrder?.status,
    activeOrder?.assigned_rider_id,
    scanAllRiderOffers,
  ]);

  const activeOrderOwner = activeOrder
    ? actors?.customers?.find((c) => c.id === activeOrder.customer_id)
    : null;
  const selectedCustomer =
    actors?.customers?.find((c) => c.id === selectedCustomerId) ||
    actors?.customers?.[0] ||
    null;
  const customerTokenForOrder =
    activeOrderOwner?.token || selectedCustomer?.token || null;
  const activeOrderId = activeOrder?.id || null;

  const handleSimulatePayment = useCallback(
    async (secret) => {
      if (!activeOrder) return;
      setError(null);
      await simulatePaymentWebhook(activeOrder, secret, appendLog);
      if (customerTokenForOrder) {
        const refreshed = await getOrder(
          activeOrder.id,
          customerTokenForOrder,
          appendLog,
        );
        setActiveOrder(refreshed);
      }
    },
    [activeOrder, customerTokenForOrder, appendLog],
  );

  useEffect(() => {
    if (!activeOrderId || !customerTokenForOrder) {
      setTrackingState((prev) => ({ ...prev, connected: false }));
      return undefined;
    }

    const controller = new AbortController();
    streamOrderTracking(activeOrderId, customerTokenForOrder, {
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
  }, [activeOrderId, customerTokenForOrder, appendLog]);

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
            selectedCustomerId={selectedCustomerId}
            onSelectCustomer={setSelectedCustomerId}
            selectedRestaurantId={selectedRestaurantId}
            onSelectRestaurant={setSelectedRestaurantId}
            onSelectRider={setSelectedRiderId}
            riderOffersMap={riderOffersMap}
            activeOrder={activeOrder}
            trackingState={trackingState}
            onOrderChange={setActiveOrder}
            onLog={appendLog}
            onError={setError}
          />
          <RestaurantPanel
            actors={actors}
            selectedRestaurantId={selectedRestaurantId}
            onSelectRestaurant={setSelectedRestaurantId}
            onSelectRider={setSelectedRiderId}
            riderOffersMap={riderOffersMap}
            scanningOffers={scanningOffers}
            onScanAllOffers={scanAllRiderOffers}
            activeOrder={activeOrder}
            onOrderChange={setActiveOrder}
            onSimulatePayment={handleSimulatePayment}
            onLog={appendLog}
            onError={setError}
          />
          <RiderPanel
            actors={actors}
            activeOrder={activeOrder}
            seedCenter={seedCenter}
            riderLocations={riderLocations}
            riderOffersMap={riderOffersMap}
            scanningOffers={scanningOffers}
            onScanAllOffers={scanAllRiderOffers}
            onUpdateRiderOffers={updateRiderOffers}
            onUpdateRiderLocation={handleUpdateRiderLocation}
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
