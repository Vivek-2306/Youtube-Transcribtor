export interface Section {
  heading: string
  start_sec: number
  end_sec: number
  points: string[]
  ai: {
    extra_points: string[]
    simple_example: string
    practical_example: string
    code_snippet: string | null
    code_language: string
    math_example: string | null
    diagram_mermaid: string | null
  }
}

export interface Notes {
  id: string
  youtube_id: string
  video_title: string
  channel: string
  is_auto_generated: boolean
  has_timestamps: boolean
  title: string
  summary: string
  sections: Section[]
  key_takeaways: string[]
  edited: boolean
  model: string
  usage: { input_tokens: number; output_tokens: number }
}

export type NotesEdit = Pick<Notes, 'title' | 'summary' | 'sections' | 'key_takeaways'>

export interface Job {
  status: 'queued' | 'running' | 'done' | 'failed'
  stage: string
  notes_id: string | null
  error_code: string | null
  error: string | null
  retryable: boolean
}

export interface NotesSummary {
  id: string
  title: string
  channel: string
  youtube_id: string
  created_at: string
}

export interface NotesPage {
  total: number
  items: NotesSummary[]
}

export interface Answer {
  covered: boolean
  from_video: string
  ai_context: string
  citations: number[]
}

export interface BatchItem {
  youtube_id: string
  title: string
  status: 'queued' | 'running' | 'done' | 'failed' | 'skipped'
  stage: string
  job_id: string | null
  notes_id: string | null
  error: string | null
  retryable: boolean
}

export interface Batch {
  id: string
  title: string
  truncated: boolean
  items: BatchItem[]
  finished: boolean
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : null
    throw new Error(detail ?? `Request failed (${response.status}). Is the backend running?`)
  }
  return response.status === 204 ? (undefined as T) : response.json()
}

export const api = {
  health: () => request<{ model: string; llm_configured: boolean }>('/api/health'),
  create: (url: string, transcript?: string, force = false) =>
    request<{ job_id: string }>('/api/notes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, transcript: transcript || null, force }),
    }),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  notes: (id: string) => request<Notes>(`/api/notes/${id}`),
  ask: (id: string, question: string, history: { question: string; answer: string }[]) =>
    request<Answer>(`/api/notes/${id}/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history }),
    }),
  createPlaylist: (url: string) =>
    request<{ batch_id: string }>('/api/playlists', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    }),
  batch: (id: string) => request<Batch>(`/api/batches/${id}`),
  edit: (id: string, body: NotesEdit) =>
    request<Notes>(`/api/notes/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  retry: (id: string) => request<{ job_id: string }>(`/api/jobs/${id}/retry`, { method: 'POST' }),
  list: (q = '', offset = 0, limit = 20) =>
    request<NotesPage>(`/api/notes?${new URLSearchParams({ q, offset: String(offset), limit: String(limit) })}`),
  remove: (id: string) => request<void>(`/api/notes/${id}`, { method: 'DELETE' }),
}
