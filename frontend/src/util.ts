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
