import { useState, type FormEvent } from 'react'
import { api, type Answer } from './api'
import { clock, watchUrl } from './util'

interface Turn {
  question: string
  answer?: Answer
  error?: string
}

interface Props {
  notesId: string
  youtubeId: string
  hasTimestamps: boolean
  /** Plays the video at this time inside the page; false when the player is not available. */
  onSeek: (seconds: number) => boolean
}

export default function ChatPanel({ notesId, youtubeId, hasTimestamps, onSeek }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    const text = question.trim()
    if (!text || asking) return
    // Earlier answered questions give the model context for follow-ups.
    const history = turns
      .filter((t) => t.answer)
      .slice(-6)
      .map((t) => ({ question: t.question, answer: t.answer!.from_video || 'The video does not cover this.' }))
    setQuestion('')
    setAsking(true)
    const index = turns.length
    setTurns((current) => [...current, { question: text }])
    try {
      const answer = await api.ask(notesId, text, history)
      setTurns((current) => current.map((t, i) => (i === index ? { ...t, answer } : t)))
    } catch (e) {
      const error = e instanceof Error ? e.message : 'Something went wrong.'
      setTurns((current) => current.map((t, i) => (i === index ? { ...t, error } : t)))
    } finally {
      setAsking(false)
    }
  }

  return (
    <section className="card" aria-label="Ask about this video">
      <h3 className="text-lg font-semibold">Ask about this video</h3>
      <p className="mt-1 text-sm text-slate-500">
        Answers come from the transcript, with the moments they are based on.
      </p>

      <div className="mt-3 space-y-4" aria-live="polite">
        {turns.map((turn, i) => (
          <div key={i} className="space-y-2">
            <p className="font-medium">{turn.question}</p>
            {!turn.answer && !turn.error && <p className="animate-pulse text-slate-500">Reading the transcript…</p>}
            {turn.error && <p className="text-sm text-red-600 dark:text-red-400">{turn.error}</p>}
            {turn.answer && (
              <>
                <p>{turn.answer.covered ? turn.answer.from_video : 'The video does not seem to cover this.'}</p>
                {hasTimestamps && turn.answer.citations.length > 0 && (
                  <p className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-slate-500">In the video:</span>
                    {turn.answer.citations.map((seconds) => (
                      <a
                        key={seconds}
                        className="rounded-full border border-slate-300 px-2 py-0.5 text-blue-600 hover:bg-slate-100 dark:border-slate-700 dark:text-blue-400 dark:hover:bg-slate-800"
                        href={watchUrl(youtubeId, seconds)}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => {
                          if (onSeek(seconds)) e.preventDefault()
                        }}
                      >
                        ▶ {clock(seconds)}
                      </a>
                    ))}
                  </p>
                )}
                {turn.answer.ai_context && (
                  <aside className="rounded-r-lg border-l-4 border-violet-500 bg-violet-50 p-3 text-sm dark:bg-violet-950/40">
                    <p className="text-xs font-semibold tracking-wide text-violet-700 uppercase dark:text-violet-300">
                      AI context, not from the video
                    </p>
                    <p className="mt-1">{turn.answer.ai_context}</p>
                  </aside>
                )}
              </>
            )}
          </div>
        ))}
      </div>

      <form className="mt-4 flex flex-col gap-2 sm:flex-row" onSubmit={submit}>
        <input
          className="field"
          aria-label="Your question"
          placeholder="What does the speaker say about…?"
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button className="btn-primary shrink-0" disabled={asking || !question.trim()}>
          {asking ? 'Asking…' : 'Ask'}
        </button>
      </form>
    </section>
  )
}
