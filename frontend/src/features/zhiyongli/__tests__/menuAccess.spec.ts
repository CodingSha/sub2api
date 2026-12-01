import { describe, expect, it } from 'vitest'
import { zhiyongliMenuAccess } from '../menuAccess'

describe('智用力试用菜单', () => {
  it.each(['liyu', 'shasp', 'liuwb'])('按%s的实际角色展示个人和管理入口', username => {
    expect(zhiyongliMenuAccess({ username, email: 'other@example.com', role: 'admin' }))
      .toEqual({ personal: true, management: true })
    expect(zhiyongliMenuAccess({ username, email: 'other@example.com', role: 'user' }))
      .toEqual({ personal: true, management: false })
  })

  it.each(['liyu', 'shasp', 'liuwb'])('支持生产%s空用户名及邮箱身份', name => {
    expect(zhiyongliMenuAccess({ username: '', email: ` ${name.toUpperCase()}@example.com`, role: 'admin' }))
      .toEqual({ personal: true, management: true })
  })

  it.each(['admin', 'user'] as const)('其他%s账户不显示试用菜单', role => {
    expect(zhiyongliMenuAccess({ username: 'other', email: 'other@example.com', role }))
      .toEqual({ personal: false, management: false })
  })

  it('不以邮箱域名或部分匹配授予菜单', () => {
    expect(zhiyongliMenuAccess({ username: 'liuwb2', email: 'other@liyu.com', role: 'admin' }))
      .toEqual({ personal: false, management: false })
    expect(zhiyongliMenuAccess(null)).toEqual({ personal: false, management: false })
  })
})
