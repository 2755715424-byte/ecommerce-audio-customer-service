<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { commerceApi, newId } from './api'
import HelpCenter from './HelpCenter.vue'

const props = defineProps({ token: String, route: String, user: Object })
const emit = defineEmits(['navigate', 'consult', 'ask'])
const path = computed(() => props.route.split('?')[0])
const query = computed(() => new URLSearchParams(props.route.split('?')[1] || ''))
const albumId = computed(() => path.value.match(/^\/albums\/(\d+)$/)?.[1])
const orderNo = computed(() => path.value.match(/^\/me\/orders\/([^/]+)(?:\/pay)?$/)?.[1])
const isPay = computed(() => path.value.endsWith('/pay'))
const recordKind = computed(() => path.value === '/me/refunds' ? 'refund' : 'payment')
const busy = ref(false)
const submitting = ref(false)
const error = ref('')
const success = ref('')
const albums = ref([])
const total = ref(0)
const channels = ref([])
const activeChannel = computed(() => channels.value.find(entry => entry.contentType === filters.contentType))
const featuredChannels = computed(() => channels.value.filter(entry => entry.contentType !== 'program'))
const catalogTotal = computed(() => channels.value.reduce((sum, entry) => sum + entry.total, 0))
const album = ref(null)
const tracks = ref({ list: [], total: 0, pageNo: 1 })
const plans = ref({ plans: [], currentMember: null })
const orders = ref([])
const order = ref(null)
const quote = ref(null)
const options = ref({ channels: [], wallet: null })
const records = ref([])
const paymentChannel = ref('')
const demoConfirmed = ref(false)
const filters = reactive({ keyword: '', contentType: '', priceType: '', sortBy: 'discovery', timeRange: 'recent', orderNo: '', paymentNo: '', refundNo: '' })
const pageNo = computed(() => Number(query.value.get('pageNo') || 1))
const item = computed(() => ({ itemType: query.value.get('itemType'), itemId: Number(query.value.get('itemId')) }))
const currentMember = computed(() => plans.value.currentMember)
const memberActive = computed(() => currentMember.value?.memberStatus === 'active' && new Date(currentMember.value.validTo?.replace(' ', 'T')) >= new Date())
const pending = status => ['created', 'paying'].includes(status)
const payable = computed(() => Number(order.value?.details?.order?.payableAmount ?? order.value?.total_amount ?? 0))
const walletEnough = computed(() => options.value.wallet?.wallet_status === 'active' && options.value.wallet.currency_code === (order.value?.details?.order?.currencyCode || 'CNY') && Number(options.value.wallet.available_amount) >= payable.value)
const canPay = computed(() => !submitting.value && pending(order.value?.status) && paymentChannel.value && (paymentChannel.value === 'balance' ? walletEnough.value : demoConfirmed.value))
const money = (value, currency = 'CNY') => (currency === 'CNY' ? '¥' : currency + ' ') + Number(value || 0).toFixed(2)
const typeLabel = type => ({ audiobook: '有声书', radio_drama: '广播剧', radio: '广播剧', children_story: '儿童故事', course: '知识课程', podcast: '播客', program: '其他节目' }[type] || '音频内容')
const contentKind = entry => entry.contentType || entry.albumType
const trackUnit = kind => kind === 'course' ? '课时' : kind === 'audiobook' ? '章' : '集'
const roleLabel = role => ({ teacher: '讲师', instructor: '讲师', lecturer: '讲师', host: '主持人', actor: '配音', voice_actor: '配音', cast: '配音' }[role] || '演播')
const durationText = seconds => seconds ? Math.floor(seconds / 3600) + ' 小时 ' + Math.ceil((seconds % 3600) / 60) + ' 分钟' : '暂无时长资料'
const detailPeople = computed(() => {
  if (!album.value) return []
  const kind = contentKind(album.value.album)
  const narrators = album.value.narrators || []
  const names = roles => narrators.filter(row => roles.includes(row.narratorRole)).map(row => row.narratorName).filter(Boolean).join('、') || '暂无资料'
  const author = album.value.authors?.map(row => row.authorName).filter(Boolean).join('、') || '暂无资料'
  if (kind === 'course') return [{ label: '讲师', value: names(['teacher', 'instructor', 'lecturer']) }, { label: '演播', value: names(['main', 'narrator']) }]
  if (kind === 'podcast') return [{ label: '主持人', value: names(['host']) }, { label: '演播', value: names(['main', 'narrator']) }]
  if (kind === 'radio_drama') return [{ label: '原著', value: author }, { label: '配音演员', value: names(['actor', 'voice_actor', 'cast']) }, { label: '演播', value: names(['main', 'narrator']) }]
  return [{ label: '作者', value: author }, { label: '主播', value: names(['main', 'narrator']) }]
})
const priceLabel = (type, amount) => ({ free: '免费收听', vip_free: '会员免费', track_paid: '按章节购买', limited_free: '限时优惠' }[type] || (type === 'album_paid' ? money(amount) : '查看价格'))
const statusLabel = value => ({ created: '待支付', paying: '支付中', paid: '已支付', success: '成功', failed: '失败', closed: '已关闭', processing: '处理中', requested: '已申请', approved: '已通过', rejected: '已拒绝', cancelled: '已取消', refunding: '退款中', refunded: '已退款' }[value] || value)
const channelLabel = value => ({ wechat_pay: '微信支付', alipay: '支付宝', balance: '钱包余额', apple_pay: 'Apple Pay', coupon: '优惠券' }[value] || value)
const dateText = value => value ? String(value).replace('T', ' ').slice(0, 19) : '—'
const benefits = plan => Object.entries(plan.benefitPayload || {}).map(([key, value]) => {
  const label = ({ vip_free: '会员内容畅听', ad_free: '免广告', download: '支持离线下载', discount: '专属折扣', download_limit: '下载额度', offline_download: '支持离线下载', exclusive_content: '专属内容' })[key]
  return label && value ? (typeof value === 'boolean' ? label : label + '：' + value) : ''
}).filter(Boolean)
const canChoosePlan = plan => !memberActive.value || currentMember.value.memberLevel === plan.memberLevel
function data(result) { if (result.success === false || (result.success !== true && result.code !== 0)) throw new Error(result.message || '加载失败'); return result.data }
function go(to) { emit('navigate', to) }
function buy(itemType, itemId) { go('/checkout?' + new URLSearchParams({ itemType, itemId })) }
function scrollToTracks() { document.getElementById('track-list')?.scrollIntoView({ behavior: 'smooth' }) }
function consult(id, name) { emit('consult', 'book', String(id), name) }
function searchCatalog(page = 1) { go('/mall?' + new URLSearchParams({ keyword: filters.keyword.trim(), contentType: filters.contentType, priceType: filters.priceType, sortBy: filters.sortBy, pageNo: page })) }
function selectChannel(kind) { filters.contentType = kind; searchCatalog() }
function clearCatalog() { go('/mall') }
function searchRecords() { go(path.value + '?' + new URLSearchParams({ timeRange: filters.timeRange, orderNo: filters.orderNo.trim(), paymentNo: filters.paymentNo.trim(), ...(recordKind.value === 'refund' ? { refundNo: filters.refundNo.trim() } : {}) })) }
function searchPlayback() { go('/playback?' + new URLSearchParams({ timeRange: filters.timeRange, keyword: filters.keyword.trim() })) }
let request = 0
async function load() {
  if (!props.token) return
  const current = ++request
  busy.value = true; error.value = ''; success.value = ''; demoConfirmed.value = false
  order.value = null; quote.value = null; album.value = null
  albums.value = []; records.value = []; orders.value = []
  for (const key of Object.keys(filters)) filters[key] = query.value.get(key) || (key === 'timeRange' ? 'recent' : key === 'sortBy' ? 'discovery' : '')
  if (!filters.contentType) filters.contentType = query.value.get('albumType') || ''
  const read = promise => promise.then(data)
  try {
    if (path.value === '/mall') {
      const params = new URLSearchParams({ keyword: filters.keyword, contentType: filters.contentType, priceType: filters.priceType, pageNo: pageNo.value, pageSize: 12, sortBy: filters.sortBy })
      const [response, channelData] = await Promise.all([read(commerceApi.albums(props.token, params)), read(commerceApi.channels(props.token))])
      if (current === request) { albums.value = response.list; total.value = response.total; channels.value = channelData.channels }
    } else if (albumId.value) {
      const values = await Promise.all([read(commerceApi.album(props.token, albumId.value)), read(commerceApi.tracks(props.token, albumId.value, query.value.get('pageNo') || 1))])
      if (current === request) { album.value = values[0]; tracks.value = values[1] }
    } else if (path.value === '/membership') {
      const response = await read(commerceApi.plans(props.token)); if (current === request) plans.value = response
    } else if (path.value === '/checkout') {
      const response = await read(commerceApi.quote(props.token, item.value)); if (current === request) quote.value = response
    } else if (orderNo.value) {
      const values = await Promise.all([read(commerceApi.order(props.token, orderNo.value)), ...(isPay.value ? [read(commerceApi.checkoutOptions(props.token))] : [])])
      if (current === request) {
        order.value = values[0]
        if (values[1]) { options.value = values[1]; paymentChannel.value = values[1].channels.includes('wechat_pay') ? 'wechat_pay' : 'balance' }
      }
    } else if (path.value === '/me') {
      const values = await Promise.all([read(commerceApi.orders(props.token)), read(commerceApi.plans(props.token))])
      if (current === request) { orders.value = values[0]; plans.value = values[1] }
    } else if (path.value === '/me/payments' || path.value === '/me/refunds') {
      const api = recordKind.value === 'refund' ? commerceApi.refundRecords : commerceApi.paymentRecords
      const response = await read(api(props.token, query.value.toString())); if (current === request) records.value = response.data.records
    } else if (path.value === '/playback') {
      const response = await read(commerceApi.playback(props.token, query.value.toString())); if (current === request) records.value = response.data.records
    }
  } catch (cause) { if (current === request) error.value = cause.message }
  finally { if (current === request) busy.value = false }
}
async function createOrder() {
  if (submitting.value || !quote.value) return
  submitting.value = true; error.value = ''
  const originalToken = props.token
  const identity = 'audio-checkout:' + props.user?.principal?.user_id + ':' + quote.value.itemType + ':' + quote.value.itemId
  let key = sessionStorage.getItem(identity)
  if (!key) { key = newId('purchase'); sessionStorage.setItem(identity, key) }
  try {
    const response = data(await commerceApi.createOrder(props.token, { ...item.value, expectedAmount: quote.value.amount, currencyCode: quote.value.currencyCode }, key))
    sessionStorage.removeItem(identity)
    if (props.token !== originalToken) return
    go('/me/orders/' + response.order.orderNo + '/pay')
  } catch (cause) { error.value = cause.message }
  finally { submitting.value = false }
}
async function pay() {
  if (!canPay.value) return
  submitting.value = true; error.value = ''
  const originalToken = props.token
  const number = orderNo.value
  try {
    data(await commerceApi.payOrder(originalToken, number, { paymentChannel: paymentChannel.value, demoConfirmed: demoConfirmed.value }))
    const response = data(await commerceApi.order(originalToken, number))
    if (props.token !== originalToken || orderNo.value !== number) return
    order.value = response
    success.value = '付款已完成，购买权益已生效。'
  } catch (cause) { error.value = cause.message }
  finally { submitting.value = false }
}
watch(() => [props.route, props.token], load, { immediate: true })
</script>

<template>
  <p v-if="error" class="inline-error" role="alert">{{ error }} <button class="button button--ghost" :disabled="busy || submitting" @click="load">重新加载</button></p>
  <p v-if="success" class="inline-success" role="status">{{ success }}</p>
  <div v-if="busy" class="empty-state" role="status"><h2>正在加载…</h2><p>正在读取最新业务数据。</p></div>
  <HelpCenter v-else-if="path === '/help'" :token="token" @ask="emit('ask', $event)" />

  <template v-else-if="path === '/mall'">
    <section class="mall-hero"><div><p class="eyebrow">AUDIO LIBRARY</p><h1>听见更多好内容</h1><p>有声书、广播剧、儿童故事、知识课程与播客，找到此刻想听的声音。</p></div><button class="button button--secondary" @click="go('/membership')">开通会员</button></section>
    <section class="content-channels" aria-label="音频内容频道">
      <button v-for="(entry, index) in featuredChannels" :key="entry.contentType" :data-channel="entry.contentType" :class="['channel-card', { selected: filters.contentType === entry.contentType }]" :aria-pressed="filters.contentType === entry.contentType" @click="selectChannel(entry.contentType)"><span class="channel-number">0{{ index + 1 }}</span><strong>{{ entry.label }} <b>↗</b></strong><span>{{ entry.description }}</span><small>{{ entry.total }} 部已上架</small></button>
    </section>
    <div class="catalog-heading"><div><h2>{{ activeChannel?.label || '全部内容' }}</h2><p>{{ activeChannel?.description || '各类精选交替呈现，继续探索喜欢的声音' }}</p></div><div class="service-tabs"><button class="button button--secondary" :aria-pressed="!filters.contentType" @click="selectChannel('')">全部 {{ catalogTotal }}</button><button class="button button--ghost" :aria-pressed="filters.contentType === 'program'" @click="selectChannel('program')">其他节目 {{ channels.find(entry => entry.contentType === 'program')?.total || 0 }}</button></div></div>
    <form class="service-filters" @submit.prevent="searchCatalog()">
      <label class="grow">搜索内容<input v-model="filters.keyword" maxlength="100" placeholder="搜索内容名称或简介" /></label>
      <label>内容类型<select v-model="filters.contentType" aria-label="内容类型"><option value="">全部类型</option><option v-for="entry in channels" :key="entry.contentType" :value="entry.contentType">{{ entry.label }}</option></select></label>
      <label>排序<select v-model="filters.sortBy" aria-label="内容排序"><option value="discovery">频道精选</option><option value="rating">评分优先</option><option value="popular">最多播放</option><option value="newest">最新上架</option></select></label>
      <label>购买方式<select v-model="filters.priceType" aria-label="购买方式"><option value="">全部方式</option><option value="free">免费</option><option value="vip_free">会员免费</option><option value="album_paid">整部购买</option><option value="track_paid">按章节购买</option></select></label>
      <button class="button button--primary">搜索内容</button>
    </form>
    <p class="muted">共 {{ total }} 部匹配内容 · 当前第 {{ pageNo }} 页</p>
    <section class="mall-grid" aria-label="音频内容列表">
      <article v-for="(entry, index) in albums" :key="entry.albumId" class="mall-card">
        <button class="mall-art album-art-button" :data-index="String(index + 1).padStart(2, '0')" :aria-label="'查看' + entry.albumTitle" @click="go('/albums/' + entry.albumId)"><div class="audio-cover" aria-hidden="true"><span>♫</span><strong>{{ typeLabel(contentKind(entry)) }}</strong></div></button>
        <div class="mall-card-body"><p><span class="content-type-badge">{{ typeLabel(contentKind(entry)) }}</span> {{ entry.categoryName }} · {{ entry.ratingScore }} 分</p><h2>{{ entry.albumTitle }}</h2><p>{{ roleLabel(entry.primaryNarrator?.narratorRole) }}：{{ entry.primaryNarrator?.narratorName || '暂无资料' }} · {{ entry.trackCount }} {{ trackUnit(contentKind(entry)) }}</p>
          <div class="mall-card-footer"><strong>{{ entry.entitled ? '可完整收听' : priceLabel(entry.priceType, entry.albumPriceAmount) }}</strong><button class="button button--primary" @click="go('/albums/' + entry.albumId)">{{ ['album_paid','track_paid'].includes(entry.priceType) && !entry.entitled ? '查看 / 购买' : '查看内容' }} <span>→</span></button></div>
        </div>
      </article>
      <div v-if="!albums.length" class="empty-state"><h2>暂无匹配内容</h2><p>当前筛选下没有匹配的已上架内容，请尝试其他关键词或购买方式。</p><button class="button button--secondary" @click="clearCatalog">清除筛选，查看全部内容</button></div>
    </section>
    <div class="pagination"><button class="button button--secondary" :disabled="pageNo <= 1" @click="searchCatalog(pageNo - 1)">上一页</button><span>{{ pageNo }} / {{ Math.max(1, Math.ceil(total / 12)) }}</span><button class="button button--secondary" :disabled="pageNo * 12 >= total" @click="searchCatalog(pageNo + 1)">下一页</button></div>
  </template>

  <template v-else-if="album">
    <button class="back" @click="go('/mall')">← 返回听书目录</button>
    <section class="content-hero panel">
      <div class="audio-cover detail-cover" aria-hidden="true"><span>♫</span><strong>{{ typeLabel(contentKind(album.album)) }}</strong></div>
      <div><p class="eyebrow">{{ typeLabel(contentKind(album.album)) }} / {{ album.album.category?.categoryName || 'AUDIO DETAIL' }}</p><h1>{{ album.album.albumTitle }}</h1><p class="muted">{{ album.album.trackCount }} {{ trackUnit(contentKind(album.album)) }} · {{ album.album.ratingScore }} 分 · {{ album.album.publishStatus === 'completed' ? '已完结' : '连载中' }}</p><p v-for="person in detailPeople" :key="person.label" class="muted">{{ person.label }}：{{ person.value }}</p><p class="muted">总时长：{{ durationText(album.album.totalDurationSeconds) }} · 最近更新：{{ dateText(album.album.updatedAt) }}</p>
        <p class="content-price">{{ album.userState.entitled ? '已拥有本内容' : priceLabel(album.priceRule?.priceType, album.priceRule?.albumPriceAmount) }}</p>
        <div class="service-tabs"><button v-if="['album_paid','limited_free'].includes(album.priceRule?.priceType) && !album.userState.entitled" class="button button--primary" @click="buy('album', album.album.albumId)">购买整部 {{ money(album.priceRule.albumPriceAmount) }}</button><button v-if="album.priceRule?.priceType === 'vip_free'" class="button button--primary" @click="go('/membership')">查看会员套餐</button><button v-if="album.priceRule?.priceType === 'track_paid'" class="button button--primary" @click="scrollToTracks">选择下方章节购买</button><button class="button button--secondary" @click="consult(album.album.albumId, album.album.albumTitle)">咨询这部内容</button></div>
      </div>
    </section>
    <article class="panel content-description"><h2>内容简介</h2><p v-if="contentKind(album.album) === 'course'" class="muted">适合人群：{{ album.album.audience || '暂无明确资料' }}</p><p class="business-text">{{ album.album.summary || '暂无内容简介' }}</p></article>
    <section id="track-list" class="panel"><header class="section-header"><div><h2>章节目录</h2><p>{{ album.priceRule?.priceType === 'track_paid' ? '单章 ' + money(album.priceRule.trackPriceAmount) + ' · 选择需要购买的章节' : '查看章节及购买权益状态' }}</p></div><span>{{ tracks.total }} 集</span></header>
      <div v-for="track in tracks.list" :key="track.trackId" class="track-row"><span><strong>{{ track.trackNo }}. {{ track.trackTitle }}</strong><small>{{ Math.ceil(track.durationSeconds / 60) }} 分钟 · {{ track.canPlayFull ? '可完整收听' : track.trialEndSeconds ? '可试听 ' + track.trialEndSeconds + ' 秒' : '需购买' }}</small></span><button v-if="track.needPurchase && album.priceRule?.priceType === 'track_paid'" class="button button--primary" @click="buy('track', track.trackId)">购买章节 {{ money(album.priceRule.trackPriceAmount) }}</button><span v-else class="status-pill">{{ track.canPlayFull ? '已解锁' : album.priceRule?.priceType === 'vip_free' ? '会员内容' : '购买整部解锁' }}</span></div>
      <p v-if="!tracks.list.length" class="muted">暂无已发布章节。</p>
      <div class="pagination"><button class="button button--secondary" :disabled="tracks.pageNo <= 1" @click="go('/albums/' + albumId + '?pageNo=' + (tracks.pageNo - 1))">上一页</button><span>{{ tracks.pageNo }} / {{ Math.max(1, Math.ceil(tracks.total / 20)) }}</span><button class="button button--secondary" :disabled="tracks.pageNo * 20 >= tracks.total" @click="go('/albums/' + albumId + '?pageNo=' + (tracks.pageNo + 1))">下一页</button></div>
    </section>
  </template>

  <template v-else-if="path === '/membership'">
    <section class="profile-card"><div><p class="eyebrow">MEMBERSHIP</p><h1>会员服务</h1><p>{{ memberActive ? currentMember.memberLevel.toUpperCase() + ' 会员 · 有效期至 ' + dateText(currentMember.validTo) : '开通会员，畅听会员专属内容' }}</p></div></section>
    <header class="section-header"><div><h2>选择会员套餐</h2><p>同等级续费会在当前有效期后顺延，付款后生效。</p></div><button class="button button--secondary" @click="go('/help')">查看会员权益</button></header>
    <section class="plan-grid"><article v-for="plan in plans.plans" :key="plan.planId" class="panel plan-card"><span class="status-pill">{{ plan.memberLevel.toUpperCase() }} · {{ plan.durationDays }} 天</span><h2>{{ plan.planName }}</h2><p class="content-price">{{ money(plan.salePriceAmount, plan.currencyCode) }} <del v-if="plan.originalPriceAmount > plan.salePriceAmount">{{ money(plan.originalPriceAmount, plan.currencyCode) }}</del></p><ul><li>会员有效期 {{ plan.durationDays }} 天</li><li v-for="benefit in benefits(plan)" :key="benefit">{{ benefit }}</li><li>具体权益范围以平台规则为准</li></ul><button class="button button--primary" :disabled="!canChoosePlan(plan)" @click="buy('vip_plan', plan.planId)">{{ !canChoosePlan(plan) ? '有效期内仅支持同等级续费' : memberActive ? '续费此套餐' : '开通此套餐' }}</button></article></section>
    <p v-if="!plans.plans.length" class="empty-state">暂无在售会员套餐。</p>
  </template>

  <template v-else-if="quote">
    <button class="back" @click="go(quote.itemType === 'vip_plan' ? '/membership' : '/mall')">← 返回选购</button><header class="page-header"><div><p class="eyebrow">CHECKOUT</p><h1>确认购买</h1></div><span class="status-pill">1 / 2 确认订单</span></header>
    <section class="panel checkout-summary"><h2>{{ quote.itemName }}</h2><p>{{ { album: '整部内容', track: '单个章节', vip_plan: '会员套餐' }[quote.itemType] }} · 数量 1</p><div class="total"><span>应付金额</span><strong>{{ money(quote.amount, quote.currencyCode) }}</strong></div><p>确认后创建订单，再选择支付方式。</p><button class="button button--primary purchase-submit" :disabled="submitting" @click="createOrder">{{ submitting ? '正在创建订单…' : '确认订单，去支付' }}</button></section>
  </template>

  <template v-else-if="path === '/me'">
    <section class="profile-card"><div class="profile-avatar">{{ user?.display_name?.slice(0,1) || '我' }}</div><div><p class="eyebrow">MEMBER CENTER</p><h1>{{ user?.display_name || '我的' }}</h1><p>{{ memberActive ? currentMember.memberLevel.toUpperCase() + ' 会员 · ' + dateText(currentMember.validTo) + ' 到期' : '普通听友' }}</p></div></section>
    <section class="service-shortcuts" aria-label="我的服务入口"><button v-for="entry in [{to:'/membership',title:'会员开通 / 续费',sub:'套餐与会员权益'},{to:'/me/payments',title:'支付记录',sub:'流水、渠道与支付状态'},{to:'/me/refunds',title:'退款进度',sub:'申请、处理与退款状态'},{to:'/help',title:'帮助中心',sub:'FAQ 与平台规则'}]" :key="entry.to" class="panel service-shortcut" @click="go(entry.to)"><strong>{{ entry.title }} <b>↗</b></strong><span>{{ entry.sub }}</span></button></section>
    <header class="section-header"><div><h2>我的订单</h2><p>待支付订单可继续付款，已支付订单可查看权益或申请退款。</p></div><button class="button button--secondary" @click="go('/mall')">继续选购</button></header>
    <section class="card-list"><article v-for="entry in orders" :key="entry.id" class="order-card"><div class="order-meta"><span>{{ entry.id }}</span><b>{{ entry.status_label }}</b></div><h3>{{ entry.items.map(row => row.product_name).join('、') }}</h3><div class="order-footer"><span>{{ dateText(entry.created_at) }}</span><strong>{{ money(entry.total_amount) }}</strong></div><div class="order-actions"><button class="button button--secondary" @click="go('/me/orders/' + entry.id)">订单详情</button><button v-if="pending(entry.status)" class="button button--primary" @click="go('/me/orders/' + entry.id + '/pay')">继续支付</button><button v-else class="button button--primary" @click="emit('consult', 'order', entry.id)">咨询订单 →</button></div></article><div v-if="!orders.length" class="empty-state"><h2>暂无订单</h2><p>购买内容或开通会员后，订单将显示在这里。</p></div></section>
  </template>

  <template v-else-if="order">
    <button class="back" @click="go('/me')">← 返回我的订单</button><header class="page-header"><div><p class="eyebrow">{{ order.id }}</p><h1>{{ isPay ? order.status === 'paid' ? '支付成功' : '订单支付' : '听书订单详情' }}</h1></div><span class="status-pill">{{ order.status_label }}</span></header>
    <section v-if="isPay && order.status === 'paid'" class="panel payment-success"><span class="success-check">✓</span><h2>购买已完成，权益已生效</h2><p>支付金额 {{ money(payable, order.details?.order?.currencyCode) }}</p><div class="service-tabs"><button class="button button--primary" @click="go('/me/orders/' + order.id)">查看订单与权益</button><button class="button button--secondary" @click="go(order.details?.order?.orderType === 'vip' ? '/membership' : '/mall')">{{ order.details?.order?.orderType === 'vip' ? '查看会员状态' : '返回听书目录' }}</button></div></section>
    <section class="detail-grid"><article class="panel wide"><h2>购买内容</h2><div v-for="entry in order.items" :key="entry.product_id" class="line-item"><span><strong>{{ entry.product_name }}</strong><small>数量 {{ entry.quantity }}</small></span><b>{{ money(entry.unit_price * entry.quantity) }}</b></div><div class="total"><span>应付金额</span><strong>{{ money(payable, order.details?.order?.currencyCode) }}</strong></div><button v-if="pending(order.status) && !isPay" class="button button--primary purchase-submit" @click="go('/me/orders/' + order.id + '/pay')">立即支付</button></article>
      <article v-if="isPay && pending(order.status)" class="panel wide payment-panel"><h2>选择支付方式</h2><p v-if="options.demoEnabled">微信和支付宝为演示支付，完成后更新本项目订单与权益，不会调用真实支付渠道或扣款。</p><div class="payment-methods"><label v-for="channel in options.channels" :key="channel" :class="['payment-method', { selected: paymentChannel === channel }]"><input v-model="paymentChannel" type="radio" :value="channel" name="payment-channel" :disabled="submitting || (channel === 'balance' && !walletEnough)" /><span><strong>{{ channelLabel(channel) }}{{ channel === 'balance' ? '' : '（演示）' }}</strong><small>{{ channel === 'balance' ? '课程钱包可用 ' + money(options.wallet?.available_amount, options.wallet?.currency_code) + (walletEnough ? '' : ' · 余额不足或币种不匹配') : '模拟付款，体验完整购买流程' }}</small></span></label></div>
        <label v-if="paymentChannel !== 'balance'" class="payment-consent"><input v-model="demoConfirmed" type="checkbox" :disabled="submitting" />我确认使用演示支付，不发生真实扣款</label><p v-else>确认后从当前账号的课程钱包余额扣除 {{ money(payable) }}。</p><button class="button button--primary purchase-submit" :disabled="!canPay" @click="pay">{{ submitting ? '正在处理付款…' : (paymentChannel === 'balance' ? '确认余额付款 ' : '确认演示付款 ') + money(payable, order.details?.order?.currencyCode) }}</button>
      </article>
      <article class="panel"><h2>支付记录</h2><div v-for="payment in order.details?.payments" :key="payment.paymentId" class="record-line"><strong>{{ channelLabel(payment.paymentChannel) }} · {{ statusLabel(payment.paymentStatus) }}</strong><p>{{ money(payment.paymentAmount, payment.currencyCode) }} · {{ dateText(payment.paidAt || payment.createdAt) }}</p><small>{{ payment.paymentNo }}</small></div><p v-if="!order.details?.payments?.length">暂无支付记录</p><button class="button button--secondary" @click="go('/me/payments?orderNo=' + order.id)">查询支付流水</button></article>
      <article class="panel"><h2>退款进度</h2><div v-for="refund in order.details?.refunds" :key="refund.refundId" class="record-line"><strong>{{ refund.refundNo }} · {{ statusLabel(refund.refundStatus) }}</strong><p>{{ money(refund.refundAmount) }} · {{ dateText(refund.requestedAt) }}</p></div><p v-if="!order.details?.refunds?.length">暂无退款申请</p><button v-if="['paid','refunding'].includes(order.status)" class="button button--secondary" @click="emit('ask', '我要申请订单 ' + order.id + ' 的退款')">申请退款</button><button v-else class="button button--secondary" @click="go('/me/refunds?orderNo=' + order.id)">查询退款记录</button></article>
      <article v-if="order.details?.entitlements?.length" class="panel"><h2>购买权益</h2><div v-for="right in order.details.entitlements" :key="right.entitlementId" class="record-line"><strong>{{ right.targetName }}</strong><p>{{ right.entitlementStatus === 'active' ? '权益生效中' : '权益已撤销' }}</p><button v-if="right.targetType === 'album'" class="button button--secondary" @click="go('/albums/' + right.targetId)">查看已购内容</button></div></article>
      <article class="panel"><h2>客服服务</h2><p>咨询订单、核对支付或申请退款；退款提交前会再次确认。</p><button class="button button--primary" @click="emit('consult', 'order', order.id)">发送订单给客服</button></article>
    </section>
  </template>

  <template v-else-if="path === '/me/payments' || path === '/me/refunds'">
    <button class="back" @click="go('/me')">← 返回我的</button><section class="profile-card"><div><p class="eyebrow">{{ recordKind === 'refund' ? 'REFUND STATUS' : 'PAYMENT RECORDS' }}</p><h1>{{ recordKind === 'refund' ? '退款进度' : '支付记录' }}</h1><p>查询当前账号的内容、会员与充值订单，最多展示最近 10 条匹配记录。</p></div></section>
    <form class="service-filters" @submit.prevent="searchRecords"><label>订单号<input v-model="filters.orderNo" maxlength="64" placeholder="输入完整订单号" /></label><label>支付流水号<input v-model="filters.paymentNo" maxlength="64" placeholder="可选" /></label><label v-if="recordKind === 'refund'">退款单号<input v-model="filters.refundNo" maxlength="64" placeholder="可选" /></label><label>时间范围<select v-model="filters.timeRange" aria-label="时间范围"><option value="recent">全部时间</option><option value="today">今天</option><option value="yesterday">昨天</option><option value="last7days">最近七天</option></select></label><button class="button button--primary">查询记录</button></form>
    <section class="faq-list"><article v-for="entry in records" :key="entry.id" class="panel transaction-card"><div><span class="status-pill">{{ statusLabel(recordKind === 'refund' ? entry.refund_status : entry.payment_status) }}</span><h2>{{ recordKind === 'refund' ? entry.refund_no : entry.payment_no }}</h2><p>订单 {{ entry.order_no }}</p><p v-if="recordKind === 'payment'">{{ channelLabel(entry.payment_channel) }} · {{ dateText(entry.paid_at || entry.created_at) }}</p><p v-else>申请 {{ dateText(entry.requested_at) }} · 处理 {{ dateText(entry.handled_at) }} · 退款成功 {{ dateText(entry.refunded_at) }}</p><small v-if="entry.handle_result">{{ entry.handle_result }}</small></div><div><strong class="content-price">{{ money(recordKind === 'refund' ? entry.refund_amount : entry.payment_amount, entry.currency_code) }}</strong><button v-if="entry.order_no?.startsWith('ORD')" class="button button--secondary" @click="go('/me/orders/' + entry.order_no)">查看关联订单</button></div></article><div v-if="!records.length" class="empty-state"><h2>暂无匹配记录</h2><p>请核对单号或调整时间范围。</p></div></section>
  </template>

  <template v-else-if="path === '/playback'">
    <section class="profile-card"><div><p class="eyebrow">LISTENING HISTORY</p><h1>收听记录</h1><p>按书名与时间查找最近收听的章节和进度。</p></div></section><form class="service-filters" @submit.prevent="searchPlayback"><label class="grow">书名<input v-model="filters.keyword" maxlength="100" placeholder="输入书名关键词" /></label><label>时间范围<select v-model="filters.timeRange" aria-label="时间范围"><option value="recent">全部时间</option><option value="today">今天</option><option value="yesterday">昨天</option><option value="last7days">最近七天</option></select></label><button class="button button--primary">查询收听记录</button></form><section class="faq-list"><article v-for="(entry,index) in records" :key="index" class="panel"><h2>{{ entry.album_title }}</h2><p>第 {{ entry.track_no }} 章 · {{ entry.track_title }}</p><progress class="playback-progress" :max="entry.duration_seconds || 1" :value="entry.end_position_seconds"></progress><p>收听 {{ entry.end_position_seconds }} / {{ entry.duration_seconds }} 秒 · {{ dateText(entry.play_start_at) }}</p><button class="button button--secondary" @click="emit('ask', '查询《' + entry.album_title + '》的收听进度')">咨询收听进度</button></article><div v-if="!records.length" class="empty-state"><h2>暂无匹配的收听记录</h2><p>换一个书名或时间范围试试。</p></div></section>
  </template>
</template>
