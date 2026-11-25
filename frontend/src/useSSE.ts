import { useEffect, useRef, useState } from 'react'

export interface OuijaEvent {
  type: string
  masked_number: string
  command: string
  question: string
  answer: string
  latency_ms: number
  tokens: number
  segments: number
  timestamp: string
}

export function useSSE(url: string) {
  const [events, setEvents] = useState<OuijaEvent[]>([])
  const [latestText, setLatestText] = useState<string>('')
  const esRef = useRef<EventSource | null>(null)

  useEffect(() => {
    const es = new EventSource(url)
    esRef.current = es

    es.onmessage = (e) => {
      try {
        const ev: OuijaEvent = JSON.parse(e.data)
        setEvents((prev) => [ev, ...prev].slice(0, 50))
        if (ev.answer) setLatestText(ev.answer)
      } catch {
        // ignore malformed
      }
    }

    es.onerror = () => {
      // Browser auto-reconnects; nothing to do
    }

    return () => {
      es.close()
    }
  }, [url])

  return { events, latestText }
}
