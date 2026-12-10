import { useState } from 'react'
import type { Notes, Section } from './api'
import ChatPanel from './ChatPanel'
import Diagram from './Diagram'
import NotesEditor from './NotesEditor'
import { useYouTubePlayer } from './Player'
import { activeSection, clock, watchUrl } from './util'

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

function CodeBlock({ label, text, copyable }: { label: string; text: string; copyable?: boolean }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard access can be refused; the text stays selectable.
    }
  }
  return (
    <div className="mt-3">
      <div className="flex items-center justify-between text-sm">
        <strong>{label}</strong>
        {copyable && (
          <button className="btn py-0.5 text-xs" onClick={copy}>
            {copied ? 'Copied' : 'Copy'}
          </button>
        )}
      </div>
      <pre className="mt-1 overflow-x-auto rounded-lg bg-slate-900 p-3 text-sm leading-relaxed text-slate-100">
        <code>{text}</code>
      </pre>
    </div>
  )
}

function AiBlock({ ai }: { ai: Section['ai'] }) {
  if (
    !ai.extra_points.length &&
    !ai.simple_example &&
    !ai.practical_example &&
    !ai.code_snippet &&
    !ai.math_example &&
    !ai.diagram_mermaid
  )
    return null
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
      {ai.code_snippet && (
        <CodeBlock label={`Code example${ai.code_language ? ` (${ai.code_language})` : ''}`} text={ai.code_snippet} copyable />
      )}
      {ai.math_example && <CodeBlock label="Math example" text={ai.math_example} />}
      {ai.diagram_mermaid && <Diagram code={ai.diagram_mermaid} />}
    </aside>
  )
}

function Sidebar({
  notes,
  player,
  active,
  editing,
}: {
  notes: Notes
  player: ReturnType<typeof useYouTubePlayer>
  active: number
  editing: boolean
}) {
  const [open, setOpen] = useState(() => window.matchMedia('(min-width: 1024px)').matches)

  function jump(index: number) {
    const target = document.getElementById(`section-${index}`)
    target?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    target?.focus({ preventScroll: true })
  }

  return (
    <aside className="space-y-4 lg:sticky lg:top-4 lg:order-2 lg:max-h-[calc(100vh-2rem)] lg:self-start lg:overflow-y-auto">
      <div className="card p-2">
        {/* The player is mounted even when hidden by an error, so the hook can retry on a new video. */}
        <div
          ref={player.mount}
          className={`aspect-video w-full overflow-hidden rounded-lg bg-black [&_iframe]:h-full [&_iframe]:w-full ${
            player.failed ? 'hidden' : ''
          }`}
        />
        {player.failed && (
          <p className="p-3 text-sm text-slate-500">The player could not load. Timestamps open YouTube instead.</p>
        )}
      </div>
      <nav className="card" aria-label="Outline" hidden={editing}>
        <button
          className="flex w-full cursor-pointer items-center justify-between text-left font-semibold"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          Outline
          <span aria-hidden>{open ? '−' : '+'}</span>
        </button>
        {open && (
          <ol className="mt-2 space-y-0.5 text-sm">
            {notes.sections.map((section, i) => (
              <li key={i}>
                <button
                  className={`flex w-full cursor-pointer gap-2 rounded px-2 py-1 text-left hover:bg-slate-100 dark:hover:bg-slate-800 ${
                    i === active ? 'bg-violet-100 font-semibold dark:bg-violet-950' : ''
                  }`}
                  aria-current={i === active ? 'true' : undefined}
                  onClick={() => jump(i)}
                >
                  {notes.has_timestamps && (
                    <span className="w-12 shrink-0 text-slate-500 tabular-nums">{clock(section.start_sec)}</span>
                  )}
                  <span>{section.heading}</span>
                </button>
              </li>
            ))}
          </ol>
        )}
      </nav>
    </aside>
  )
}

export default function NotesView({
  notes,
  onRegenerate,
  onSaved,
}: {
  notes: Notes
  onRegenerate: () => void
  onSaved: (notes: Notes) => void
}) {
  const [editing, setEditing] = useState(false)
  const [showAi, setShowAi] = useState(true)
  const [downloading, setDownloading] = useState('')
  const [error, setError] = useState('')
  const player = useYouTubePlayer(notes.youtube_id)
  const playing = notes.has_timestamps && player.ready && player.time > 0
  const active = playing
    ? activeSection(
        notes.sections.map((x) => x.start_sec),
        player.time,
      )
    : -1

  // Plays in the page when the player is ready. On narrow screens the player is at the top, so scroll to it.
  function playAt(seconds: number): boolean {
    if (!player.seek(seconds)) return false
    if (!window.matchMedia('(min-width: 1024px)').matches) window.scrollTo({ top: 0, behavior: 'smooth' })
    return true
  }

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
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <Sidebar notes={notes} player={player} active={active} editing={editing} />
      <article className="space-y-4 lg:order-1">
        {editing ? (
          <NotesEditor
            notes={notes}
            onCancel={() => setEditing(false)}
            onSaved={(saved) => {
              setEditing(false)
              onSaved(saved)
            }}
          />
        ) : (
          <>
        <header className="card">
          <h2 className="text-2xl font-bold">
            {notes.title}
            {notes.edited && (
              <span className="ml-2 rounded-full border border-slate-300 px-2 py-0.5 align-middle text-xs font-medium text-slate-500 dark:border-slate-700">
                Edited
              </span>
            )}
          </h2>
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
            <button className="btn" onClick={() => setEditing(true)}>
              ✎ Edit
            </button>
            <button
              className="btn"
              onClick={() => {
                const warning =
                  'These notes have your edits. Regenerating makes a separate new version; this edited one stays in Recent notes. Continue?'
                if (!notes.edited || window.confirm(warning)) onRegenerate()
              }}
            >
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
          <section
            key={i}
            id={`section-${i}`}
            tabIndex={-1}
            className={`card scroll-mt-4 outline-none focus-visible:ring-2 focus-visible:ring-violet-500 ${
              i === active ? 'ring-2 ring-violet-400' : ''
            }`}
          >
            <div className="flex items-baseline justify-between gap-3">
              <h3 className="text-lg font-semibold">{section.heading}</h3>
              {notes.has_timestamps && (
                <a
                  className="shrink-0 text-sm text-blue-600 hover:underline dark:text-blue-400"
                  href={watchUrl(notes.youtube_id, section.start_sec)}
                  target="_blank"
                  rel="noreferrer"
                  onClick={(e) => {
                    if (playAt(section.start_sec)) e.preventDefault()
                  }}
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

        <ChatPanel
          notesId={notes.id}
          youtubeId={notes.youtube_id}
          hasTimestamps={notes.has_timestamps}
          onSeek={playAt}
        />

        <p className="text-center text-xs text-slate-500">
          {notes.model} · {notes.usage.input_tokens.toLocaleString()} input /{' '}
          {notes.usage.output_tokens.toLocaleString()} output tokens
        </p>
          </>
        )}
      </article>
    </div>
  )
}
