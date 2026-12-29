const RAW_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

export const API_BASE_URL = RAW_BASE_URL.replace(/\/+$/, '');

/**
 * Shared HTTP request helper for the Tomato Live FastAPI backend.
 * Throws a structured error object `{ status, message, data }` on non-2xx responses.
 */
export async function apiRequest(
  path,
  { method = 'GET', body, token, headers = {}, onLog } = {},
) {
  const url = `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`;
  const reqHeaders = {
    'Content-Type': 'application/json',
    ...headers,
  };
  if (token) {
    reqHeaders.Authorization = `Bearer ${token}`;
  }

  const startedAt = performance.now();
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: reqHeaders,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (networkErr) {
    const durationMs = Math.round(performance.now() - startedAt);
    const error = {
      status: 0,
      message: networkErr?.message || 'Network error',
      data: null,
    };
    onLog?.({
      type: 'error',
      method,
      path,
      status: 0,
      durationMs,
      message: error.message,
    });
    throw error;
  }

  const durationMs = Math.round(performance.now() - startedAt);
  let data = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  } else {
    try {
      data = await response.text();
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const detail = Array.isArray(data?.detail)
      ? data.detail.map((d) => d.msg).join('; ')
      : data?.detail;
    const message =
      data?.error?.message ||
      detail ||
      `Request failed with status ${response.status}`;
    const error = { status: response.status, message, data };
    onLog?.({
      type: 'error',
      method,
      path,
      status: response.status,
      durationMs,
      message,
    });
    throw error;
  }

  onLog?.({
    type: 'http',
    method,
    path,
    status: response.status,
    durationMs,
    message: data?.status || data?.id || 'OK',
  });
  return { data, status: response.status, durationMs };
}

export async function checkHealth(onLog) {
  const result = await apiRequest('/health', { method: 'GET', onLog });
  return result.data;
}

export async function seedEvalActors(config = {}, onLog) {
  const payload = {
    riders: Number(config.riders ?? 2),
    restaurants: Number(config.restaurants ?? 1),
    customers: Number(config.customers ?? 1),
    rider_capacity: Number(config.rider_capacity ?? 2),
    near: {
      lat: Number(config.lat ?? 23.0225),
      lng: Number(config.lng ?? 72.5714),
    },
  };
  const result = await apiRequest('/api/eval/actors', {
    method: 'POST',
    body: payload,
    onLog,
  });
  return result.data;
}

export async function createOrder(payload, token, idempotencyKey, onLog) {
  const result = await apiRequest('/api/orders', {
    method: 'POST',
    body: payload,
    token,
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
    onLog,
  });
  return result.data;
}

export async function getOrder(orderId, token, onLog) {
  const result = await apiRequest(`/api/orders/${orderId}`, {
    method: 'GET',
    token,
    onLog,
  });
  return result.data;
}

export async function updateOrderStatus(
  orderId,
  status,
  token,
  reason = null,
  onLog,
) {
  const result = await apiRequest(`/api/orders/${orderId}/status`, {
    method: 'POST',
    body: { status, reason },
    token,
    onLog,
  });
  return result.data;
}

export async function sendRiderLocation(riderId, lat, lng, token, onLog) {
  const result = await apiRequest(`/api/riders/${riderId}/location`, {
    method: 'POST',
    body: { lat, lng },
    token,
    onLog,
  });
  return result.data;
}

export async function getRiderOffers(riderId, token, onLog) {
  const result = await apiRequest(`/api/riders/${riderId}/offers`, {
    method: 'GET',
    token,
    onLog,
  });
  return result.data;
}

export async function acceptRiderOffer(riderId, offerId, token, onLog) {
  const result = await apiRequest(
    `/api/riders/${riderId}/offers/${offerId}/accept`,
    {
      method: 'POST',
      token,
      onLog,
    },
  );
  return result.data;
}

export async function askSupport(orderId, question, token, onLog) {
  const result = await apiRequest('/api/support/ask', {
    method: 'POST',
    body: { order_id: orderId, question },
    token,
    onLog,
  });
  return result.data;
}

/**
 * Sign and send POST /api/payments/webhook directly from the browser
 * using the Web Crypto API (HMAC-SHA256 over `${t}.${rawBody}`).
 */
export async function simulatePaymentWebhook(order, webhookSecret, onLog) {
  const path = '/api/payments/webhook';
  const url = `${API_BASE_URL}${path}`;
  const secret = (webhookSecret || '').trim();
  if (!secret) {
    const error = {
      status: 400,
      message: 'Please enter the webhook secret before simulating payment.',
      data: null,
    };
    onLog?.({
      type: 'error',
      method: 'POST',
      path,
      status: 400,
      message: error.message,
    });
    throw error;
  }

  const eventId = `evt_${
    typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID().slice(0, 12)
      : Math.random().toString(36).slice(2, 14)
  }`;
  const payload = {
    id: eventId,
    type: 'payment.succeeded',
    data: {
      order_id: order.id,
      amount: Number(order.total),
    },
  };
  const rawBody = JSON.stringify(payload);
  const timestamp = Math.floor(Date.now() / 1000);

  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const signatureBuffer = await crypto.subtle.sign(
    'HMAC',
    key,
    encoder.encode(`${timestamp}.${rawBody}`),
  );
  const hexDigest = Array.from(new Uint8Array(signatureBuffer))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
  const signatureHeader = `t=${timestamp},v1=${hexDigest}`;

  const startedAt = performance.now();
  let response;
  try {
    response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Signature': signatureHeader,
      },
      body: rawBody,
    });
  } catch (networkErr) {
    const durationMs = Math.round(performance.now() - startedAt);
    const error = {
      status: 0,
      message: networkErr?.message || 'Network error',
      data: null,
    };
    onLog?.({
      type: 'error',
      method: 'POST',
      path,
      status: 0,
      durationMs,
      message: error.message,
    });
    throw error;
  }

  const durationMs = Math.round(performance.now() - startedAt);
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const message =
      data?.error?.message ||
      data?.detail ||
      `Webhook failed with status ${response.status}`;
    const error = { status: response.status, message, data };
    onLog?.({
      type: 'error',
      method: 'POST',
      path,
      status: response.status,
      durationMs,
      message,
    });
    throw error;
  }

  onLog?.({
    type: 'http',
    method: 'POST',
    path,
    status: response.status,
    durationMs,
    message: data?.status || `Paid ${eventId}`,
  });
  return data;
}

// ---------------------------------------------------------------------------
// Multi-User Auth & Discovery Endpoints
// ---------------------------------------------------------------------------

export async function registerUser(payload, onLog) {
  const result = await apiRequest('/api/auth/register', {
    method: 'POST',
    body: payload,
    onLog,
  });
  return result.data;
}

export async function loginUser(email, password, onLog) {
  const result = await apiRequest('/api/auth/login', {
    method: 'POST',
    body: { email, password },
    onLog,
  });
  return result.data;
}

export async function fetchMe(token, onLog) {
  const result = await apiRequest('/api/auth/me', {
    method: 'GET',
    token,
    onLog,
  });
  return result.data;
}

export async function fetchRestaurants(onLog) {
  const result = await apiRequest('/api/restaurants', {
    method: 'GET',
    onLog,
  });
  return result.data;
}

export async function fetchOrders(token, status = null, onLog) {
  const query = status ? `?status=${encodeURIComponent(status)}` : '';
  const result = await apiRequest(`/api/orders${query}`, {
    method: 'GET',
    token,
    onLog,
  });
  return result.data;
}

export async function fetchRiderOrders(riderId, token, onLog) {
  const result = await apiRequest(`/api/riders/${riderId}/orders`, {
    method: 'GET',
    token,
    onLog,
  });
  return result.data;
}

export async function checkoutPayment(orderId, token, onLog) {
  const result = await apiRequest('/api/payments/checkout', {
    method: 'POST',
    body: { order_id: orderId },
    token,
    onLog,
  });
  return result.data;
}

/**
 * SSE tracking stream using fetch() + ReadableStream + AbortController.
 * Supports Authorization: Bearer headers (which native EventSource cannot send).
 */
export async function streamOrderTracking(
  orderId,
  token,
  { onEvent, onOpen, onError, onLog, signal } = {},
) {
  const path = `/api/orders/${orderId}/track`;
  const url = `${API_BASE_URL}${path}`;
  const headers = { Accept: 'text/event-stream' };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const startedAt = performance.now();
  try {
    const response = await fetch(url, { method: 'GET', headers, signal });
    const durationMs = Math.round(performance.now() - startedAt);
    if (!response.ok || !response.body) {
      const error = {
        status: response.status,
        message: `SSE connection failed with status ${response.status}`,
        data: null,
      };
      onLog?.({
        type: 'error',
        method: 'SSE',
        path,
        status: response.status,
        durationMs,
        message: error.message,
      });
      throw error;
    }

    onLog?.({
      type: 'sse',
      method: 'SSE',
      path,
      status: response.status,
      durationMs,
      message: 'Stream connected',
    });
    onOpen?.();

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const chunks = buffer.split('\n\n');
      buffer = chunks.pop() || '';

      for (const chunk of chunks) {
        const lines = chunk.split('\n');
        let eventName = 'message';
        const dataLines = [];
        for (const line of lines) {
          if (line.startsWith(':')) continue;
          if (line.startsWith('event:')) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trim());
          }
        }
        if (dataLines.length > 0) {
          const rawData = dataLines.join('\n');
          let parsed = rawData;
          try {
            parsed = JSON.parse(rawData);
          } catch {
            // Keep raw text if not valid JSON
          }
          onLog?.({
            type: 'sse',
            method: 'SSE',
            path,
            status: 200,
            message:
              eventName === 'location'
                ? `location (${parsed?.lat?.toFixed?.(4) ?? parsed?.lat}, ${parsed?.lng?.toFixed?.(4) ?? parsed?.lng}) ETA ${parsed?.eta_minutes ?? '-'}m`
                : `${eventName}: ${parsed?.status || 'update'}`,
          });
          onEvent?.({ event: eventName, data: parsed });
        }
      }
    }
  } catch (err) {
    if (err?.name === 'AbortError' || signal?.aborted) return;
    onError?.(err);
  }
}
