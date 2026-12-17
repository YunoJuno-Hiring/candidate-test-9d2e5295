export type UserRole = 'admin' | 'freelancer' | 'unknown'

export interface AuthUser {
  id: number
  email: string
  role: UserRole
}

export interface Company {
  id: number
  name: string
  billing_email: string
}

export interface FreelancerProfile {
  id: number
  name: string
}

export interface Contract {
  id: number
  company: Company
  freelancer: FreelancerProfile
  daily_rate: string
  start_date: string
  end_date: string
  status: 'active' | 'closed'
}

export interface TimesheetEntry {
  id: number
  contract: number
  contract_id: number
  date: string
  hours: string
  status: 'draft' | 'submitted' | 'approved' | 'rejected'
  rejection_reason: string | null
}

export interface BillingRunResult {
  run_id: string
  invoices_generated: number
  status: string
}

export interface Invoice {
  id: string | number
  [key: string]: unknown
}

export type WebhookEndpointStatus = 'active' | 'disabled'

export interface WebhookEndpoint {
  id: string
  url: string
  description: string
  event_type: string
  status: WebhookEndpointStatus
  status_changed_at: string
  disabled_reason: 'manual' | 'failing' | null
  disabled_detail: string
  created_at: string
  updated_at: string
}

export interface WebhookEndpointDetail extends WebhookEndpoint {
  secret: string
}

export interface WebhookEndpointInput {
  url: string
  description: string
  event_type?: string
  status: WebhookEndpointStatus
  disabled_detail: string
}

export type WebhookDeliveryStatus = 'pending' | 'succeeded' | 'failed' | 'cancelled'

export interface WebhookDeliveryAttempt {
  id: string
  attempt_number: number
  url: string
  sent_at: string
  duration_ms: number | null
  response_status: number | null
  error: string
  response_body: string
}

// The endpoint as a delivery names it; `deleted` marks history of a deleted endpoint.
export interface WebhookDeliveryEndpoint {
  id: string
  description: string
  url: string
  deleted: boolean
}

export interface WebhookDelivery {
  id: string
  endpoint: WebhookDeliveryEndpoint
  event_id: string
  event_type: string
  status: WebhookDeliveryStatus
  attempt_count: number
  created_at: string
  completed_at: string | null
  attempts: WebhookDeliveryAttempt[]
}

function getToken(): string | null {
  return localStorage.getItem('token')
}

function authHeaders(): HeadersInit {
  const token = getToken()
  return token ? { Authorization: `Token ${token}` } : {}
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...(options.headers ?? {}),
    },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    const err = new ApiError(res.status, body)
    throw err
  }
  if (res.status === 204) return undefined as T
  return res.json()
}

export class ApiError extends Error {
  status: number
  data: Record<string, unknown>

  constructor(status: number, data: Record<string, unknown>) {
    super(`HTTP ${status}`)
    this.status = status
    this.data = data
  }
}

export const api = {
  post: <T>(path: string, body: unknown) =>
    request<T>(path, { method: 'POST', body: JSON.stringify(body) }),
  get: <T>(path: string) => request<T>(path),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
}
