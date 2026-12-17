import { useEffect, useRef, useState, FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ENDPOINT_EVENT_TYPES,
  apiErrorMessage,
  createWebhookEndpoint,
  fetchWebhookEndpoint,
  updateWebhookEndpoint,
} from '../api/webhooks'
import { ApiError, WebhookEndpointDetail, WebhookEndpointInput, WebhookEndpointStatus } from '../api/client'
import { useAuth } from '../hooks/useAuth'

const INPUT_CLASS =
  'w-full border border-slate-300 rounded px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500'

function SecretField({ secret }: { secret: string }) {
  const [revealed, setRevealed] = useState(false)
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const resetTimer = useRef<ReturnType<typeof setTimeout>>()

  useEffect(() => () => clearTimeout(resetTimer.current), [])

  async function handleCopy() {
    clearTimeout(resetTimer.current)
    try {
      // navigator.clipboard is missing outside secure contexts, and writes can be refused.
      await navigator.clipboard.writeText(secret)
      setCopyState('copied')
      resetTimer.current = setTimeout(() => setCopyState('idle'), 2000)
    } catch {
      setRevealed(true)
      setCopyState('failed')
    }
  }

  return (
    <div>
      <span className="block text-sm font-medium text-slate-700 mb-1">Signing secret</span>
      <div className="flex items-center gap-2">
        <code className="flex-1 bg-slate-100 rounded px-3 py-2 text-xs font-mono break-all">
          {revealed ? secret : 'whsec_' + '•'.repeat(24)}
        </code>
        <button
          type="button"
          onClick={() => setRevealed(!revealed)}
          className="text-indigo-600 hover:text-indigo-800 text-xs font-medium"
        >
          {revealed ? 'Hide' : 'Reveal'}
        </button>
        <button
          type="button"
          onClick={handleCopy}
          className="text-indigo-600 hover:text-indigo-800 text-xs font-medium"
        >
          {copyState === 'copied' ? 'Copied' : 'Copy'}
        </button>
      </div>
      {copyState === 'failed' && (
        <p className="text-amber-700 text-xs mt-1">Couldn't copy automatically. Select the secret and copy it.</p>
      )}
      <p className="text-slate-400 text-xs mt-1">
        Use it to verify the <code>Webhook-Signature</code> header on each request.
      </p>
    </div>
  )
}

function Form({ endpoint }: { endpoint?: WebhookEndpointDetail }) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const isEdit = endpoint !== undefined

  const [url, setUrl] = useState(endpoint?.url ?? '')
  const [description, setDescription] = useState(endpoint?.description ?? '')
  const [eventType, setEventType] = useState(endpoint?.event_type ?? ENDPOINT_EVENT_TYPES[0])
  const [status, setStatus] = useState<WebhookEndpointStatus>(endpoint?.status ?? 'active')
  const [disabledDetail, setDisabledDetail] = useState(endpoint?.disabled_detail ?? '')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // The system's explanation for an automatic disable can't be edited (the API rejects it).
  const detailLocked = endpoint?.disabled_reason === 'failing' && status === 'disabled'

  const mutation = useMutation({
    mutationFn: () => {
      const input: WebhookEndpointInput = {
        url,
        description,
        status,
        disabled_detail: status === 'disabled' ? disabledDetail : '',
      }
      if (isEdit) {
        if (detailLocked) input.disabled_detail = endpoint.disabled_detail
        return updateWebhookEndpoint(endpoint.id, input)
      }
      return createWebhookEndpoint({ ...input, event_type: eventType })
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: ['webhook-endpoints'] })
      if (isEdit) {
        navigate('/developers')
      } else {
        navigate(`/developers/endpoints/${saved.id}`, { state: { created: true } })
      }
    },
    onError: (err) => {
      setErrorMsg(apiErrorMessage(err, 'Failed to save endpoint. Check the fields and try again.'))
    },
  })

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setErrorMsg(null)
    mutation.mutate()
  }

  return (
    <>
      {errorMsg && (
        <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded px-3 py-2 mb-4">
          {errorMsg}
        </div>
      )}

      <form onSubmit={handleSubmit} className="bg-white border border-slate-200 rounded-lg p-6 space-y-4">
        <div>
          <label htmlFor="url" className="block text-sm font-medium text-slate-700 mb-1">
            Destination URL
          </label>
          <input
            id="url"
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            required
            placeholder="https://example.com/webhook"
            className={INPUT_CLASS}
          />
          <p className="text-slate-400 text-xs mt-1">
            For local testing, use{' '}
            <code className="bg-slate-100 px-1 rounded">http://localhost:8027/hook</code>
          </p>
        </div>

        <div>
          <label htmlFor="description" className="block text-sm font-medium text-slate-700 mb-1">
            Description
          </label>
          <input
            id="description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            maxLength={255}
            placeholder="e.g. Approvals Slack bot"
            className={INPUT_CLASS}
          />
        </div>

        <div>
          <label htmlFor="event_type" className="block text-sm font-medium text-slate-700 mb-1">
            Event type
          </label>
          <select
            id="event_type"
            value={eventType}
            onChange={(e) => setEventType(e.target.value)}
            disabled={isEdit}
            className={`${INPUT_CLASS} bg-white disabled:bg-slate-50 disabled:text-slate-500`}
          >
            {ENDPOINT_EVENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
          {isEdit && (
            <p className="text-slate-400 text-xs mt-1">
              The event type can't be changed. Create a new endpoint for another type.
            </p>
          )}
        </div>

        <div>
          <label htmlFor="status" className="block text-sm font-medium text-slate-700 mb-1">
            Status
          </label>
          <select
            id="status"
            value={status}
            onChange={(e) => setStatus(e.target.value as WebhookEndpointStatus)}
            className={`${INPUT_CLASS} bg-white`}
          >
            <option value="active">Active</option>
            <option value="disabled">Disabled</option>
          </select>
        </div>

        {status === 'disabled' && (
          <div>
            <label htmlFor="disabled_detail" className="block text-sm font-medium text-slate-700 mb-1">
              Reason for disabling <span className="text-slate-400 font-normal">(optional)</span>
            </label>
            <input
              id="disabled_detail"
              value={disabledDetail}
              onChange={(e) => setDisabledDetail(e.target.value)}
              readOnly={detailLocked}
              maxLength={255}
              className={`${INPUT_CLASS} read-only:bg-slate-50 read-only:text-slate-500`}
            />
            {detailLocked && (
              <p className="text-amber-700 text-xs mt-1">
                Disabled automatically after repeated failures. Set the status to Active to re-enable it.
              </p>
            )}
          </div>
        )}

        {isEdit && <SecretField secret={endpoint.secret} />}

        <div className="flex gap-3">
          <button
            type="submit"
            disabled={mutation.isPending}
            className="bg-indigo-600 text-white text-sm px-4 py-2 rounded hover:bg-indigo-700 disabled:opacity-60 disabled:cursor-not-allowed"
          >
            {mutation.isPending ? 'Saving…' : isEdit ? 'Save changes' : 'Create endpoint'}
          </button>
          <button
            type="button"
            onClick={() => navigate('/developers')}
            className="text-slate-600 text-sm px-4 py-2 rounded hover:bg-slate-100"
          >
            Cancel
          </button>
        </div>
      </form>
    </>
  )
}

// The add and edit routes render this page in the same place, so React would
// keep one instance across /new -> /:id. Keying on the id gives each its own.
export default function WebhookEndpointForm() {
  const { id } = useParams()
  return <WebhookEndpointFormPage key={id ?? 'new'} id={id} />
}

function WebhookEndpointFormPage({ id }: { id?: string }) {
  const { isAdmin } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  // Shown once after creating: the flag is read into state, then cleared from
  // history so a reload or Back doesn't show it again.
  const [justCreated] = useState((location.state as { created?: boolean } | null)?.created === true)

  useEffect(() => {
    if (justCreated) navigate(location.pathname, { replace: true, state: null })
  }, [justCreated, navigate, location.pathname])

  const endpointQuery = useQuery({
    queryKey: ['webhook-endpoints', id],
    queryFn: () => fetchWebhookEndpoint(id!),
    enabled: isAdmin && id !== undefined,
  })

  if (!isAdmin) {
    return <Navigate to="/contracts" replace />
  }

  return (
    <div className="max-w-xl">
      <Link to="/developers" className="text-indigo-600 hover:text-indigo-800 text-sm mb-4 inline-block">
        ← Back to developer settings
      </Link>
      <h1 className="text-xl font-semibold text-slate-900 mb-1">
        {id ? 'Edit endpoint' : 'Add endpoint'}
      </h1>
      <p className="text-slate-500 text-sm mb-6">
        Each endpoint receives one event type, signed with its own secret.
      </p>

      {justCreated && (
        <div className="bg-green-50 border border-green-200 text-green-800 text-sm rounded px-3 py-2 mb-4">
          Endpoint created. Copy its signing secret below.
        </div>
      )}

      {id === undefined ? (
        <Form />
      ) : endpointQuery.isLoading ? (
        <p className="text-slate-500 text-sm">Loading…</p>
      ) : endpointQuery.isError || !endpointQuery.data ? (
        <div className="bg-red-50 border border-red-200 text-red-700 rounded px-4 py-3 text-sm">
          {endpointQuery.error instanceof ApiError && endpointQuery.error.status === 404
            ? 'Endpoint not found.'
            : 'Failed to load endpoint. Please refresh the page.'}
        </div>
      ) : (
        <Form key={endpointQuery.data.updated_at} endpoint={endpointQuery.data} />
      )}
    </div>
  )
}
