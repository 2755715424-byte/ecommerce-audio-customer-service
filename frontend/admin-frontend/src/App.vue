<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { adminApi, createRealtimeConnection, login } from './api'

const section = ref('handoffs')
const account = ref(localStorage.getItem('staff_id') || 'agent_001')
const session = reactive({ token: '', principal: null, name: '' })
const accepting = ref(false)
const error = ref('')
const notice = ref('')
watch(notice, (val) => {
  if (val) setTimeout(() => { notice.value = '' }, 2500)
})
const handoffs = ref([])
const selectedHandoff = ref(null)
const conversation = ref(null)
const transcriptRef = ref(null)
const reply = ref('')
const sendingReply = ref(false)
const runs = ref([])
const selectedRun = ref(null)
const knowledgeChunks = ref([])
const pdfFile = ref(null)
const uploading = ref(false)
const knowledgeMode = ref('documents')
const faqs = ref([])
const savingFaq = ref(false)
const faqForm = reactive({ id: '', question: '', answer: '', keywords: '', category: '会员', source: '', enabled: true, is_demo: false })
const metrics = reactive({ service: {}, commerce: {}, ai: {} })
const tickets = ref([])
const selectedTicket = ref(null)
const ticketResult = ref('')
let realtime
let authRecovering = false

const isAdmin = computed(() => account.value.startsWith('admin_'))
const canManageSelectedHandoff = computed(() => (
  selectedHandoff.value?.status === 'ACTIVE'
  && selectedHandoff.value.staff_id === session.principal?.user_id
))

function messageText(message) {
  const content = message.content || {}
  return content.text || content.blocks?.map((item) => item.content).join('\n\n') || '对象消息'
}

function isSystemNotice(message) {
  if (message.role !== 'HUMAN') return false
  const text = messageText(message)
  return text.includes('已经接入') || text.includes('已接入') || text.includes('由 AI')
}

function scrollToBottom() {
  nextTick(() => transcriptRef.value?.scrollTo({ top: transcriptRef.value.scrollHeight, behavior: 'smooth' }))
}

async function authenticate() {
  section.value = 'handoffs'
  localStorage.setItem('staff_id', account.value)
  await execute(async () => {
    const result = await login(account.value)
    session.token = result.access_token
    session.principal = result.principal
    session.name = result.display_name
    realtime?.close()
    realtime = null
    {
      let hasConnected = false
      realtime = createRealtimeConnection(session.token, {
        onAuthError: async () => {
          if (authRecovering) return
          authRecovering = true
          try {
            session.token = ''
            localStorage.removeItem('staff_token')
            await authenticate()
          } finally {
            authRecovering = false
          }
        },
        onState: (state) => {
          if (state !== 'connected') return
          if (hasConnected) loadHandoffs().catch((cause) => { error.value = cause.message })
          hasConnected = true
        },
        onEvent: (event) => {
          if (section.value !== 'handoffs') return
          if (event.role === 'USER') {
            if (selectedHandoff.value) {
              openHandoff(selectedHandoff.value).catch((cause) => { error.value = cause.message })
            }
          } else {
            loadHandoffs().catch((cause) => { error.value = cause.message })
          }
        },
      })
    }
    await loadSection()
  })
}

async function loadSection() {
  selectedRun.value = null
  if (section.value === 'handoffs') await loadHandoffs()
  if (section.value === 'observability') await loadObservability()
  if (section.value === 'knowledge') await loadKnowledge()
  if (section.value === 'tickets') await loadTickets()
}

async function loadTickets() {
  await execute(async () => { tickets.value = await adminApi.tickets(session.token) })
}

async function updateTicket(status) {
  if (!selectedTicket.value || ticketResult.value.trim().length < 2) return
  await execute(async () => {
    await adminApi.updateTicket(session.token, selectedTicket.value.id, status, ticketResult.value.trim())
    const id = selectedTicket.value.id
    await loadTickets()
    selectedTicket.value = tickets.value.find(ticket => ticket.id === id)
    ticketResult.value = ''
    notice.value = '工单处理记录已保存'
  })
}

async function loadKnowledge() {
  await execute(async () => {
    const [chunks, entries] = await Promise.all([adminApi.knowledgeList(session.token), adminApi.faqList(session.token)])
    knowledgeChunks.value = chunks
    faqs.value = entries
  })
}

function editFaq(entry = null) {
  Object.assign(faqForm, entry ? { ...entry, keywords: entry.keywords.join('，') } : { id: '', question: '', answer: '', keywords: '', category: '会员', source: '', enabled: true, is_demo: false })
}

async function saveFaq() {
  if (savingFaq.value) return
  savingFaq.value = true
  error.value = ''
  try {
    const { id, updated_at, ...body } = faqForm
    body.keywords = body.keywords.split(/[,，\n]/).map(word => word.trim()).filter(Boolean)
    const saved = await adminApi.saveFaq(session.token, id, body)
    await loadKnowledge()
    editFaq(saved)
    notice.value = 'FAQ 已保存'
  } catch (cause) {
    error.value = cause.message
  } finally {
    savingFaq.value = false
  }
}

function onFileChange(event) {
  pdfFile.value = event.target.files?.[0] || null
}

async function submitKnowledgeUpload() {
  if (!pdfFile.value) return
  uploading.value = true
  error.value = ''
  try {
    const res = await adminApi.uploadKnowledge(session.token, pdfFile.value)
    notice.value = `已上传 ${res.file_name}`
    pdfFile.value = null
    await loadKnowledge()
  } catch (cause) {
    error.value = cause.message
  } finally {
    uploading.value = false
  }
}

async function loadHandoffs() {
  handoffs.value = await adminApi.handoffs(session.token)
  if (selectedHandoff.value) {
    selectedHandoff.value = handoffs.value.find((item) => item.id === selectedHandoff.value.id) || null
    if (selectedHandoff.value) await openHandoff(selectedHandoff.value)
  }
}

async function openHandoff(item) {
  selectedHandoff.value = item
  conversation.value = await adminApi.messages(session.token, item.id)
  scrollToBottom()
}

async function acceptHandoff() {
  accepting.value = true
  error.value = ''
  try {
    await adminApi.accept(session.token, selectedHandoff.value.id)
    await loadHandoffs()
  } catch (cause) {
    if (cause.status === 409) {
      const handoffId = selectedHandoff.value?.id
      await loadHandoffs()
      const handoff = handoffs.value.find((item) => item.id === handoffId)
      notice.value = handoff?.staff_id
        ? `该工单已被客服 ${handoff.staff_id} 接入`
        : '该工单已被其他客服接入'
    } else {
      error.value = cause.message
    }
  } finally {
    accepting.value = false
  }
}

function onReplyKeydown(event) {
  if (event.key !== 'Enter' || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!event.repeat) sendReply()
}

async function sendReply() {
  const text = reply.value.trim()
  if (!text || sendingReply.value || !canManageSelectedHandoff.value || !conversation.value) return
  const handoffId = selectedHandoff.value.id
  const currentConversation = conversation.value
  sendingReply.value = true
  try {
    await execute(async () => {
      await adminApi.reply(session.token, handoffId, text)
      currentConversation.messages.push({ role: 'HUMAN', content: { text } })
      if (selectedHandoff.value?.id === handoffId) {
        reply.value = ''
        scrollToBottom()
      }
    })
  } finally {
    sendingReply.value = false
  }
}

async function resolveHandoff() {
  if (!confirm('确认结束人工服务并交还 AI 客服？')) return
  await execute(async () => {
    await adminApi.resolve(session.token, selectedHandoff.value.id)
    selectedHandoff.value = null
    conversation.value = null
    notice.value = '人工服务已结束'
    await loadHandoffs()
  })
}

async function loadObservability() {
  const requests = [
    adminApi.runs(session.token)
      .then((value) => { runs.value = value })
      .catch(() => { runs.value = [] }),
  ]
  if (isAdmin.value) {
    requests.push(
      adminApi.serviceMetrics(session.token)
        .then((value) => { metrics.service = value })
        .catch(() => { metrics.service = {} }),
      adminApi.commerceSummary(session.token)
        .then((value) => { metrics.commerce = value })
        .catch(() => { metrics.commerce = {} }),
      adminApi.aiMetrics(session.token)
        .then((value) => { metrics.ai = value })
        .catch(() => { metrics.ai = {} }),
    )
  }
  await Promise.allSettled(requests)
}

async function inspectRun(run) {
  await execute(async () => { selectedRun.value = await adminApi.run(session.token, run.id) })
}

async function execute(action) {
  error.value = ''
  try { await action() } catch (cause) { error.value = cause.message }
}

onMounted(authenticate)
onBeforeUnmount(() => {
  realtime?.close()
})
</script>

<template>
  <div class="admin-shell">
    <header class="topbar">
      <button class="brand" aria-label="小二听书，返回人工工作台" @click="section = 'handoffs'; loadSection()"><span>小二</span> 听书</button>
      <nav aria-label="后台主导航">
        <button :class="{ active: section === 'tickets' }" @click="section = 'tickets'; loadSection()">听书工单</button>
        <button :class="{ active: section === 'handoffs' }" :aria-current="section === 'handoffs' ? 'page' : undefined" @click="section = 'handoffs'; loadSection()">人工工作台</button>
        <button v-if="isAdmin" :class="{ active: section === 'observability' }" :aria-current="section === 'observability' ? 'page' : undefined" @click="section = 'observability'; loadSection()">监控指标</button>
        <button v-if="isAdmin" :class="{ active: section === 'knowledge' }" :aria-current="section === 'knowledge' ? 'page' : undefined" @click="section = 'knowledge'; loadSection()">知识库</button>
      </nav>
      <div class="account">
        <select v-model="account" aria-label="切换后台账号" @change="authenticate"><option value="admin_001">系统管理员</option><option value="agent_001">客服小周</option></select>
        <small>{{ session.principal?.role || 'loading' }}</small>
      </div>
    </header>

    <main class="admin-main">
      <div v-if="error" class="alert error" role="alert">{{ error }} <button aria-label="关闭错误提示" @click="error = ''">×</button></div>
      <div v-if="notice" class="alert success" role="status">{{ notice }} <button aria-label="关闭成功提示" @click="notice = ''">×</button></div>

      <section v-if="section === 'handoffs'" class="workspace">
        <div class="queue panel">
          <div class="panel-title"><h2>待处理会话</h2><span>{{ handoffs.length }}</span></div>
          <div class="queue-scroll">
            <button v-for="item in handoffs" :key="item.id" :class="['queue-item', { active: selectedHandoff?.id === item.id }]" @click="openHandoff(item)">
              <span class="customer-avatar">{{ item.user_id.slice(-2) }}</span><span><strong>{{ item.user_id }}</strong><small>{{ item.summary }}</small></span><b>{{ item.status === 'ACTIVE' ? `处理中 · ${item.staff_id}` : '等待' }}</b>
            </button>
            <div v-if="!handoffs.length" class="empty"><strong>队列已清空</strong><span>当前没有需要人工介入的会话</span></div>
          </div>
        </div>
        <div class="conversation panel">
          <template v-if="selectedHandoff && conversation">
            <div class="conversation-head">
              <div><strong>{{ selectedHandoff.user_id }}</strong><small>{{ selectedHandoff.summary }}</small></div>
              <div>
                <button class="button button--primary" v-if="selectedHandoff.status === 'WAITING'" :disabled="accepting" @click="acceptHandoff">{{ accepting ? '接入中…' : '接入会话' }}</button>
                <button v-else-if="canManageSelectedHandoff" class="button button--danger" @click="resolveHandoff">结束服务</button>
                <template v-else>
                  <small>由 {{ selectedHandoff.staff_id }} 处理中</small>
                </template>
              </div>
            </div>
            <div ref="transcriptRef" class="transcript" aria-label="会话记录" aria-live="polite">
              <template v-for="(message, index) in conversation.messages" :key="index">
                <div v-if="isSystemNotice(message)" class="system-notice"><span>{{ messageText(message) }}</span></div>
                <article v-else :class="message.role.toLowerCase()"><small>{{ message.role }}</small><p>{{ messageText(message) }}</p></article>
              </template>
            </div>
            <form class="reply-box" @submit.prevent="sendReply">
              <textarea
                v-model="reply"
                rows="2"
                aria-label="回复用户"
                :disabled="!canManageSelectedHandoff"
                :readonly="sendingReply"
                :placeholder="canManageSelectedHandoff ? '回复用户（Enter 发送，Shift+Enter 换行）' : selectedHandoff.status === 'WAITING' ? '接入后回复用户' : '由 ' + selectedHandoff.staff_id + ' 处理中'"
                @keydown="onReplyKeydown"
              />
              <button class="button button--primary" :disabled="!canManageSelectedHandoff || sendingReply || !reply.trim()">{{ sendingReply ? '发送中…' : '发送' }}</button>
            </form>
          </template>
          <div v-else class="empty large"><strong>选择一条会话</strong><span>查看上下文并接入人工服务</span></div>
        </div>
      </section>

      <section v-else-if="section === 'knowledge'" class="knowledge-section">
        <div class="knowledge-tabs" aria-label="知识类型">
          <button :class="['button', knowledgeMode === 'documents' ? 'button--primary' : 'button--secondary']" @click="knowledgeMode = 'documents'">通用知识文档</button>
          <button :class="['button', knowledgeMode === 'faq' ? 'button--primary' : 'button--secondary']" @click="knowledgeMode = 'faq'">FAQ 标准问答</button>
        </div>
        <div v-if="knowledgeMode === 'documents'" class="knowledge-layout">
        <form class="panel upload" @submit.prevent="submitKnowledgeUpload">
          <p>KNOWLEDGE</p>
          <div><h2>上传知识文档</h2><small>平台规则、使用指南与常见问题，支持 PDF、Markdown 和文本。</small></div>
          <label>选择文档<input type="file" accept=".pdf,.md,.txt" @change="onFileChange" /></label>
          <button class="button button--primary" :disabled="!pdfFile || uploading">{{ uploading ? '文档入库中…' : '上传文档' }}</button>
        </form>
        <div class="panel documents">
          <div class="panel-title"><h2>已入库知识切片</h2><span>{{ knowledgeChunks.length }}</span></div>
          <div class="document-scroll">
            <table v-if="knowledgeChunks.length">
              <thead><tr><th>来源文件 / ID</th><th>切片内容</th></tr></thead>
              <tbody>
                <tr v-for="chunk in knowledgeChunks" :key="chunk.id">
                  <td><strong>{{ chunk.file_name }}</strong><small>{{ chunk.id }}</small></td>
                  <td>{{ chunk.content }}</td>
                </tr>
              </tbody>
            </table>
            <div v-else class="empty large"><strong>暂无知识切片</strong><span>请在左侧上传知识文档</span></div>
          </div>
        </div>
        </div>
        <div v-else class="knowledge-layout faq-layout">
          <form class="panel upload faq-editor" @submit.prevent="saveFaq">
            <div class="panel-title"><h2>{{ faqForm.id ? '编辑 FAQ' : '新增 FAQ' }}</h2><button class="button button--ghost" type="button" @click="editFaq()">新建</button></div>
            <label>标准问题<input v-model="faqForm.question" required minlength="2" maxlength="300" /></label>
            <label>分类<input v-model="faqForm.category" required maxlength="80" /></label>
            <label>匹配关键词（逗号分隔）<input v-model="faqForm.keywords" /></label>
            <label>标准答案<textarea v-model="faqForm.answer" rows="6" required minlength="2" maxlength="10000" /></label>
            <label>来源 / 规则版本<input v-model="faqForm.source" required minlength="2" maxlength="200" placeholder="例如：会员服务规则 2026-12 版" /></label>
            <label class="check-field"><input v-model="faqForm.enabled" type="checkbox" />启用此问答</label>
            <label class="check-field"><input v-model="faqForm.is_demo" type="checkbox" />演示资料</label>
            <button class="button button--primary" :disabled="savingFaq">{{ savingFaq ? '保存中…' : '保存 FAQ' }}</button>
          </form>
          <div class="panel documents">
            <div class="panel-title"><h2>FAQ 标准问答</h2><span>{{ faqs.length }}</span></div>
            <div class="document-scroll faq-list">
              <button v-for="entry in faqs" :key="entry.id" :class="['faq-entry', { active: faqForm.id === entry.id }]" @click="editFaq(entry)">
                <strong>{{ entry.question }}</strong>
                <small>{{ entry.category }} · {{ entry.enabled ? '已启用' : '已停用' }}{{ entry.is_demo ? ' · 演示' : '' }}</small>
                <p>{{ entry.answer }}</p><small>来源：{{ entry.source }}</small>
              </button>
              <div v-if="!faqs.length" class="empty"><strong>暂无 FAQ</strong><span>在左侧维护有来源的标准问答</span></div>
            </div>
          </div>
        </div>
      </section>

      <section v-else-if="section === 'tickets'" class="workspace">
        <div class="queue panel"><div class="panel-title"><h2>听书问题工单</h2><button class="button button--ghost" @click="loadTickets">刷新</button></div><div class="queue-scroll"><button v-for="ticket in tickets" :key="ticket.id" :class="['queue-item', 'ticket-item', { active: selectedTicket?.id === ticket.id }]" @click="selectedTicket = ticket; ticketResult = ''"><span><strong>{{ ticket.ticket_title }}</strong><small>{{ ticket.ticket_no }} · 用户 {{ ticket.user_id }}</small></span><b>{{ {submitted:'待处理',processing:'处理中',resolved:'已解决',closed:'已关闭'}[ticket.ticket_status] || ticket.ticket_status }}</b></button></div></div>
        <div class="conversation panel"><template v-if="selectedTicket"><div class="conversation-head"><div><strong>{{ selectedTicket.ticket_title }}</strong><small>{{ selectedTicket.ticket_no }} · {{ selectedTicket.ticket_type }}</small></div></div><div class="transcript"><p>{{ selectedTicket.ticket_content }}</p><p>关联对象：{{ selectedTicket.related_type }} {{ selectedTicket.related_id || '无' }}</p><h3>最近处理记录</h3><p>{{ selectedTicket.handle_result || '尚未处理' }}</p></div><form class="reply-box ticket-reply" @submit.prevent="updateTicket('resolved')"><textarea v-model="ticketResult" rows="3" :disabled="selectedTicket.ticket_status === 'closed'" aria-label="工单处理说明" placeholder="填写核实情况与处理说明" /><div class="ticket-actions"><button class="button button--secondary" type="button" :disabled="ticketResult.trim().length < 2 || !['submitted','processing'].includes(selectedTicket.ticket_status)" @click="updateTicket('processing')">记录跟进</button><button class="button button--primary" :disabled="ticketResult.trim().length < 2 || !['submitted','processing'].includes(selectedTicket.ticket_status)">标记解决</button><button class="button button--danger" type="button" :disabled="ticketResult.trim().length < 2 || selectedTicket.ticket_status === 'closed'" @click="updateTicket('closed')">关闭工单</button></div></form></template><div v-else class="empty large"><strong>选择听书工单</strong><span>跟进播放异常、投诉、退款或账号问题</span></div></div>
      </section>

      <section v-else class="observability-layout">
        <div v-if="isAdmin" class="metrics"><article><span>AI Runs</span><strong>{{ metrics.ai.agent_runs || 0 }}</strong><small>平均 {{ metrics.ai.average_latency_ms || 0 }} ms</small></article><article><span>Token 用量</span><strong>{{ (metrics.ai.input_tokens || 0) + (metrics.ai.output_tokens || 0) }}</strong><small>输入 {{ metrics.ai.input_tokens || 0 }} · 输出 {{ metrics.ai.output_tokens || 0 }}</small></article><article><span>会话</span><strong>{{ metrics.service.conversations || 0 }}</strong><small>{{ metrics.service.queued || 0 }} 个排队</small></article><article><span>人工介入</span><strong>{{ metrics.service.handoffs || 0 }}</strong><small>{{ metrics.service.human || 0 }} 个进行中</small></article><article><span>售后单</span><strong>{{ metrics.commerce.after_sales || 0 }}</strong><small>{{ metrics.commerce.orders || 0 }} 笔订单</small></article></div>
        <div class="audit-grid">
          <div class="panel runs"><div class="panel-title"><h2>最近运行</h2><span>{{ runs.length }}</span></div><button v-for="run in runs" :key="run.id" class="run-row" @click="inspectRun(run)"><span><strong>{{ run.id }}</strong><small>{{ run.conversation_id }} · {{ run.model_name }}</small></span><span :class="['state', run.state.toLowerCase()]">{{ run.state }}</span><b>{{ run.latency_ms || 0 }} ms</b></button></div>
          <div class="panel inspection"><template v-if="selectedRun"><div class="panel-title"><h2>Run 详情</h2><span>{{ selectedRun.run.state }}</span></div><dl><dt>Prompt</dt><dd>{{ selectedRun.run.prompt_version }}</dd><dt>Tokens</dt><dd>输入 {{ selectedRun.run.input_tokens || 0 }} · 输出 {{ selectedRun.run.output_tokens || 0 }}</dd><dt>Outcome</dt><dd><pre>{{ JSON.stringify(selectedRun.run.outcome, null, 2) }}</pre></dd></dl><h3>工具调用</h3><article v-for="call in selectedRun.tool_calls" :key="call.tool_call_id" class="tool-call"><strong>{{ call.tool_name }}</strong><small>{{ call.latency_ms }} ms</small><pre>{{ JSON.stringify(call.arguments, null, 2) }}</pre></article></template><div v-else class="empty large"><strong>选择一次 Run</strong><span>查看最终结果与业务工具调用与提交确认审计</span></div></div>
        </div>
      </section>
    </main>
  </div>
</template>
