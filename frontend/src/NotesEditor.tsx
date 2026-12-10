import { useState } from 'react'
import { api, type Notes } from './api'

// Lists are edited as one item per line; everything else is a plain text field.
interface Draft {
  heading: string
  start_sec: number
  end_sec: number
  points: string
  extra_points: string
  simple_example: string
  practical_example: string
  code_language: string
  code_snippet: string
  math_example: string
  diagram_mermaid: string
}

const lines = (text: string) => text.split('\n')
const toDrafts = (notes: Notes): Draft[] =>
  notes.sections.map((s) => ({
    heading: s.heading,
    start_sec: s.start_sec,
    end_sec: s.end_sec,
    points: s.points.join('\n'),
    extra_points: s.ai.extra_points.join('\n'),
    simple_example: s.ai.simple_example,
    practical_example: s.ai.practical_example,
    code_language: s.ai.code_language,
    code_snippet: s.ai.code_snippet ?? '',
    math_example: s.ai.math_example ?? '',
    diagram_mermaid: s.ai.diagram_mermaid ?? '',
  }))

function Field({
  label,
  value,
  onChange,
  rows,
  mono,
  hint,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  rows?: number
  mono?: boolean
  hint?: string
}) {
  const classes = `field mt-1 text-sm ${mono ? 'font-mono' : ''}`
  return (
    <label className="mt-3 block">
      <span className="text-sm font-medium">{label}</span>
      {hint && <span className="ml-2 text-xs text-slate-500">{hint}</span>}
      {rows ? (
        <textarea className={classes} rows={rows} value={value} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input className={classes} value={value} onChange={(e) => onChange(e.target.value)} />
      )}
    </label>
  )
}

const rowsFor = (text: string, min = 3) => Math.min(20, Math.max(min, text.split('\n').length + 1))

export default function NotesEditor({
  notes,
  onCancel,
  onSaved,
}: {
  notes: Notes
  onCancel: () => void
  onSaved: (notes: Notes) => void
}) {
  const [title, setTitle] = useState(notes.title)
  const [summary, setSummary] = useState(notes.summary)
  const [drafts, setDrafts] = useState(() => toDrafts(notes))
  const [takeaways, setTakeaways] = useState(notes.key_takeaways.join('\n'))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const initial = JSON.stringify([notes.title, notes.summary, toDrafts(notes), notes.key_takeaways.join('\n')])
  const dirty = JSON.stringify([title, summary, drafts, takeaways]) !== initial

  const update = (index: number, change: Partial<Draft>) =>
    setDrafts((current) => current.map((d, i) => (i === index ? { ...d, ...change } : d)))
  const move = (index: number, by: number) =>
    setDrafts((current) => {
      const next = [...current]
      ;[next[index], next[index + by]] = [next[index + by], next[index]]
      return next
    })

  function cancel() {
    if (!dirty || window.confirm('Discard your changes?')) onCancel()
  }

  async function save() {
    setSaving(true)
    setError('')
    try {
      const saved = await api.edit(notes.id, {
        title,
        summary,
        key_takeaways: lines(takeaways),
        sections: drafts.map((d) => ({
          heading: d.heading,
          start_sec: d.start_sec,
          end_sec: d.end_sec,
          points: lines(d.points),
          ai: {
            extra_points: lines(d.extra_points),
            simple_example: d.simple_example,
            practical_example: d.practical_example,
            code_language: d.code_language,
            code_snippet: d.code_snippet.trim() ? d.code_snippet : null,
            math_example: d.math_example.trim() ? d.math_example : null,
            diagram_mermaid: d.diagram_mermaid.trim() ? d.diagram_mermaid : null,
          },
        })),
      })
      onSaved(saved)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-4">
      <section className="card">
        <h2 className="text-xl font-bold">Edit notes</h2>
        <p className="mt-1 text-sm text-slate-500">
          Lists take one item per line. Empty lines are dropped. Timestamps stay as they are.
        </p>
        <Field label="Title" value={title} onChange={setTitle} />
        <Field label="Summary" value={summary} onChange={setSummary} rows={rowsFor(summary)} />
      </section>

      {drafts.map((d, i) => (
        <section key={i} className="card">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Section {i + 1}</h3>
            <div className="flex gap-1">
              <button className="btn" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move section up">
                ↑
              </button>
              <button
                className="btn"
                disabled={i === drafts.length - 1}
                onClick={() => move(i, 1)}
                aria-label="Move section down"
              >
                ↓
              </button>
              <button
                className="btn"
                disabled={drafts.length === 1}
                onClick={() => window.confirm('Delete this section?') && setDrafts((c) => c.filter((_, j) => j !== i))}
              >
                Delete
              </button>
            </div>
          </div>
          <Field label="Heading" value={d.heading} onChange={(v) => update(i, { heading: v })} />
          <Field
            label="Points from the video"
            hint="one per line"
            value={d.points}
            rows={rowsFor(d.points)}
            onChange={(v) => update(i, { points: v })}
          />
          <fieldset className="mt-4 rounded-r-lg border-l-4 border-violet-500 bg-violet-50 p-3 dark:bg-violet-950/40">
            <legend className="px-1 text-xs font-semibold tracking-wide text-violet-700 uppercase dark:text-violet-300">
              AI explanation
            </legend>
            <Field
              label="Extra points"
              hint="one per line"
              value={d.extra_points}
              rows={rowsFor(d.extra_points, 2)}
              onChange={(v) => update(i, { extra_points: v })}
            />
            <Field label="Simple example" value={d.simple_example} onChange={(v) => update(i, { simple_example: v })} />
            <Field
              label="Practical example"
              value={d.practical_example}
              onChange={(v) => update(i, { practical_example: v })}
            />
            <Field
              label="Code language"
              hint="for example python"
              value={d.code_language}
              onChange={(v) => update(i, { code_language: v })}
            />
            <Field
              label="Code example"
              mono
              value={d.code_snippet}
              rows={rowsFor(d.code_snippet, 3)}
              onChange={(v) => update(i, { code_snippet: v })}
            />
            <Field
              label="Math example"
              mono
              value={d.math_example}
              rows={rowsFor(d.math_example, 3)}
              onChange={(v) => update(i, { math_example: v })}
            />
            <Field
              label="Diagram"
              hint="Mermaid code"
              mono
              value={d.diagram_mermaid}
              rows={rowsFor(d.diagram_mermaid, 3)}
              onChange={(v) => update(i, { diagram_mermaid: v })}
            />
          </fieldset>
        </section>
      ))}

      <section className="card">
        <Field
          label="Key takeaways"
          hint="one per line"
          value={takeaways}
          rows={rowsFor(takeaways)}
          onChange={setTakeaways}
        />
      </section>

      <div className="card sticky bottom-3 flex flex-wrap items-center gap-2">
        <button className="btn-primary" disabled={saving || !dirty} onClick={save}>
          {saving ? 'Saving…' : 'Save changes'}
        </button>
        <button className="btn" disabled={saving} onClick={cancel}>
          Cancel
        </button>
        {error && (
          <span role="alert" className="text-sm text-red-600 dark:text-red-400">
            {error}
          </span>
        )}
      </div>
    </div>
  )
}
