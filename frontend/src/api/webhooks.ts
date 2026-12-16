import { api, ApiError, WebhookEndpoint, WebhookEndpointDetail, WebhookEndpointInput } from './client'

// The event types an endpoint can be created for. Mirrors ENDPOINT_EVENT_TYPES
// in backend/webhooks/events.py by hand; keep the two in step.
export const ENDPOINT_EVENT_TYPES = ['timesheet.submitted']

export function fetchWebhookEndpoints(): Promise<WebhookEndpoint[]> {
  return api.get('/api/webhook-endpoints/')
}

export function fetchWebhookEndpoint(id: string): Promise<WebhookEndpointDetail> {
  return api.get(`/api/webhook-endpoints/${id}/`)
}

export function createWebhookEndpoint(input: WebhookEndpointInput): Promise<WebhookEndpointDetail> {
  return api.post('/api/webhook-endpoints/', input)
}

export function updateWebhookEndpoint(id: string, input: WebhookEndpointInput): Promise<WebhookEndpointDetail> {
  return api.patch(`/api/webhook-endpoints/${id}/`, input)
}

export function deleteWebhookEndpoint(id: string): Promise<void> {
  return api.delete(`/api/webhook-endpoints/${id}/`)
}

// One readable line from DRF field errors, e.g. {"url": ["Enter a valid URL."]}.
export function apiErrorMessage(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError) || !err.data || Object.keys(err.data).length === 0) {
    return fallback
  }
  return Object.entries(err.data)
    .map(([field, value]) => {
      const text = Array.isArray(value) ? value.join(' ') : String(value)
      return field === 'detail' || field === 'non_field_errors' ? text : `${field}: ${text}`
    })
    .join(' ')
}
