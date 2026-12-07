export const CUSTOMER_SERVICE_URL = import.meta.env.VITE_CUSTOMER_SERVICE_URL || 'http://127.0.0.1:8000'
export const ECOMMERCE_SERVICE_URL = import.meta.env.VITE_ECOMMERCE_SERVICE_URL || 'http://127.0.0.1:8001'
export const AI_SERVICE_URL = import.meta.env.VITE_AI_SERVICE_URL || 'http://127.0.0.1:8002'

async function parseResponse(response) {
  const body = await response.json().catch(() => ({ detail: response.statusText }))
  if (!response.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : body.detail?.message
    throw new Error(detail || body.message || response.statusText)
  }
  return body
}

export async function login(userId) {
  return parseResponse(await fetch(`${ECOMMERCE_SERVICE_URL}/api/v1/auth/demo-token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId, role: 'user' }),
  }))
}

export async function listDemoUsers() {
  return parseResponse(await fetch(`${ECOMMERCE_SERVICE_URL}/api/v1/demo/users`))
}

export async function apiFetch(baseUrl, path, token, options = {}) {
  const headers = { Authorization: `Bearer ${token}`, ...(options.headers || {}) }
  return parseResponse(await fetch(`${baseUrl}${path}`, { ...options, headers }))
}

export const customerApi = {
  handoff: (token) => apiFetch(CUSTOMER_SERVICE_URL, '/api/v1/chat/handoff', token, { method: 'POST' }),
  newConversation: (token) => apiFetch(CUSTOMER_SERVICE_URL, '/api/v1/chat/conversations', token, { method: 'POST' }),
  history: (token) => apiFetch(CUSTOMER_SERVICE_URL, '/api/v1/chat/history', token),
  send: (token, payload) => apiFetch(CUSTOMER_SERVICE_URL, '/api/v1/chat/messages', token, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }),
}

export const commerceApi = {
  channels: (token) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/content-channels', token),
  albums: (token, query = '') => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/albums?' + query, token),
  album: (token, id) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/albums/' + encodeURIComponent(id), token),
  tracks: (token, id, page = 1) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/albums/' + encodeURIComponent(id) + '/tracks?pageSize=20&pageNo=' + page, token),
  plans: (token) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/vip-plans', token),
  paymentRecords: (token, query = '') => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/payments?' + query, token),
  refundRecords: (token, query = '') => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/refunds?' + query, token),
  checkoutOptions: (token) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/checkout/options', token),
  quote: (token, payload) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/checkout/quote', token, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  }),
  createOrder: (token, payload, key) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/checkout/orders', token, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: JSON.stringify(payload),
  }),
  payOrder: (token, id, payload) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/orders/' + encodeURIComponent(id) + '/pay', token, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  }),
  membership: (token) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/membership', token),
  playback: (token, query = '') => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/playback?' + query, token),
  orders: (token) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/orders', token),
  products: (token) => apiFetch(ECOMMERCE_SERVICE_URL, '/api/v1/audio/catalog', token),
  order: (token, id) => apiFetch(ECOMMERCE_SERVICE_URL, `/api/v1/audio/orders/${encodeURIComponent(id)}`, token),
  logistics: (token, id) => apiFetch(ECOMMERCE_SERVICE_URL, `/api/v1/audio/orders/${encodeURIComponent(id)}/logistics`, token),
  afterSales: (token, orderId = '') => apiFetch(
    ECOMMERCE_SERVICE_URL,
    `/api/v1/after-sales${orderId ? `?order_id=${encodeURIComponent(orderId)}` : ''}`,
    token,
  ),
  cancel: (token, id) => apiFetch(ECOMMERCE_SERVICE_URL, `/api/v1/audio/orders/${encodeURIComponent(id)}/cancel`, token, {
    method: 'POST',
    headers: { 'Idempotency-Key': newId('cancel') },
  }),
  updateAddress: (token, id, address) => apiFetch(ECOMMERCE_SERVICE_URL, `/api/v1/audio/orders/${encodeURIComponent(id)}/address`, token, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': newId('address') },
    body: JSON.stringify({ address }),
  }),
  createAfterSale: (token, id, payload) => apiFetch(ECOMMERCE_SERVICE_URL, `/api/v1/audio/orders/${encodeURIComponent(id)}/after-sales`, token, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': newId('after_sale') },
    body: JSON.stringify(payload),
  }),
}

export const helpApi = {
  faqs: (token) => apiFetch(AI_SERVICE_URL, '/api/v1/help/faqs', token),
  search: (token, kind, q) => apiFetch(AI_SERVICE_URL, '/api/v1/help/search?' + new URLSearchParams({ kind, q }), token),
}

export function createRealtimeConnection(token, callbacks = {}) {
  let socket
  let stopped = false
  let retryTimer
  let attempts = 0
  let hasConnected = false
  // 容器部署时 CUSTOMER_SERVICE_URL 是同域相对路径（/cs），
  // WebSocket 需要绝对地址，先按当前页面 origin 补全
  const csBase = /^https?:\/\//.test(CUSTOMER_SERVICE_URL)
    ? CUSTOMER_SERVICE_URL
    : `${window.location.protocol}//${window.location.host}${CUSTOMER_SERVICE_URL}`
  const websocketUrl = `${csBase.replace(/^http/, 'ws')}/api/v1/realtime`

  const clearTimers = () => {
    window.clearTimeout(retryTimer)
  }
  const connect = () => {
    if (stopped) return
    callbacks.onState?.(attempts ? 'reconnecting' : 'connecting')
    socket = new WebSocket(websocketUrl)
    socket.addEventListener('open', () => socket.send(JSON.stringify({ type: 'authenticate', token })))
    socket.addEventListener('message', (browserEvent) => {
      const event = JSON.parse(browserEvent.data)
      if (event.event_type === 'connected') {
        const reconnected = hasConnected
        hasConnected = true
        attempts = 0
        callbacks.onState?.('connected')
        callbacks.onConnected?.({ reconnected })
      } else {
        callbacks.onEvent?.(event)
      }
    })
    socket.addEventListener('close', (event) => {
      clearTimers()
      if (stopped) return callbacks.onState?.('closed')
      // 1008 是服务端明确拒绝凭证；再重连也只会一直失败，交给上层重新登录。
      if (event.code === 1008) {
        stopped = true
        callbacks.onState?.('unauthorized')
        callbacks.onAuthError?.({ code: event.code, reason: event.reason })
        return
      }
      callbacks.onState?.('reconnecting')
      retryTimer = window.setTimeout(connect, Math.min(1000 * (2 ** attempts++), 10000))
    })
    socket.addEventListener('error', () => socket?.close())
  }
  connect()
  return { close() { stopped = true; clearTimers(); socket?.close(1000, 'client closed') } }
}

export function newId(prefix) {
  return `${prefix}_${Date.now()}_${Math.random().toString(16).slice(2)}`
}
