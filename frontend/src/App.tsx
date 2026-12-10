import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, type Job, type Notes, type NotesSummary } from './api'
import NotesView from './NotesView'
import BatchView from './BatchView'
import { STAGES, isPlaylistUrl, thumbUrl, watchUrl } from './util'

const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.')
const readHash = () => window.location.hash.match(/^#\/(notes|job|batch)\/([a-f0-9]+)$/)

export default function App() {
  const [url, setUrl] = useState('')
  const [transcript, setTranscript] = useState('')
  const [paste, setPaste] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [batchId, setBatchId] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [notes, setNotes] = useState<Notes | null>(null)
  const [history, setHistory] = useState<NotesSummary[]>([])
  const [total, setTotal] = useState(0)
  const [query, setQuery] = useState('')
  const [loadingMore, setLoadingMore] = useState(false)
  const [pollKey, setPollKey] = useState(0)
  const [retrying, setRetrying] = useState(false)
  const latestList = useRef(0)
  const [error, setError] = useState('')
  const [warning, setWarning] = useState('')
  const [submitting, setSubmitting] = useState(false)

  // Replaces the list with the first page. Only the newest request may update the screen.
  const refreshHistory = useCallback((q = '') => {
    const ticket = ++latestList.current
    api
      .list(q)
      .then((page) => {
        if (ticket !== latestList.current) return
        setHistory(page.items)
        setTotal(page.total)
      })
      .catch(() => {})
  }, [])

  async function loadMore() {
    const ticket = latestList.current
    setLoadingMore(true)
    try {
      const page = await api.list(query, history.length)
      if (ticket !== latestList.current) return
      setHistory((current) => [...current, ...page.items.filter((x) => !current.some((y) => y.id === x.id))])
      setTotal(page.total)
    } catch (e) {
      setError(message(e))
    } finally {
      setLoadingMore(false)
    }
  }

  // The list is loaded whenever it is on screen, and re-searched as you type after a short pause.
  const showList = !notes && !jobId && !batchId
  useEffect(() => {
    if (!showList) return
    const timer = window.setTimeout(() => refreshHistory(query.trim()), query ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [query, showList, refreshHistory])

  useEffect(() => {
    api
      .health()
      .then((h) => {
        if (!h.llm_configured) setWarning('No API key set. Add ANTHROPIC_API_KEY to .env and restart the backend.')
        else if (h.model === 'demo') setWarning('Demo mode: notes are placeholders, not written by AI.')
      })
      .catch(() => setWarning('The backend is not reachable.'))
  }, [])

  // The URL hash holds the current job or notes, so refresh and back work.
  useEffect(() => {
    const apply = () => {
      const [, kind, id] = readHash() ?? []
      setError('')
      setJob(null)
      setJobId(kind === 'job' ? id : null)
      setBatchId(kind === 'batch' ? id : null)
      if (kind === 'notes') api.notes(id).then(setNotes).catch((e) => setError(message(e)))
      else setNotes(null)
    }
    apply()
    window.addEventListener('hashchange', apply)
    return () => window.removeEventListener('hashchange', apply)
  }, [])

  useEffect(() => {
    if (!jobId) return
    let active = true
    let timer = 0
    let failures = 0
    const poll = async () => {
      try {
        const next = await api.job(jobId)
        if (!active) return
        failures = 0
        setJob(next)
        if (next.status === 'done') {
          window.location.replace(`#/notes/${next.notes_id}`)
          return
        }
        if (next.status === 'failed') {
          setError(next.error ?? 'The job failed.')
          if (['no_captions', 'youtube_blocked', 'transcript_failed'].includes(next.error_code ?? '')) setPaste(true)
          return
        }
      } catch (e) {
        if (!active) return
        if (++failures >= 5) return setError(message(e))
      }
      timer = window.setTimeout(poll, 1500)
    }
    poll()
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [jobId, pollKey])

  async function retry() {
    if (!jobId) return
    setRetrying(true)
    try {
      await api.retry(jobId)
      setError('')
      setJob(null)
      setPollKey((k) => k + 1) // restart polling for the same job
    } catch (e) {
      setError(message(e))
    } finally {
      setRetrying(false)
    }
  }

  async function start(link: string, text?: string, force = false) {
    setError('')
    setSubmitting(true)
    try {
      const { job_id } = await api.create(link, text, force)
      window.location.hash = `#/job/${job_id}`
    } catch (e) {
      setError(message(e))
    } finally {
      setSubmitting(false)
    }
  }

  async function startPlaylist(link: string) {
    setError('')
    setSubmitting(true)
    try {
      const { batch_id } = await api.createPlaylist(link)
      window.location.hash = `#/batch/${batch_id}`
    } catch (e) {
      setError(message(e))
    } finally {
      setSubmitting(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!paste && isPlaylistUrl(url)) startPlaylist(url)
    else start(url, paste ? transcript : undefined)
  }

  async function remove(id: string) {
    if (!window.confirm('Delete these notes?')) return
    await api.remove(id).catch((e) => setError(message(e)))
    refreshHistory(query.trim())
    if (notes?.id === id) window.location.hash = ''
  }

  const busy = submitting || (!!jobId && !error && job?.status !== 'done')
  const current = STAGES.findIndex(([key]) => key === (job?.stage ?? 'queued'))

  return (
    <main className={`mx-auto space-y-5 px-4 py-8 ${notes ? 'max-w-6xl' : 'max-w-3xl'}`}>
      <header>
        <h1 className="text-3xl font-bold">
          <a href="#">
            <span className="text-red-600">▶</span> YouTube Transcriptor
          </a>
        </h1>
        <p className="text-slate-500">Paste a video or playlist link and get structured notes with examples and diagrams.</p>
      </header>

      {warning && <p className="card border-amber-400 text-sm dark:border-amber-600">{warning}</p>}

      <form className="card space-y-3" onSubmit={submit}>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            className="field"
            aria-label="YouTube link"
            placeholder="https://www.youtube.com/watch?v=… or a playlist link"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            required
          />
          <button className="btn-primary shrink-0" disabled={busy}>
            {busy ? 'Working…' : 'Get notes'}
          </button>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={paste} onChange={(e) => setPaste(e.target.checked)} />
          Paste the transcript myself
        </label>
        {paste && (
          <textarea
            className="field h-40 text-sm"
            aria-label="Transcript"
            placeholder={'0:00 Welcome to the video…\n0:12 Today we will cover…'}
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
            required
          />
        )}
      </form>

      {error && (
        <p role="alert" className="card border-red-400 text-red-700 dark:border-red-700 dark:text-red-400">
          {error}
          {job?.retryable && (
            <button className="btn ml-3" onClick={retry} disabled={retrying}>
              {retrying ? 'Retrying…' : '↻ Retry'}
            </button>
          )}
        </p>
      )}

      {busy && jobId && (
        <ol className="card space-y-2" aria-live="polite">
          {STAGES.map(([key, label], i) => (
            <li key={key} className={i > current ? 'text-slate-400' : i === current ? 'font-semibold' : ''}>
              <span className={`mr-2 inline-block w-4 ${i === current ? 'animate-pulse' : ''}`}>
                {i < current ? '✓' : i === current ? '●' : '○'}
              </span>
              {label}
            </li>
          ))}
        </ol>
      )}

      {batchId && <BatchView key={batchId} id={batchId} />}

      {notes && (
        <NotesView
          key={notes.id}
          notes={notes}
          onSaved={setNotes}
          onRegenerate={() => {
            const link = watchUrl(notes.youtube_id)
            setUrl(link)
            start(link, undefined, true)
          }}
        />
      )}

      {showList && (history.length > 0 || query) && (
        <section className="card">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">Recent notes</h2>
            <input
              className="field max-w-xs"
              type="search"
              aria-label="Search notes by title or channel"
              placeholder="Search title or channel"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          {history.length === 0 && <p className="mt-3 text-sm text-slate-500">No notes match “{query}”.</p>}
          <ul className="mt-2 divide-y divide-slate-200 dark:divide-slate-800">
            {history.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                <a className="flex min-w-0 items-center gap-3 hover:underline" href={`#/notes/${item.id}`}>
                  <img
                    className="h-12 w-20 shrink-0 rounded bg-slate-200 object-cover dark:bg-slate-800"
                    src={thumbUrl(item.youtube_id)}
                    alt=""
                    loading="lazy"
                    referrerPolicy="no-referrer"
                  />
                  <span className="min-w-0">
                    <span className="block truncate">{item.title}</span>
                    <span className="block truncate text-sm text-slate-500">
                      {item.channel}
                      {item.channel && ' · '}
                      {new Date(item.created_at + 'Z').toLocaleDateString()}
                    </span>
                  </span>
                </a>
                <button className="btn" onClick={() => remove(item.id)}>
                  Delete
                </button>
              </li>
            ))}
          </ul>
          {history.length < total && (
            <div className="mt-3 flex items-center justify-between text-sm text-slate-500">
              <span>
                Showing {history.length} of {total}
              </span>
              <button className="btn" onClick={loadMore} disabled={loadingMore}>
                {loadingMore ? 'Loading…' : 'Load more'}
              </button>
            </div>
          )}
        </section>
      )}
    </main>
  )
}
