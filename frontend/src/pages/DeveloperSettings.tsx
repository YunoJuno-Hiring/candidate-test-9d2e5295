import { ReactNode, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  apiErrorMessage,
  deleteWebhookEndpoint,
  fetchWebhookEndpoints,
  sendTestEvent,
} from '../api/webhooks'
import { WebhookEndpoint } from '../api/client'
import { StatusBadge } from '../components/StatusBadge'
import { useAuth } from '../hooks/useAuth'

function DisabledNote({ endpoint }: { endpoint: WebhookEndpoint }) {
  if (endpoint.status !== 'disabled') return null
  return (
    <div className="mt-1 text-xs text-slate-500 max-w-xs">
      {endpoint.disabled_reason === 'failing' && (
        <p className="text-amber-700">Disabled automatically after repeated failures</p>
      )}
      {endpoint.disabled_detail && <p>{endpoint.disabled_detail}</p>}
    </div>
  )
}

export default function DeveloperSettings() {
  const { isAdmin } = useAuth()
  const [successMsg, setSuccessMsg] = useState<ReactNode>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const queryClient = useQueryClient()

  const endpointsQuery = useQuery({
    queryKey: ['webhook-endpoints'],
    queryFn: fetchWebhookEndpoints,
    enabled: isAdmin,
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteWebhookEndpoint(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['webhook-endpoints'] })
      setSuccessMsg('Endpoint deleted.')
      setErrorMsg(null)
    },
    onError: () => {
      setErrorMsg('Failed to delete endpoint. Please try again.')
      setSuccessMsg(null)
    },
  })

  const sendTestMutation = useMutation({
    mutationFn: (endpoint: WebhookEndpoint) => sendTestEvent(endpoint.id),
    onSuccess: (_delivery, endpoint) => {
      queryClient.invalidateQueries({ queryKey: ['webhook-deliveries'] })
      setSuccessMsg(
        <>
          Test event queued for {endpoint.description || endpoint.url} —{' '}
          <Link
            to={`/developers/deliveries?endpoint=${endpoint.id}`}
            className="font-medium underline hover:text-green-900"
          >
            view in delivery log
          </Link>
        </>,
      )
      setErrorMsg(null)
    },
    onError: (err) => {
      setErrorMsg(apiErrorMessage(err, 'Failed to queue test event. Please try again.'))
      setSuccessMsg(null)
    },
  })

  if (!isAdmin) {
    return <Navigate to="/contracts" replace />
  }

  function handleSendTest(endpoint: WebhookEndpoint) {
    setSuccessMsg(null)
    setErrorMsg(null)
    sendTestMutation.mutate(endpoint)
  }

  function handleDelete(endpoint: WebhookEndpoint) {
    if (!window.confirm('Delete this endpoint? It will stop receiving events.')) return
    setSuccessMsg(null)
    setErrorMsg(null)
    deleteMutation.mutate(endpoint.id)
  }

  return (
    <div className="space-y-8">
      <div className="flex items-start justify-between gap-6">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 mb-1">Developer settings</h1>
          <p className="text-slate-500 text-sm">
            Configure webhook endpoints to receive event notifications from YunoJuno.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Link
            to="/developers/deliveries"
            className="border border-slate-300 text-slate-700 text-sm px-4 py-2 rounded hover:bg-slate-100 whitespace-nowrap"
          >
            Delivery log
          </Link>
          <Link
            to="/developers/endpoints/new"
            className="bg-indigo-600 text-white text-sm px-4 py-2 rounded hover:bg-indigo-700 whitespace-nowrap"
          >
            Add endpoint
          </Link>
        </div>
      </div>

      {successMsg && (
        <div className="bg-green-50 border border-green-200 text-green-800 text-sm rounded px-3 py-2">
          {successMsg}
        </div>
      )}
      {errorMsg && (
        <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded px-3 py-2">
          {errorMsg}
        </div>
      )}

      <div>
        <h2 className="text-base font-medium text-slate-800 mb-3">Webhook endpoints</h2>

        {endpointsQuery.isLoading ? (
          <p className="text-slate-500 text-sm">Loading…</p>
        ) : endpointsQuery.isError ? (
          <p className="text-red-600 text-sm">Failed to load endpoints.</p>
        ) : !endpointsQuery.data || endpointsQuery.data.length === 0 ? (
          <div className="bg-white border border-slate-200 rounded-lg px-6 py-10 text-center">
            <p className="text-slate-500 text-sm">No webhook endpoints configured.</p>
          </div>
        ) : (
          <div className="bg-white border border-slate-200 rounded-lg overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 border-b border-slate-200">
                <tr>
                  <th className="text-left px-4 py-3 font-medium text-slate-600">Description</th>
                  <th className="text-left px-4 py-3 font-medium text-slate-600">Event type</th>
                  <th className="text-left px-4 py-3 font-medium text-slate-600">URL</th>
                  <th className="text-left px-4 py-3 font-medium text-slate-600">Status</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {endpointsQuery.data.map((ep) => (
                  <tr key={ep.id} className="align-top">
                    <td className="px-4 py-3 text-slate-800">{ep.description || '—'}</td>
                    <td className="px-4 py-3">
                      <code className="bg-slate-100 px-1 rounded text-xs">{ep.event_type}</code>
                    </td>
                    <td className="px-4 py-3 text-slate-700 font-mono text-xs break-all">{ep.url}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={ep.status} />
                      <DisabledNote endpoint={ep} />
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap space-x-3">
                      <Link
                        to={`/developers/endpoints/${ep.id}`}
                        className="text-indigo-600 hover:text-indigo-800 text-xs font-medium"
                      >
                        Edit
                      </Link>
                      <button
                        onClick={() => handleSendTest(ep)}
                        disabled={sendTestMutation.isPending}
                        className="text-indigo-600 hover:text-indigo-800 text-xs font-medium disabled:opacity-50"
                      >
                        {sendTestMutation.isPending && sendTestMutation.variables?.id === ep.id
                          ? 'Sending…'
                          : 'Send test'}
                      </button>
                      <button
                        onClick={() => handleDelete(ep)}
                        disabled={deleteMutation.isPending}
                        className="text-red-600 hover:text-red-800 text-xs disabled:opacity-50"
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
