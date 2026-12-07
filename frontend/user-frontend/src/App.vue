<script setup>
import DOMPurify from 'dompurify'
import ListeningPages from './ListeningPages.vue'
import { marked } from 'marked'
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { commerceApi, createRealtimeConnection, customerApi, listDemoUsers, login, newId } from './api'

marked.setOptions({ gfm: true, breaks: true })

const membership = ref(null)
const playback = ref(null)
const session = reactive({ token: localStorage.getItem('audio_customer_token') || '', user: null })
const demoUsers = ref([])
const selectedUser = ref(localStorage.getItem('audio_customer_id') || 'audio_user_001')
const route = ref(`${location.pathname}${location.search}`)
const loading = ref(false)
const error = ref('')
const notice = ref('')
const orders = ref([])
const products = ref([])
const order = ref(null)
const logistics = ref(null)
const afterSales = ref([])
const messages = ref([])
const historyMessages = ref([])
const expandedConversationIds = ref(new Set())
const conversationId = ref(null)
const conversationMode = ref('BOT')
const draft = ref('')
const chatState = ref('closed')
const aiProcessingState = ref('idle')
const aiProcessingMessage = ref('')
const choiceSending = ref(false)
const pendingConsult = ref(null)
const messageList = ref(null)
const afterSalesPanel = ref(null)
const activeTask = computed(() => [...messages.value].reverse().find(m => m.role === 'AI' && m.content?.audio_state)?.content.audio_state.currentTask)
const taskLabel = computed(() => ({ order: '订单查询', payment: '支付记录查询', refund_query: '退款进度查询', playback: '播放记录查询', refund: '退款申请', ticket: '工单提交', content: '内容咨询', membership: '会员咨询', faq: 'FAQ 规则问答', knowledge: '知识库咨询' }[activeTask.value?.name] || ''))
const form = reactive({ address: '', kind: 'refund', reason: '' })
let realtime
let authRecovering = false

const path = computed(() => route.value.split('?')[0])
const isCommercePage = computed(() => ['/mall', '/membership', '/playback', '/help', '/checkout', '/me', '/me/payments', '/me/refunds'].includes(path.value) || /^\/albums\/\d+$/.test(path.value) || path.value.startsWith('/me/orders/'))
const query = computed(() => new URLSearchParams(route.value.split('?')[1] || ''))
const orderMatch = computed(() => path.value.match(/^\/me\/orders\/([^/]+)(?:\/(cancel|address|after-sale))?$/))
const orderId = computed(() => orderMatch.value?.[1] || '')
const operation = computed(() => orderMatch.value?.[2] || '')
const selectedProfile = computed(() => demoUsers.value.find((user) => user.id === selectedUser.value))
const canCancel = computed(() => ['paid', 'pending_shipment'].includes(order.value?.status))
const canEditAddress = computed(() => ['paid', 'pending_shipment'].includes(order.value?.status))
const canApplyAfterSale = computed(() => !['cancelled', 'refunded'].includes(order.value?.status))
const serviceLabel = computed(() => conversationModeLabel(conversationMode.value))
const historyGroups = computed(() => {
  const groups = new Map()
  for (const message of historyMessages.value) {
    if (!groups.has(message.conversation_id)) {
      groups.set(message.conversation_id, {
        id: message.conversation_id,
        messages: []
      })
    }
    groups.get(message.conversation_id).messages.push(message)
  }
  return [...groups.values()]
    .map((group) => ({
      ...group,
      title: messageText(group.messages[0]),
      preview: messageText(group.messages[group.messages.length - 1])
    }))
    .reverse()
})
const pageTitle = computed(() => {
  if (path.value === '/mall') return '商城'
  if (path.value === '/chat' || path.value === '/') return '智能客服'
  if (path.value === '/history') return '历史会话'
  if (path.value === '/me') return '我的'
  if (operation.value === 'cancel') return '取消订单'
  if (operation.value === 'address') return '修改收货地址'
  if (operation.value === 'after-sale') return '申请售后'
  return '订单详情'
})

function navigate(to, { keepNotice = false } = {}) {
  if (!keepNotice) notice.value = ''
  history.pushState({}, '', to)
  route.value = `${location.pathname}${location.search}`
}

function conversationModeLabel(mode) {
  return {
    AI: 'AI 客服',
    BOT: 'AI 客服',
    QUEUED: '等待人工',
    HUMAN: '人工服务中',
    CLOSED: '已结束',
  }[mode] || mode
}

function unwrap(result) {
  if (!result.success) throw new Error(result.message || '请求失败')
  return result.data
}

function unwrapAfterSales(result) {
  if (result.code === 'AFTER_SALE_NOT_FOUND') return []
  return unwrap(result)
}

function messageText(message) {
  const content = message.content || {}
  if (content.text) return content.text
  if (Array.isArray(content.blocks)) return content.blocks.map((block) => block.content).join('\n\n')
  if (content.object_type === 'order') return `已发送订单 ${content.object_id}`
  if (content.object_type === 'product') return `已发送听书内容 ${content.object_id}`
  if (content.object_type === 'book') return '已发送听书内容 ' + (content.book_name || content.object_id)
  return '暂不支持的消息'
}

function messageHtml(message) {
  return DOMPurify.sanitize(marked.parse(messageText(message)), {
    USE_PROFILES: { html: true }
  })
}

function toggleHistoryGroup(conversationId) {
  const next = new Set(expandedConversationIds.value)
  if (next.has(conversationId)) next.delete(conversationId)
  else next.add(conversationId)
  expandedConversationIds.value = next
}

function appendMessage(message) {
  if (message.message_id && messages.value.some(m => m.message_id === message.message_id)) return
  if (message.conversation_id && conversationId.value && message.conversation_id !== conversationId.value) return
  messages.value.push(message)
  nextTick(() => messageList.value?.scrollTo({ top: messageList.value.scrollHeight, behavior: 'smooth' }))
}

function updateAiProcessing(state = 'idle', message = '') {
  aiProcessingState.value = state
  aiProcessingMessage.value = message
  nextTick(() => messageList.value?.scrollTo({ top: messageList.value.scrollHeight, behavior: 'smooth' }))
}

function handleRealtimeEvent(message) {
  if (!message || !message.content) return
  if (message.conversation_id && conversationId.value && message.conversation_id !== conversationId.value) return
  if (message.message_id && messages.value.some(item => item.message_id === message.message_id)) return

  if (message.conversation_mode) {
    conversationMode.value = message.conversation_mode
  }
  appendMessage(message)
  if (path.value === '/history') {
    loadHistory().catch((cause) => {
      error.value = `历史会话刷新失败：${cause.message}`
    })
  }
  if (message.role === 'AI' && message.content?.kind === 'error') {
    updateAiProcessing('failed', messageText(message))
  } else {
    updateAiProcessing()
  }
}

async function establishSession() {
  error.value = ''
  loading.value = true
  updateAiProcessing()
  try {
    const result = await login(selectedUser.value)
    session.token = result.access_token
    session.user = result
    localStorage.setItem('audio_customer_token', session.token)
    localStorage.setItem('audio_customer_id', selectedUser.value)
    realtime?.close()
    realtime = createRealtimeConnection(session.token, {
      onState: (state) => { chatState.value = state },
      onEvent: handleRealtimeEvent,
      onConnected: ({ reconnected }) => { if (reconnected) loadHistory().catch(cause => { error.value = cause.message }) },
      onAuthError: async () => {
        if (authRecovering) return
        authRecovering = true
        try {
          session.token = ''
          localStorage.removeItem('audio_customer_token')
          await establishSession()
        } finally {
          authRecovering = false
        }
      },
    })
    await loadPage()
  } catch (cause) {
    error.value = cause.message
  } finally {
    loading.value = false
  }
}

async function loadHistory() {
  if (!session.token) return
  const data = await customerApi.history(session.token)
  conversationId.value = data.conversation_id
  conversationMode.value = data.conversation_mode
  historyMessages.value = data.messages
  messages.value = data.messages.filter((message) => message.conversation_id === conversationId.value)
  if (!expandedConversationIds.value.size && conversationId.value) {
    expandedConversationIds.value = new Set([conversationId.value])
  }
  await nextTick()
  messageList.value?.scrollTo({ top: messageList.value.scrollHeight })
}

async function loadChat() {
  const [historyResult, orderResult] = await Promise.allSettled([
    loadHistory(),
    commerceApi.orders(session.token),
  ])

  const failures = []
  if (historyResult.status === 'rejected') {
    failures.push(`聊天记录加载失败：${historyResult.reason?.message || '未知错误'}`)
  }

  if (orderResult.status === 'fulfilled') {
    try {
      orders.value = unwrap(orderResult.value)
    } catch (cause) {
      failures.push(`订单加载失败：${cause.message}`)
    }
  } else {
    failures.push(`订单加载失败：${orderResult.reason?.message || '未知错误'}`)
  }

  if (failures.length) error.value = failures.join('；')
}

async function loadOrder() {
  order.value = unwrap(await commerceApi.order(session.token, orderId.value))

}

async function loadPage() {
  if (!session.token) return
  error.value = ''
  loading.value = true
  try {
    if (isCommercePage.value) return
    if (path.value === '/mall') {
      const catalog = unwrap(await commerceApi.products(session.token))
      products.value = catalog
    }
    else if (path.value === '/' || path.value === '/chat') {
      await loadChat()
      if (pendingConsult.value) {
        const { objectType, objectId, objectName } = pendingConsult.value
        pendingConsult.value = null
        await sendPayload('object', { object_type: objectType, object_id: objectId, ...(objectName ? { book_name: objectName } : {}) })
      }
    }
    else if (path.value === '/membership') membership.value = unwrap(await commerceApi.membership(session.token))
    else if (path.value === '/playback') playback.value = unwrap(await commerceApi.playback(session.token))
    else if (path.value === '/history') await loadHistory()
    else if (path.value === '/me') orders.value = unwrap(await commerceApi.orders(session.token))
    else if (orderId.value) await loadOrder()
    else navigate('/mall')
  } catch (cause) {
    error.value = cause.message
  } finally {
    loading.value = false
  }
}

async function sendPayload(type, content) {
  if (conversationMode.value === 'AI') {
    updateAiProcessing('active', 'AI 正在处理你的问题')
  } else {
    updateAiProcessing()
  }
  const optimistic = {
    message_id: newId('msg'),
    role: 'USER',
    type,
    content,
    delivery_status: 'sending',
  }
  appendMessage(optimistic)
  try {
    await customerApi.send(session.token, {
      message_id: optimistic.message_id,
      type,
      content,
    })
    const current = messages.value.find((item) => item.message_id === optimistic.message_id)
    if (current?.delivery_status === 'sending') current.delivery_status = 'sent'
  } catch (cause) {
    updateAiProcessing()
    const current = messages.value.find((item) => item.message_id === optimistic.message_id)
    if (current?.delivery_status === 'sending') current.delivery_status = 'failed'
    error.value = cause.message
  }
}

async function sendMessage() {
  const text = draft.value.trim()
  if (!text || loading.value) return
  draft.value = ''
  await sendPayload('text', { text })
}

function openQuestion(text) {
  draft.value = text
  navigate('/chat')
}

function onComposerKeydown(event) {
  if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault()
    sendMessage()
  }
}

function consultObject(objectType, objectId, objectName = "") {
  pendingConsult.value = { objectType, objectId, objectName }
  navigate('/chat')
}

function productArt(productId) {
  return {
    PRODUCT_001: 'headphones',
    PRODUCT_002: 'earbuds',
    PRODUCT_003: 'watch',
    PRODUCT_004: 'keyboard',
    PRODUCT_005: 'mouse',
  }[productId] || 'headphones'
}

async function submitCancel() {
  if (!confirm(`确认取消订单 ${orderId.value}？此操作会立即生效。`)) return
  await runWrite(async () => unwrap(await commerceApi.cancel(session.token, orderId.value)), '订单已取消', `/me/orders/${orderId.value}`)
}

async function submitAddress() {
  await runWrite(async () => unwrap(await commerceApi.updateAddress(session.token, orderId.value, form.address)), '收货地址已更新', `/me/orders/${orderId.value}`)
}

async function submitAfterSale() {
  await runWrite(
    async () => unwrap(await commerceApi.createAfterSale(session.token, orderId.value, { kind: form.kind, reason: form.reason })),
    '售后申请已提交',
    `/me/orders/${orderId.value}?section=after-sales`,
  )
}

async function runWrite(action, successMessage, target) {
  loading.value = true
  error.value = ''
  try {
    await action()
    notice.value = successMessage
    navigate(target, { keepNotice: true })
  } catch (cause) {
    error.value = cause.message
  } finally {
    loading.value = false
  }
}

function actionHref(message) {
  return message.content?.page_action?.href
}

function messageChoices(message) {
  const choices = message.content?.choices
  if (!Array.isArray(choices)) return []
  return choices.filter((choice) => (
    ['order', 'product', 'book'].includes(choice?.object_type)
    && typeof choice?.object_id === 'string'
    && typeof choice?.label === 'string'
  ))
}

async function selectChoice(choice) {
  if (choiceSending.value) return
  choiceSending.value = true
  try {
    const content = {
      object_type: choice.object_type,
      object_id: choice.object_id,
    }
    if (typeof choice.query_text === 'string') {
      content.query_text = choice.query_text
    }
    await sendPayload('object', content)
  } finally {
    choiceSending.value = false
  }
}

function afterSaleKind(kind) {
  return { refund: '仅退款', return: '退货退款', exchange: '换货' }[kind] || kind
}

function afterSaleStatus(status) {
  return { pending: '待处理', approved: '已通过', processing: '处理中', completed: '已完成', rejected: '未通过' }[status] || status
}

function logisticsStatus(status) {
  return { pending: '待揽收', picked_up: '已揽收', in_transit: '运输中', delivered: '已签收', exception: '物流异常' }[status] || status
}

onMounted(async () => {
  window.addEventListener('popstate', () => { route.value = `${location.pathname}${location.search}` })
  demoUsers.value = await listDemoUsers().catch(() => [])
  if (!demoUsers.value.some(user => user.id === selectedUser.value) && demoUsers.value.length) selectedUser.value = demoUsers.value[0].id
  await establishSession()
})
async function requestHuman() {
  loading.value = true
  try { await customerApi.handoff(session.token); await loadHistory(); updateAiProcessing() }
  catch (cause) { error.value = cause.message }
  finally { loading.value = false }
}
async function newChat() {
  try { await customerApi.newConversation(session.token); await loadHistory() }
  catch (cause) { error.value = cause.message }
}
onBeforeUnmount(() => realtime?.close())
watch(route, loadPage)
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <button class="brand" @click="navigate('/mall')"><span>小二</span> 听书</button>
      <nav aria-label="主导航">
        <button :class="{ active: path === '/mall' }" :aria-current="path === '/mall' ? 'page' : undefined" @click="navigate('/mall')">听书</button>
        <button :class="{ active: path === '/chat' || path === '/' }" :aria-current="path === '/chat' || path === '/' ? 'page' : undefined" @click="navigate('/chat')">客服</button>
        <button :class="{ active: path === '/membership' }" @click="navigate('/membership')">会员</button>
        <button :class="{ active: path === '/playback' }" @click="navigate('/playback')">收听记录</button>
        <button :class="{ active: path === '/help' }" @click="navigate('/help')">帮助</button>
        <button :class="{ active: path === '/history' }" :aria-current="path === '/history' ? 'page' : undefined" @click="navigate('/history')">历史</button>
        <button :class="{ active: path.startsWith('/me') }" :aria-current="path.startsWith('/me') ? 'page' : undefined" @click="navigate('/me')">我的</button>
      </nav>
      <div class="account">
        <select v-model="selectedUser" aria-label="切换体验账号" @change="establishSession">
          <option v-for="user in demoUsers" :key="user.id" :value="user.id">{{ user.name }}</option>
        </select>
      </div>
    </header>

    <main :class="['page', { 'chat-page': path === '/chat' || path === '/' }]">
      <div v-if="error" class="alert error" role="alert">{{ error }} <button aria-label="关闭错误提示" @click="error = ''">×</button></div>
      <div v-if="notice" class="alert success" role="status">{{ notice }} <button aria-label="关闭成功提示" @click="notice = ''">×</button></div>

      <template v-if="isCommercePage">
        <ListeningPages v-if="session.token && !loading" :key="selectedUser" :token="session.token" :route="route" :user="session.user" @navigate="navigate" @consult="consultObject" @ask="openQuestion" />
      </template>

      <template v-else-if="path === '/chat' || path === '/'">
        <section class="chat-layout">
          <div class="chat-workspace">
            <section class="chat-intro">
              <div><p class="eyebrow">AI CUSTOMER SERVICE</p><h1>有问题，直接问</h1><p>可以咨询内容、会员、订单和收听进度，也能申请退款、提交工单或转人工。</p></div>
              <div class="chat-status">
                <button class="button button--secondary" :disabled="loading || ['QUEUED', 'HUMAN'].includes(conversationMode)" @click="requestHuman">转人工</button>
                <button class="button button--ghost" :disabled="loading || ['QUEUED', 'HUMAN'].includes(conversationMode)" @click="newChat">新会话</button>
                <span :class="['service-mode', conversationMode.toLowerCase()]">{{ serviceLabel }}</span>
                <span :class="['connection', chatState]">{{ chatState === 'connected' ? '在线' : '连接中' }}</span>
              </div>
            </section>
            <div class="chat-service-links" aria-label="业务服务入口">
              <button class="button button--ghost" @click="navigate('/mall')">选购内容</button>
              <button class="button button--ghost" @click="navigate('/membership')">会员开通</button>
              <button class="button button--ghost" @click="navigate('/me')">我的订单 / 支付</button>
              <button class="button button--ghost" @click="navigate('/me/refunds')">退款进度</button>
              <button class="button button--ghost" @click="navigate('/help')">FAQ / 平台指南</button>
            </div>
            <section ref="messageList" class="messages" aria-label="对话消息" aria-live="polite">
              <div v-if="!messages.length" class="empty-chat">
                <strong>可以试试</strong>
                <button v-for="question in ['推荐评分高的悬疑有声书', '有哪些广播剧', '推荐儿童故事', '有哪些知识课程', '推荐播客']" :key="question" @click="draft = question; sendMessage()">{{ question }}</button>
                <button @click="draft = '查询我的播放记录'; sendMessage()">查询我的播放记录</button>
                <button @click="draft = '我要申请退款'; sendMessage()">我要申请退款</button>
              </div>
              <article v-for="(message, index) in messages" :key="index" :class="['message', message.role.toLowerCase()]">
                <span class="avatar">{{ message.role === 'USER' ? '我' : message.role === 'HUMAN' ? '人' : 'AI' }}</span>
                <div class="bubble">
                  <div v-if="message.role === 'USER'" class="message-text">{{ messageText(message) }}</div>
                  <div v-else class="message-text markdown-body" v-html="messageHtml(message)"></div>
                  <small v-if="message.delivery_status === 'sending'" class="delivery-state">发送中</small>
                  <small v-else-if="message.delivery_status === 'failed'" class="delivery-state failed">发送失败</small>
                  <div v-if="messageChoices(message).length" class="choice-list" aria-label="请选择咨询对象">
                    <button
                      v-for="choice in messageChoices(message)"
                      :key="`${choice.object_type}:${choice.object_id}`"
                      :disabled="choiceSending"
                      @click="selectChoice(choice)"
                    >
                      <span><strong>{{ choice.label }}</strong><small>{{ choice.description }}</small></span>
                      <b>→</b>
                    </button>
                  </div>
                  <button v-if="actionHref(message)" class="action-card" @click="navigate(actionHref(message))">
                    <span><strong>{{ message.content.page_action.label }}</strong><small>{{ message.content.page_action.description }}</small></span><b>→</b>
                  </button>
                </div>
              </article>
              <article
                v-if="aiProcessingMessage"
                :class="['message', 'ai-processing', aiProcessingState]"
                role="status"
                aria-live="polite"
              >
                <span class="avatar">AI</span>
                <div class="bubble processing-bubble">
                  <span v-if="aiProcessingState === 'active'" class="processing-dots" aria-hidden="true">
                    <i></i><i></i><i></i>
                  </span>
                  <span v-else class="processing-failed-mark" aria-hidden="true">!</span>
                  <span>{{ aiProcessingMessage }}</span>
                </div>
              </article>
            </section>
            <div class="chat-footer">
              <div v-if="activeTask && conversationMode === 'AI'" class="task-banner">
                <span>当前：{{ taskLabel }}</span>
                <button v-if="activeTask.status === 'awaiting_confirmation'" class="button button--primary" @click="draft = '确认提交'; sendMessage()">确认提交</button>
                <button class="button button--danger" @click="draft = '取消任务'; sendMessage()">取消当前任务</button>
              </div>
              <form class="composer" @submit.prevent="sendMessage">
                <textarea v-model="draft" rows="2" aria-label="输入客服问题" placeholder="描述听书问题；退款和工单将在提交前请你确认" @keydown="onComposerKeydown" />
                <button class="button button--primary" :disabled="!draft.trim()">发送</button>
              </form>
            </div>
          </div>
        </section>
      </template>

      <template v-else-if="path === '/history'">
        <section class="history-hero">
          <div>
            <p class="eyebrow">CONVERSATION ARCHIVE</p>
            <h1>历史会话</h1>
            <p>按照会话开始时间整理，展开即可回看当时的完整咨询记录。</p>
          </div>
          <span>{{ historyGroups.length }} 次会话</span>
        </section>

        <section class="history-list" aria-label="历史会话列表">
          <article
            v-for="(group, index) in historyGroups"
            :key="group.id"
            :class="['history-group', { expanded: expandedConversationIds.has(group.id) }]"
          >
            <button
              class="history-group-head"
              :aria-expanded="expandedConversationIds.has(group.id)"
              @click="toggleHistoryGroup(group.id)"
            >
              <span class="history-index">{{ String(index + 1).padStart(2, '0') }}</span>
              <span class="history-summary">
                <span>
                  <strong>{{ group.title }}</strong>
                  <b v-if="group.id === conversationId">当前会话</b>
                </span>
                <small>{{ group.preview }}</small>
              </span>
              <span class="history-count">{{ group.messages.length }} 条 <b>⌄</b></span>
            </button>

            <div v-if="expandedConversationIds.has(group.id)" class="history-transcript">
              <article
                v-for="(message, msgIndex) in group.messages"
                :key="msgIndex"
                :class="['history-message', message.role.toLowerCase()]"
              >
                <span>{{ message.role === 'USER' ? '我' : message.role === 'HUMAN' ? '人工客服' : 'AI 客服' }}</span>
                <div>
                  <p>{{ messageText(message) }}</p>
                </div>
              </article>
            </div>
          </article>

          <div v-if="!historyGroups.length" class="empty-state">
            <h2>还没有历史会话</h2>
            <p>完成第一次咨询后，会话记录会显示在这里。</p>
          </div>
        </section>
      </template>

    </main>
  </div>
</template>
