import { Fragment, ReactNode, useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { apiErrorMessage, fetchWebhookDeliveries } from '../api/webhooks'
import {
  WebhookDelivery,
  WebhookDeliveryAttempt,
  WebhookDeliveryEndpoint,
  WebhookEndpoint,
  ApiError,
} from '../api/client'
import { StatusBadge } from '../components/StatusBadge'
import { useAuth } from '../hooks/useAuth'

const REFRESH_MS = 5000

function formatTime(value: string): string {
  return new Date(value).toLocaleString()
}

function EndpointName({ endpoint }: { endpoint: WebhookDeliveryEndpoint }) {
  return (
    <>
      {endpoint.description || <span className="font-mono text-xs break-all">{endpoint.url}</span>}
      {endpoint.deleted && <span className="ml-1 text-xs text-slate-400">(deleted)</span>}
    </>
  )
}

// The last attempt's response code, else its error.
function LastResponse({ delivery }: { delivery: WebhookDelivery }) {
  const last = delivery.attempts[delivery.attempts.length - 1]
  if (!last) return <span className="text-slate-400">—</span>
  return <AttemptOutcome attempt={last} />
}

function AttemptOutcome({ attempt }: { attempt: WebhookDeliveryAttempt }) {
  if (attempt.response_status !== null) {
    const ok = attempt.response_status >= 200 && attempt.response_status < 300
    return <span className={ok ? 'text-green-700' : 'text-red-700'}>{attempt.response_status}</span>
  }
  return <span className="text-red-700">{attempt.error || 'No response'}</span>
}

function Attempts({ attempts }: { attempts: WebhookDeliveryAttempt[] }) {
  if (attempts.length === 0) {
    return <p className="text-slate-500 text-xs">No attempts yet.</p>
  }
  return (
    <table className="w-full text-xs">
      <thead>
        <tr className="text-slate-500">
          <th className="text-left font-medium py-1 pr-4">#</th>
          <th className="text-left font-medium py-1 pr-4">Sent</th>
          <th className="text-left font-medium py-1 pr-4">URL</th>
          <th className="text-left font-medium py-1 pr-4">Response</th>
          <th className="text-left font-medium py-1">Duration</th>
        </tr>
      </thead>
      <tbody>
        {attempts.map((attempt) => (
          <tr key={attempt.id} className="align-top">
            <td className="py-1 pr-4 text-slate-700">{attempt.attempt_number}</td>
            <td className="py-1 pr-4 text-slate-700 whitespace-nowrap">{formatTime(attempt.sent_at)}</td>
            <td className="py-1 pr-4 text-slate-700 font-mono break-all">{attempt.url}</td>
            <td className="py-1 pr-4">
              <AttemptOutcome attempt={attempt} />
              {attempt.response_body && (
                <pre className="mt-1 max-h-24 max-w-md overflow-auto whitespace-pre-wrap break-all bg-white border border-slate-200 rounded px-2 py-1 text-slate-600">
                  {attempt.response_body}
                </pre>
              )}
            </td>
            <td className="py-1 text-slate-700 whitespace-nowrap">
              {attempt.duration_ms !== null ? `${attempt.duration_ms} ms` : '—'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function WebhookDeliveryLog() {
  const { isAdmin } = useAuth()
  const [searchParams] = useSearchParams()
  const endpointId = searchParams.get('endpoint') || undefined
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const queryClient = useQueryClient()

  const deliveriesQuery = useQuery({
    queryKey: ['webhook-deliveries', endpointId ?? 'all'],
    queryFn: () => fetchWebhookDeliveries(endpointId),
    // Stop polling on a client error (e.g. a malformed filter): retrying won't fix it.
    refetchInterval: (query) => {
      const err = query.state.error
      return err instanceof ApiError && err.status >= 400 && err.status < 500 ? false : REFRESH_MS
    },
    enabled: isAdmin,
  })

  if (!isAdmin) {
    return <Navigate to="/contracts" replace />
  }

  function toggle(id: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // Name the filtered endpoint from the log itself (which knows deleted ones),
  // else from the endpoint list if it is cached.
  let filterName: ReactNode = 'one endpoint'
  if (endpointId) {
    const fromLog = deliveriesQuery.data?.[0]?.endpoint
    const fromList = queryClient
      .getQueryData<WebhookEndpoint[]>(['webhook-endpoints'])
      ?.find((ep) => ep.id === endpointId)
    if (fromLog) filterName = <EndpointName endpoint={fromLog} />
    else if (fromList) filterName = fromList.description || fromList.url
  }

  const deliveries = deliveriesQuery.data
  // A failed refresh keeps the rows already loaded, with a note, rather than hiding them.
  const refreshFailed = deliveriesQuery.isError && deliveries !== undefined

  return (
    <div className="space-y-6">
      <div>
        <Link to="/developers" className="text-sm text-indigo-600 hover:text-indigo-800">
          ← Back to developer settings
        </Link>
        <h1 className="text-xl font-semibold text-slate-900 mt-3 mb-1">Delivery log</h1>
        <p className="text-slate-500 text-sm">
          The 50 most recent deliveries, newest first. Refreshes every 5 seconds.
        </p>
      </div>

      {endpointId && (
        <p className="text-sm text-slate-700">
          Showing deliveries to <span className="font-medium">{filterName}</span>.{' '}
          <Link to="/developers/deliveries" className="text-indigo-600 hover:text-indigo-800">
            Show all
          </Link>
        </p>
      )}

      {refreshFailed && (
        <p className="text-amber-700 text-sm">Couldn't refresh the log. Retrying in a few seconds.</p>
      )}

      {deliveriesQuery.isLoading ? (
        <p className="text-slate-500 text-sm">Loading…</p>
      ) : deliveriesQuery.isError && !refreshFailed ? (
        <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded px-3 py-2">
          {apiErrorMessage(deliveriesQuery.error, 'Failed to load deliveries.')}
        </div>
      ) : !deliveries || deliveries.length === 0 ? (
        <div className="bg-white border border-slate-200 rounded-lg px-6 py-10 text-center">
          <p className="text-slate-500 text-sm">
            {endpointId ? 'No deliveries to this endpoint yet.' : 'No deliveries yet.'}
          </p>
        </div>
      ) : (
        <div className="bg-white border border-slate-200 rounded-lg overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-200">
              <tr>
                <th className="text-left px-4 py-3 font-medium text-slate-600">When</th>
                <th className="text-left px-4 py-3 font-medium text-slate-600">Endpoint</th>
                <th className="text-left px-4 py-3 font-medium text-slate-600">Event type</th>
                <th className="text-left px-4 py-3 font-medium text-slate-600">Status</th>
                <th className="text-left px-4 py-3 font-medium text-slate-600">Attempts</th>
                <th className="text-left px-4 py-3 font-medium text-slate-600">Last response</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {deliveries.map((delivery) => {
                const isOpen = expanded.has(delivery.id)
                return (
                  <Fragment key={delivery.id}>
                    <tr
                      onClick={() => {
                        // Selecting text (e.g. to copy an error) shouldn't toggle the row.
                        if (window.getSelection()?.toString()) return
                        toggle(delivery.id)
                      }}
                      className="align-top cursor-pointer hover:bg-slate-50"
                    >
                      <td className="px-4 py-3 text-slate-700 whitespace-nowrap">
                        <button
                          type="button"
                          aria-expanded={isOpen}
                          aria-label={isOpen ? 'Hide attempts' : 'Show attempts'}
                          onClick={(e) => {
                            e.stopPropagation()
                            toggle(delivery.id)
                          }}
                          className="mr-2 text-slate-400 hover:text-slate-700"
                        >
                          {isOpen ? '▾' : '▸'}
                        </button>
                        {formatTime(delivery.created_at)}
                      </td>
                      <td className="px-4 py-3 text-slate-800">
                        <EndpointName endpoint={delivery.endpoint} />
                      </td>
                      <td className="px-4 py-3">
                        <code className="bg-slate-100 px-1 rounded text-xs">{delivery.event_type}</code>
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={delivery.status} />
                      </td>
                      <td className="px-4 py-3 text-slate-700">{delivery.attempt_count}</td>
                      <td className="px-4 py-3 text-xs">
                        <LastResponse delivery={delivery} />
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="bg-slate-50">
                        <td colSpan={6} className="px-10 py-3">
                          <Attempts attempts={delivery.attempts} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
