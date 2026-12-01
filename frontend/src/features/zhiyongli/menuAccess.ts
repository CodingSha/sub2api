import type { User } from '@/types'

const trialUsers = new Set(['liyu', 'shasp', 'liuwb'])

export function zhiyongliMenuAccess(user: Pick<User, 'username' | 'email' | 'role'> | null) {
  const personal = !!user && [user.username, user.email.split('@', 1)[0]]
    .some(identity => trialUsers.has(identity.trim().toLowerCase()))
  return { personal, management: personal && user?.role === 'admin' }
}
