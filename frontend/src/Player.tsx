import { useCallback, useEffect, useRef, useState } from 'react'

interface YTPlayer {
  seekTo(seconds: number, allowSeekAhead: boolean): void
  playVideo(): void
  getCurrentTime(): number
  destroy(): void
}
interface YTApi {
  Player: new (
    element: HTMLElement,
    options: {
      host: string
      videoId: string
      playerVars: Record<string, number>
      events: { onReady: () => void; onError: () => void }
    },
  ) => YTPlayer
}
declare global {
  interface Window {
    YT?: YTApi
    onYouTubeIframeAPIReady?: () => void
  }
}

let apiPromise: Promise<YTApi> | null = null

// YouTube's own script is loaded only when notes are opened, and only once.
function loadApi(): Promise<YTApi> {
  if (window.YT?.Player) return Promise.resolve(window.YT)
  apiPromise ??= new Promise((resolve, reject) => {
    window.onYouTubeIframeAPIReady = () => resolve(window.YT!)
    const script = document.createElement('script')
    script.src = 'https://www.youtube.com/iframe_api'
    script.onerror = () => {
      apiPromise = null
      reject(new Error('The YouTube player could not be loaded.'))
    }
    document.head.append(script)
  })
  return apiPromise
}

/**
 * An embedded player plus its clock. `seek` returns false when the player is not available
 * (blocked script, offline), so the caller can fall back to opening YouTube.
 */
export function useYouTubePlayer(videoId: string) {
  const mount = useRef<HTMLDivElement>(null)
  const player = useRef<YTPlayer | null>(null)
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState(false)
  const [time, setTime] = useState(0)

  useEffect(() => {
    let active = true
    let timer = 0
    loadApi()
      .then((YT) => {
        if (!active || !mount.current) return
        // The API replaces this element with the iframe, so give it a throwaway child.
        const target = document.createElement('div')
        mount.current.replaceChildren(target)
        player.current = new YT.Player(target, {
          host: 'https://www.youtube-nocookie.com',
          videoId,
          playerVars: { rel: 0, playsinline: 1 },
          events: {
            onReady: () => {
              if (!active) return
              setReady(true)
              timer = window.setInterval(() => setTime(player.current?.getCurrentTime() ?? 0), 500)
            },
            onError: () => active && setFailed(true),
          },
        })
      })
      .catch(() => active && setFailed(true))
    return () => {
      active = false
      window.clearInterval(timer)
      player.current?.destroy()
      player.current = null
      setReady(false)
    }
  }, [videoId])

  const seek = useCallback(
    (seconds: number) => {
      if (!ready || !player.current) return false
      player.current.seekTo(seconds, true)
      player.current.playVideo()
      setTime(seconds)
      return true
    },
    [ready],
  )

  return { mount, ready, failed, time, seek }
}
