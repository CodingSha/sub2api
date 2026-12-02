import { mount } from '@vue/test-utils'
import { describe,it,expect } from 'vitest'
import planBundle from '../../../../backend/internal/zhiyongli/testdata/plan-live-process.json'
import ProcessReportReader from './ProcessReportReader.vue'
import CapabilityRadar from './CapabilityRadar.vue'
import { aggregationFormula,itemInDimension,type ProcessReport } from './processReport'
const report=planBundle.process_report as ProcessReport

describe('可替换方案报告',()=>{
 it('展示五维、显式子项归属、方案名称、真实引用及权重公式',()=>{
  const page=mount(ProcessReportReader,{props:{report}})
  expect(page.text()).toContain(report.scheme!.name)
  expect(page.findAll('.dimension-summary>a')).toHaveLength(5)
  for(const d of report.calculation.dimensions)expect(page.text()).toContain(report.dimension_names[d.code])
  expect(page.findAll('.item-article')).toHaveLength(5)
  expect(page.findAll('.quality-observation').length).toBeGreaterThan(0)
  expect(page.text()).not.toContain('四个维度均可评')
  expect(page.text()).not.toContain('已评任务等权计分')
  expect(page.find('svg').attributes('aria-label')).toContain('评价维度5')
 })
 it('维度代码前缀不能代替新方案显式归属',()=>{
  expect(itemInDimension({item_code:'random',dimension_code:'D2'},'D2',true)).toBe(true)
  expect(itemInDimension({item_code:'D21',dimension_code:'D2'},'D',true)).toBe(false)
  expect(itemInDimension({item_code:'P1'},'P')).toBe(true)
 })
 it('1/2/9维使用可读能力条，3/5维动态绘制；缺证不补零',()=>{
  for(const count of [1,2,3,5,9]){
   const dimensions=Array.from({length:count},(_,i)=>({code:`D${i}`,name:`维度${i}`,exact:null,score:i===0?null:'70.0'}))
   const page=mount(CapabilityRadar,{props:{dimensions}})
   expect(page.find('svg').exists()).toBe(count>=3&&count<=8)
   expect(page.text()).toContain('—')
   expect(page.text()).toContain(`维度${count-1}`)
  }
 })
 it('部分覆盖的公式按实际权重归一，不显示等权公式',()=>{
  expect(aggregationFormula([{exact:'70',weight:'1/5'},{exact:null,weight:'4/5'}],'weighted_mean','70.0')).toContain('÷［1/5］')
 })
})
