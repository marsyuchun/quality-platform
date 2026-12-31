export interface Role {
  code: string
  name: string
  builtIn: boolean
  description: string
  revision: number
  userCount?: number
}

interface UserAccess {
  roleCode: string
  adminFlag: boolean
  departmentIds: string[]
}

// Preserve omitted grants on the server, including hidden department selections for administrators.
export function userAccessChanges(form: UserAccess, original: Pick<UserAccess, 'adminFlag' | 'departmentIds'>) {
  const { roleCode, adminFlag, departmentIds } = form
  const before = original.departmentIds ?? []
  const sameDepartments = departmentIds.length === before.length && departmentIds.every(id => before.includes(id))
  return {
    roleCode,
    ...(adminFlag !== original.adminFlag ? { adminFlag } : {}),
    ...(!adminFlag && !sameDepartments ? { departmentIds: [...departmentIds] } : {}),
  }
}

export function roleValidation(name: string, code: string, roles: Role[], original?: Role) {
  const errors = { name: '', code: '' }
  const normalized = name.trim()
  if (!normalized || [...normalized].length > 40) errors.name = '角色名称须为 1–40 个字符'
  else if (normalized === '系统管理员') errors.name = '系统管理权限请在用户管理中单独授予'
  else if (roles.some(r => r.code !== original?.code && r.name.toLowerCase() === normalized.toLowerCase()))
    errors.name = '角色名称已存在，请更换'
  const value = code.trim()
  if (original) {
    if (code !== original.code) errors.code = '角色标识创建后不可修改'
  } else if (!/^[a-zA-Z][a-zA-Z0-9_]{0,15}$/.test(value)) {
    errors.code = '请填写 1–16 位字母、数字或下划线，以英文字母开头'
  } else if (roles.some(r => r.code.toUpperCase() === value.toUpperCase())) {
    errors.code = '角色标识 ' + value.toUpperCase() + ' 已存在，请更换'
  }
  return errors
}
