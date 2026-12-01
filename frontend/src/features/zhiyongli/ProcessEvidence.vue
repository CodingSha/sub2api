<template>
  <div v-if="ids.length" class="process-evidence">
    <details v-for="(citation, index) in sources" :key="citation.id">
      <summary class="evidence-trigger">依据 {{ index + 1 }}<span>{{ citationLabel(citation) }}</span></summary>
      <div class="source-content">
        <p class="source-meta">记录时间 {{ formatTime(citation.captured_at) }}<span v-if="!citation.context.complete"> · 原文片段</span></p>
        <p v-if="citation.observation" class="source-observation">{{ observationText[citation.observation] }}</p>
        <blockquote v-if="citation.parts.quote"><mark>{{ citation.parts.quote }}</mark></blockquote>
        <blockquote v-else>{{ citation.context.text }}</blockquote>
        <details v-if="citation.parts.quote && (citation.parts.before || citation.parts.after)" class="source-context">
          <summary>前后文</summary>
          <blockquote><span>{{ citation.parts.before }}</span><mark>{{ citation.parts.quote }}</mark><span>{{ citation.parts.after }}</span></blockquote>
        </details>
        <ul v-if="citation.limitations.length" class="source-limits"><li v-for="limit in citation.limitations" :key="limit">{{ limit }}</li></ul>
      </div>
    </details>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { citationContext, citationLabel, type ProcessCitation } from './processReport'
const props = defineProps<{ ids: string[]; citations: Record<string, ProcessCitation> }>()
const sources = computed(() => props.ids.map(id => ({ ...props.citations[id], parts: citationContext(props.citations[id]) })))
const observationText = { empty_content: '该条来源正文为空', truncated: '该条来源已被截断', occurrence: '该条记录在本期来源中出现' }
const formatTime = (value: string) => new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
</script>

<style scoped>
.process-evidence{margin-top:8px;color:rgb(75 85 99);font-size:13px}
.process-evidence details+details{margin-top:4px}
.evidence-trigger{width:fit-content;padding:4px 0;cursor:pointer;color:rgb(4 120 87)}
.evidence-trigger span{margin-left:10px;color:rgb(107 114 128)}
.evidence-trigger:focus-visible{outline:2px solid currentColor;outline-offset:4px}
.source-content{margin:8px 0 16px;padding:12px 16px;background:rgb(249 250 251);border-left:2px solid rgb(209 213 219)}
.source-meta{font-size:12px;margin-bottom:10px;color:rgb(107 114 128)}
blockquote{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.9}
mark{color:inherit;background:rgb(209 250 229);padding:1px 0}
.source-limits{padding-left:18px;margin-top:10px;list-style:disc}.source-observation{margin-bottom:8px}
.source-context{margin-top:10px}.source-context>summary{width:fit-content;color:rgb(4 120 87)}.source-context blockquote{margin-top:8px}
:global(.dark) .source-content{background:rgb(31 41 55);border-color:rgb(75 85 99)}
:global(.dark) .process-evidence{color:rgb(209 213 219)}
:global(.dark) .evidence-trigger{color:rgb(110 231 183)}
:global(.dark) mark{background:rgb(6 78 59)}
</style>
