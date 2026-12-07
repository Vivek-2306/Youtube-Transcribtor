import { useState } from 'react'
import type { Notes, Section } from './api'
import Diagram from './Diagram'
import { clock, watchUrl } from './util'

const FORMATS = [
  ['md', 'Markdown'],
  ['docx', 'Word'],
  ['pdf', 'PDF'],
] as const

function Bullets({ items }: { items: string[] }) {
  return (
    <ul className="mt-2 list-disc space-y-1 pl-5">
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </ul>
  )
}

function AiBlock({ ai }: { ai: Section['ai'] }) {
  if (!ai.extra_points.length && !ai.simple_example && !ai.practical_example && !ai.diagram_mermaid) return null
  return (
    <aside className="mt-4 rounded-r-lg border-l-4 border-violet-500 bg-violet-50 p-4 dark:bg-violet-950/40">
      <p className="text-xs font-semibold tracking-wide text-violet-700 uppercase dark:text-violet-300">
        AI explanation
      </p>
      {ai.extra_points.length > 0 && <Bullets items={ai.extra_points} />}
      {ai.simple_example && (
        <p className="mt-2">
          <strong>Simple example: </strong>
          {ai.simple_example}
        </p>
      )}
      {ai.practical_example && (
        <p className="mt-2">
          <strong>Practical example: </strong>
          {ai.practical_example}
        </p>
      )}
      {ai.diagram_mermaid && <Diagram code={ai.diagram_mermaid} />}
    </aside>
  )
}

export default function NotesView({ notes, onRegenerate }: { notes: Notes; onRegenerate: () => void }) {
  const [showAi, setShowAi] = useState(true)
  const [downloading, setDownloading] = useState('')
  const [error, setError] = useState('')

  async function download(format: string) {
    setDownloading(format)
    setError('')
    try {
      const response = await fetch(`/api/notes/${notes.id}/export?format=${format}`)
      if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail ?? 'Download failed.')
      const name = response.headers.get('Content-Disposition')?.match(/filename="(.+)"/)?.[1]
      const link = document.createElement('a')
      link.href = URL.createObjectURL(await response.blob())
      link.download = name ?? `notes.${format}`
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Download failed.')
    } finally {
      setDownloading('')
    }
  }

  return (
    <article className="space-y-4">
      <header className="card">
        <h2 className="text-2xl font-bold">{notes.title}</h2>
        <p className="mt-1 text-sm text-slate-500">
          <a className="underline" href={watchUrl(notes.youtube_id)} target="_blank" rel="noreferrer">
            {notes.video_title || 'Watch on YouTube'}
          </a>
          {notes.channel && ` · ${notes.channel}`}
        </p>
        <p className="mt-2 text-sm text-amber-700 dark:text-amber-400">
          {notes.is_auto_generated && 'Based on auto-generated captions, which can contain errors. '}
          Content shown only on screen (slides, code) is not included.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {FORMATS.map(([format, label]) => (
            <button key={format} className="btn" disabled={!!downloading} onClick={() => download(format)}>
              {downloading === format ? 'Preparing…' : `⬇ ${label}`}
            </button>
          ))}
          <button className="btn" onClick={onRegenerate}>
            ↻ Regenerate
          </button>
          <label className="ml-auto flex items-center gap-2 text-sm">
            <input type="checkbox" checked={showAi} onChange={(e) => setShowAi(e.target.checked)} />
            Show AI explanations
          </label>
        </div>
        {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      </header>

      <section className="card">
        <h3 className="text-lg font-semibold">Summary</h3>
        <p className="mt-2">{notes.summary}</p>
      </section>

      {notes.sections.map((section, i) => (
        <section key={i} className="card">
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-lg font-semibold">{section.heading}</h3>
            {notes.has_timestamps && (
              <a
                className="shrink-0 text-sm text-blue-600 hover:underline dark:text-blue-400"
                href={watchUrl(notes.youtube_id, section.start_sec)}
                target="_blank"
                rel="noreferrer"
              >
                ▶ {clock(section.start_sec)}
              </a>
            )}
          </div>
          <Bullets items={section.points} />
          {showAi && <AiBlock ai={section.ai} />}
        </section>
      ))}

      <section className="card">
        <h3 className="text-lg font-semibold">Key takeaways</h3>
        <Bullets items={notes.key_takeaways} />
      </section>

      <p className="text-center text-xs text-slate-500">
        {notes.model} · {notes.usage.input_tokens.toLocaleString()} input /{' '}
        {notes.usage.output_tokens.toLocaleString()} output tokens
      </p>
    </article>
  )
}
