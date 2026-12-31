import { time, type Row } from './client'

export type RequirementField = { key: string; label: string; dataType: string }
export type RequirementColumn = RequirementField & { fixed: boolean; visible: boolean }
type DatePrecision = 'date' | 'datetime'

const shanghaiClock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
const cloudDate = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T ](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/i

const labels: Record<string, string> = {
  TEXT: '文本', TIMESTAMP: '日期时间', NUMBER: '数字', BOOLEAN: '布尔',
  SINGLE_SELECT: '单选', MULTI_SELECT: '多选', USER: '人员', MULTI_USER: '多人员', ATTACHMENT: '附件',
}

export function requirementFieldType(dataType: string) {
  return labels[dataType] || dataType
}

function listDate(value: string | number, precision: DatePrecision) {
  const raw = String(value).trim()
  if (!raw || raw === '0') return '—'
  let epoch: number
  if (/^\d{10,13}$/.test(raw)) {
    epoch = Number(raw) * (raw.length === 10 ? 1000 : 1)
  } else {
    const match = cloudDate.exec(raw)
    if (!match) return String(value)
    const [, year, month, day, hour = '00', minute = '00', second = '00', zone] = match
    const date = `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}`
    const clock = `${hour.padStart(2, '0')}:${minute}:${second}`
    const iso = date + 'T' + clock
    const wallTime = new Date(iso + 'Z')
    if (Number.isNaN(wallTime.getTime()) || !wallTime.toISOString().startsWith(iso)) return String(value)
    // 云效无偏移量的日期和时间就是上海当地的日历值。
    if (!zone) return precision === 'datetime' ? date + ' ' + clock : date
    const offset = zone.length === 5 ? zone.slice(0, 3) + ':' + zone.slice(3) : zone.toUpperCase()
    epoch = Date.parse(iso + offset)
  }
  if (!Number.isFinite(epoch)) return String(value)
  const parts = Object.fromEntries(shanghaiClock.formatToParts(epoch).map(part => [part.type, part.value]))
  const date = `${parts.year.padStart(4, '0')}-${parts.month}-${parts.day}`
  return precision === 'datetime' ? `${date} ${parts.hour}:${parts.minute}:${parts.second}` : date
}

export function requirementFieldValue(value: unknown, dataType: string, precision?: DatePrecision): string {
  if (value == null || value === '') return '—'
  if (Array.isArray(value)) {
    const parts = value.map(item => requirementFieldValue(item, dataType, precision)).filter(item => item !== '—')
    return parts.join('、') || '—'
  }
  if (typeof value === 'object') {
    const item = value as Record<string, unknown>
    const display = [item.displayValue, item.name, item.value, item.identifier, item.id].find(part => part != null && part !== '')
    return requirementFieldValue(display, dataType, precision)
  }
  if (precision && ['DATE', 'DATETIME', 'TIMESTAMP'].includes(dataType) && (typeof value === 'string' || typeof value === 'number')) {
    return listDate(value, precision)
  }
  if (dataType === 'TIMESTAMP' && /^\d{10,13}$/.test(String(value))) {
    const epoch = Number(value)
    return time(epoch < 1e12 ? epoch * 1000 : epoch)
  }
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

export function requirementColumnValue(row: Row, column: RequirementColumn) {
  if (column.key === 'serialNumber') return row.serialNumber || row.externalId || '—'
  const value = Object.hasOwn(row, column.key) ? row[column.key] : row.extraFields?.[column.key]
  const precision = column.key === 'sourceModified' || column.key === 'firstSyncedAt' ? 'datetime' : 'date'
  const display = requirementFieldValue(value, column.dataType, precision)
  return column.key === 'relationsSyncedAt' && display === '—' ? '尚未同步' : display
}
