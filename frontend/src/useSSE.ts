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
  const [latestQuestion, setLatestQuestion] = useState<string>('')
  // Bumped on every event so identical consecutive answers still re-animate
  const [eventKey, setEventKey] = useState(0)
  const esRef = useRef<EventSource | null>(null)

  useEffect(() => {
    const es = new EventSource(url)
    esRef.current = es

    es.onmessage = (e) => {
      try {
        const ev: OuijaEvent = JSON.parse(e.data)
        setEvents((prev) => [ev, ...prev].slice(0, 50))
        if (ev.answer) {
          setLatestText(ev.answer)
          setLatestQuestion(ev.question || '')
          setEventKey((k) => k + 1)
        }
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

  return { events, latestText, latestQuestion, eventKey }
}
