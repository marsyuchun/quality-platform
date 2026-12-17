import { api } from './client'

export interface SystemInfo {
  application: string
  version: string
  pythonVersion: string
  profiles: string[]
  databaseEnabled: boolean
}

export async function getSystemInfo(): Promise<SystemInfo> {
  const response = await api.get<SystemInfo>('/system/info')
  return response.data
}
