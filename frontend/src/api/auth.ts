import { http, setToken } from './client'

export interface TokenResponse {
  access_token: string
  token_type: string
  username: string
  role: string
  expires_minutes: number
}

export interface UserInfo {
  username: string
  role: string
}

export async function login(username: string, password: string): Promise<TokenResponse> {
  const resp = await http<TokenResponse>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username, password }),
  })
  setToken(resp.access_token)
  localStorage.setItem('aiops_username', resp.username)
  return resp
}

export function fetchMe(): Promise<UserInfo> {
  return http<UserInfo>('/api/auth/me')
}

export function changePassword(oldPassword: string, newPassword: string): Promise<{ status: string }> {
  return http<{ status: string }>('/api/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
  })
}
