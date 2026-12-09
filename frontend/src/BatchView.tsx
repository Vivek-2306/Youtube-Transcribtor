import { useEffect, useState } from 'react'
import { api, type Batch, type BatchItem } from './api'
import { STAGES, watchUrl } from './util'

const stageLabel = (stage: string) => STAGES.find(([key]) => key === stage)?.[1] ?? 'Working'

function Status({ item }: { item: BatchItem }) {
  if (item.status === 'done') return <span className="text-green-700 dark:text-green-400">✓ Done</span>
  if (item.status === 'failed') return <span className="text-red-600 dark:text-red-400">✗ Failed</span>
  if (item.status === 'skipped') return <span className="text-amber-700 dark:text-amber-400">Skipped</span>
  return <span className="animate-pulse text-slate-500">{item.status === 'queued' ? 'Waiting' : stageLabel(item.stage)}…</span>
}

export default function BatchView({ id }: { id: string }) {
  const [batch, setBatch] = useState<Batch | null>(null)
  const [error, setError] = useState('')
  const [pollKey, setPollKey] = useState(0)

  useEffect(() => {
    let active = true
    let timer = 0
    let failures = 0
    const poll = async () => {
      try {
        const next = await api.batch(id)
        if (!active) return
        failures = 0
        setBatch(next)
        if (next.finished) return
      } catch (e) {
        if (!active) return
        if (++failures >= 5) return setError(e instanceof Error ? e.message : 'Something went wrong.')
      }
      timer = window.setTimeout(poll, 2000)
    }
    poll()
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [id, pollKey])

  async function retry(item: BatchItem) {
    if (!item.job_id) return
    try {
      await api.retry(item.job_id)
      setPollKey((k) => k + 1) // starts polling again
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.')
    }
  }

  if (error) return <p role="alert" className="card border-red-400 text-red-700 dark:text-red-400">{error}</p>
  if (!batch) return <p className="card text-slate-500">Reading the playlist…</p>

  const done = batch.items.filter((i) => i.status === 'done').length
  return (
    <section className="card space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">{batch.title || 'Playlist'}</h2>
          <p className="text-sm text-slate-500" aria-live="polite">
            {done} of {batch.items.length} done{batch.finished ? '' : ' · working…'}
          </p>
        </div>
        {done > 0 && (
          <a className="btn" href={`/api/batches/${batch.id}/export?format=md`} download>
            ⬇ All notes (Markdown)
          </a>
        )}
      </div>
      {batch.truncated && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          This playlist is longer than the limit, so only the first {batch.items.length} videos were used.
        </p>
      )}
      <ul className="divide-y divide-slate-200 dark:divide-slate-800">
        {batch.items.map((item) => (
          <li key={item.youtube_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div className="min-w-0">
              {item.notes_id ? (
                <a className="block truncate hover:underline" href={`#/notes/${item.notes_id}`}>
                  {item.title}
                </a>
              ) : (
                <a className="block truncate" href={watchUrl(item.youtube_id)} target="_blank" rel="noreferrer">
                  {item.title}
                </a>
              )}
              {item.error && <p className="text-sm text-red-600 dark:text-red-400">{item.error}</p>}
            </div>
            <div className="flex shrink-0 items-center gap-2 text-sm">
              <Status item={item} />
              {item.retryable && (
                <button className="btn" onClick={() => retry(item)}>
                  ↻ Retry
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {batch.items.some((i) => i.status === 'skipped') && (
        <p className="text-xs text-slate-500">Paste the playlist link again later to continue where this stopped.</p>
      )}
    </section>
  )
}
