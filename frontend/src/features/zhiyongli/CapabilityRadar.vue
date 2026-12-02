<template>
  <div class="radar-surface">
    <svg v-if="dimensions.length >= 3 && dimensions.length <= 8 && dimensions.every(d => d.name.length <= 8)" viewBox="0 0 560 370" role="img" :aria-label="description">
      <polygon v-for="tick in ticks" :key="tick" :points="polygon(tick)" class="radar-grid" :class="{ 'radar-grid-outer': tick === 100 }" />
      <line v-for="(_, index) in dimensions" :key="`a${index}`" x1="280" y1="180" :x2="point(index, 100).x" :y2="point(index, 100).y" class="radar-axis" />
      <text v-for="tick in ticks" :key="`t${tick}`" x="288" :y="180-radius(tick)+4" class="radar-tick text-gray-500 dark:text-gray-400">{{ tick }}</text>
      <polygon v-if="points" :points="points" fill="currentColor" fill-opacity="0.09" stroke="currentColor" stroke-width="2" class="text-primary-600 dark:text-primary-400" />
      <g v-for="(dimension,index) in dimensions" :key="dimension.code">
        <circle v-if="dimension.score !== null" :cx="point(index, Number(dimension.score)).x" :cy="point(index, Number(dimension.score)).y" r="3.5" class="radar-point text-primary-600 dark:text-primary-400" />
        <text :x="label(index).x" :y="label(index).y" :text-anchor="label(index).anchor" class="radar-label text-gray-600 dark:text-gray-400">{{ dimension.name }}</text>
        <text :x="label(index).x" :y="label(index).y+23" :text-anchor="label(index).anchor" class="radar-value text-gray-900 dark:text-gray-100">{{ dimension.score ?? '—' }}</text>
      </g>
      <text x="544" y="364" text-anchor="end" class="radar-tick text-gray-500 dark:text-gray-400">非等距刻度</text>
    </svg>
    <ul v-else class="dimension-bars" :aria-label="description">
      <li v-for="dimension in dimensions" :key="dimension.code"><span>{{ dimension.name }}</span><div class="bar-track"><div v-if="dimension.score !== null" :style="{ width: `${Number(dimension.score)}%` }" /></div><strong>{{ dimension.score ?? '—' }}</strong></li>
    </ul>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import type { Dimension } from './api'
const props = defineProps<{ dimensions: Dimension[] }>()
const ticks = [20,40,60,80,90,100]
// 保留原PMJE高分展开刻度，维度位置按报告顺序均匀排列。
const radius = (value:number) => value<=60 ? value*.75 : value<=80 ? 45+(value-60)*1.25 : value<=90 ? 70+(value-80)*2.5 : 95+(value-90)*3.5
const angle = (index:number) => index*2*Math.PI/props.dimensions.length-Math.PI/2
const point = (index:number,value:number) => ({ x:280+Math.cos(angle(index))*radius(value),y:180+Math.sin(angle(index))*radius(value) })
const polygon = (value:number) => props.dimensions.map((_,index)=>{const p=point(index,value);return `${p.x},${p.y}`}).join(' ')
const label = (index:number) => {const x=Math.cos(angle(index)),y=Math.sin(angle(index));return {x:280+x*155,y:180+y*155-8,anchor:Math.abs(x)<.1?'middle':x>0?'start':'end'}}
const points = computed(()=>props.dimensions.every(d=>d.score!==null)?props.dimensions.map((d,index)=>{const p=point(index,Number(d.score));return `${p.x},${p.y}`}).join(' '):'')
const description = computed(()=>`智用力能力画像，0至100分。${props.dimensions.map(d=>`${d.name}${d.score===null?'未评分':d.score+'分'}`).join('，')}`)
</script>
<style scoped>
.radar-surface{min-width:0;background:transparent}.radar-surface svg{width:100%;max-height:400px}.radar-label{font-size:14px;fill:currentColor}.radar-value{font-size:21px;font-weight:600;fill:currentColor}.radar-tick{font-size:12px;fill:currentColor}.radar-grid{fill:none;stroke:rgb(100 116 139 / .18);stroke-width:1}.radar-grid-outer{stroke:rgb(100 116 139 / .4)}.radar-axis{stroke:rgb(100 116 139 / .2)}.radar-point{fill:currentColor}.dimension-bars{display:grid;gap:16px;padding:20px 0}.dimension-bars li{display:grid;grid-template-columns:minmax(100px,1fr) minmax(100px,2fr) 48px;align-items:center;gap:16px;font-size:14px}.dimension-bars strong{text-align:right;font-variant-numeric:tabular-nums}.bar-track{height:8px;background:rgb(100 116 139 / .12)}.bar-track div{height:100%;background:rgb(4 120 87)}
:global(.dark .radar-grid){stroke:rgb(148 163 184 / .22)}:global(.dark .radar-grid-outer){stroke:rgb(148 163 184 / .45)}:global(.dark .radar-axis){stroke:rgb(148 163 184 / .25)}
</style>
