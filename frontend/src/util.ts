export function clock(total: number): string {
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = String(Math.floor(total % 60)).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${minutes}:${seconds}`
}

export function watchUrl(videoId: string, seconds?: number): string {
  const url = `https://www.youtube.com/watch?v=${videoId}`
  return seconds === undefined ? url : `${url}&t=${Math.floor(seconds)}s`
}

/** Index of the section being played: the last one that starts at or before `time`, or -1. */
export function activeSection(starts: number[], time: number): number {
  let active = -1
  starts.forEach((start, i) => {
    if (start <= time && (active === -1 || start >= starts[active])) active = i
  })
  return active
}

export function thumbUrl(videoId: string): string {
  return `https://i.ytimg.com/vi/${videoId}/mqdefault.jpg`
}

/** True for a playlist page link (youtube.com/playlist?list=…). A watch link that merely has a list stays a single video. */
export function isPlaylistUrl(link: string): boolean {
  try {
    const url = new URL(link.includes('://') ? link.trim() : `https://${link.trim()}`)
    return url.pathname === '/playlist' && url.searchParams.has('list')
  } catch {
    return false
  }
}

export const STAGES = [
  ['queued', 'Waiting to start'],
  ['transcript', 'Fetching transcript'],
  ['transcribing', 'Transcribing the audio (slow)'],
  ['writing', 'Writing notes'],
  ['verifying', 'Checking notes against the video'],
  ['enriching', 'Adding examples and summary'],
  ['diagrams', 'Checking diagrams'],
] as const
