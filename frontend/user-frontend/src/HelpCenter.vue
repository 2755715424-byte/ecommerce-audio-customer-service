<script setup>
import { computed, ref, watch } from 'vue'
import { helpApi } from './api'
const props = defineProps({ token: String })
const emit = defineEmits(['ask'])
const tab = ref('faq')
const keyword = ref('')
const faqs = ref([])
const hits = ref([])
const loading = ref(false)
const searched = ref(false)
const error = ref('')
const visibleFaqs = computed(() => faqs.value.filter(row => !keyword.value.trim() || (row.question + row.answer + row.category).includes(keyword.value.trim())))
let request = 0
async function load() {
  const current = ++request
  loading.value = true
  error.value = ''
  try { const rows = await helpApi.faqs(props.token); if (current === request) faqs.value = rows }
  catch (cause) { if (current === request) error.value = cause.message }
  finally { if (current === request) loading.value = false }
}
async function search() {
  if (tab.value === 'faq') return
  if (keyword.value.trim().length < 2) { error.value = '请输入至少两个字的搜索词'; return }
  const current = ++request
  loading.value = true
  error.value = ''
  searched.value = false
  hits.value = []
  try { const data = await helpApi.search(props.token, 'knowledge', keyword.value.trim()); if (current === request) { hits.value = data.hits; searched.value = true } }
  catch (cause) { if (current === request) error.value = cause.message }
  finally { if (current === request) loading.value = false }
}
function switchTab(value) { ++request; tab.value = value; keyword.value = ''; hits.value = []; searched.value = false; loading.value = false; error.value = '' }
watch(() => props.token, load, { immediate: true })
</script>

<template>
  <section class="profile-card"><div><p class="eyebrow">HELP CENTER</p><h1>帮助中心</h1><p>会员权益、退款规则、下载与版权说明，以及平台使用指南。</p></div></section>
  <div class="service-tabs" aria-label="帮助类型">
    <button :class="['button', tab === 'faq' ? 'button--primary' : 'button--secondary']" @click="switchTab('faq')">常见问题 FAQ</button>
    <button :class="['button', tab === 'knowledge' ? 'button--primary' : 'button--secondary']" @click="switchTab('knowledge')">平台规则与指南</button>
  </div>
  <form class="service-filters" @submit.prevent="search">
    <label class="grow">{{ tab === 'faq' ? '查找常见问题' : '搜索平台知识库' }}<input v-model="keyword" maxlength="200" :placeholder="tab === 'faq' ? '例如：退款、会员、下载、版权' : '例如：播放卡顿如何排查'" /></label>
    <button class="button button--primary" :disabled="loading">{{ tab === 'faq' ? '查找问题' : '搜索指南' }}</button>
  </form>
  <div v-if="tab === 'knowledge'" class="topic-links"><span>常用主题</span><button v-for="topic in ['播放卡顿', '下载规则', '账号登录', '会员权益']" :key="topic" class="button button--ghost" @click="keyword = topic; search()">{{ topic }}</button></div>
  <p v-if="error" class="inline-error" role="alert">{{ error }} <button class="button button--ghost" @click="tab === 'faq' ? load() : search()">重试</button></p>
  <p v-if="loading" class="loading-note" role="status">正在检索帮助内容…</p>
  <section v-else-if="tab === 'faq'" class="faq-list" aria-label="常见问题答案">
    <details v-for="row in visibleFaqs" :key="row.id" class="panel faq-answer">
      <summary><span>{{ row.question }}</span><span class="status-pill">{{ row.is_demo ? '演示规则' : row.category }}</span></summary>
      <p class="business-text">{{ row.answer }}</p><small>来源：{{ row.source }}</small>
      <button class="button button--secondary" @click="emit('ask', row.question)">继续咨询客服</button>
    </details>
    <div v-if="!visibleFaqs.length" class="empty-state"><h2>暂无匹配的常见问题</h2><p>可以换个关键词，或向客服提问。</p></div>
  </section>
  <section v-else class="faq-list" aria-label="知识库检索结果">
    <article v-for="row in hits" :key="row.id + ':' + row.passage" class="panel">
      <h2>{{ row.file_name }} <span v-if="row.is_demo" class="status-pill">演示资料</span></h2>
      <p class="business-text">{{ row.content }}</p><small>来源：{{ row.source }} · 片段 {{ row.passage || 1 }}</small>
    </article>
    <div v-if="!hits.length" class="empty-state"><h2>{{ searched ? '暂无匹配的指南' : '查找平台规则与使用指南' }}</h2><p>{{ searched ? '知识库中没有找到相关依据，可以继续咨询客服。' : '输入问题或选择上方主题，查看带来源的检索结果。' }}</p><button class="button button--secondary" @click="emit('ask', keyword || '我想咨询平台使用指南')">咨询客服</button></div>
  </section>
</template>
