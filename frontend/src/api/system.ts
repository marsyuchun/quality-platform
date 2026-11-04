import axios from 'axios'

const client = axios.create({ baseURL: import.meta.env.VITE_API_BASE_URL || '/api', timeout: 10000 })

export interface SystemInfo {
  application: string
  version: string
  javaVersion: string
  profiles: string[]
  databaseEnabled: boolean
}

export async function getSystemInfo(): Promise<SystemInfo> {
  const response = await client.get<SystemInfo>('/system/info')
  return response.data
}
