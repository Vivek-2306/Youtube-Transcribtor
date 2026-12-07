import { useEffect, useId, useState } from 'react'

export default function Diagram({ code }: { code: string }) {
  const id = 'd' + useId().replace(/[^a-zA-Z0-9]/g, '')
  const [svg, setSvg] = useState('')

  useEffect(() => {
    let active = true
    // Loaded on demand: Mermaid is large.
    import('mermaid')
      .then(async ({ default: mermaid }) => {
        const dark = window.matchMedia('(prefers-color-scheme: dark)').matches
        mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: dark ? 'dark' : 'neutral' })
        const result = await mermaid.render(id, code)
        if (active) setSvg(result.svg)
      })
      .catch(() => {
        document.getElementById('d' + id)?.remove()
        if (active) setSvg('')
      })
    return () => {
      active = false
    }
  }, [code, id])

  if (!svg) return null
  // Mermaid's strict mode sanitizes the SVG it returns.
  return <div className="mt-3 flex justify-center overflow-x-auto" dangerouslySetInnerHTML={{ __html: svg }} />
}
