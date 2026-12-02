import { useEffect, useRef, useState } from 'react'

// Board viewBox: 0 0 800 520. Layout verified for no glyph overlap
// (letters are spaced by equal ARC LENGTH, not equal angle, so the steep
// ends of each ellipse don't crowd). Letter fontSize 40 ≈ 19px at 380px wide.
type Glyph = { x: number; y: number; rot: number }

function arcLayout(
  letters: string, cx: number, cy: number, rx: number, ry: number,
  a0: number, a1: number,
): Record<string, Glyph> {
  const S = 400
  const pts: { x: number; y: number; a: number }[] = []
  for (let k = 0; k <= S; k++) {
    const a = ((a0 + ((a1 - a0) * k) / S) * Math.PI) / 180
    pts.push({ x: cx + rx * Math.cos(a), y: cy + ry * Math.sin(a), a })
  }
  const cum = [0]
  for (let k = 1; k <= S; k++) {
    cum.push(cum[k - 1] + Math.hypot(pts[k].x - pts[k - 1].x, pts[k].y - pts[k - 1].y))
  }
  const out: Record<string, Glyph> = {}
  const n = letters.length
  let k = 0
  for (let i = 0; i < n; i++) {
    const target = (cum[S] * i) / (n - 1)
    while (k < S && cum[k] < target) k++
    const p = pts[k]
    // Rotate each letter to follow the arc (tangent = normal angle + 90°)
    const rot = (Math.atan2(rx * Math.sin(p.a), ry * Math.cos(p.a)) * 180) / Math.PI + 90
    out[letters[i]] = { x: p.x, y: p.y, rot }
  }
  return out
}

const TOP = 'ABCDEFGHIJKLM'
const BOTTOM = 'NOPQRSTUVWXYZ'
const DIGITS = '1234567890'

const POSITIONS: Record<string, Glyph> = (() => {
  const pos: Record<string, Glyph> = {
    ...arcLayout(TOP, 400, 345, 340, 205, -162, -18),
    ...arcLayout(BOTTOM, 400, 345, 268, 140, -156, -24),
  }
  DIGITS.split('').forEach((d, i) => { pos[d] = { x: 175 + i * 50, y: 355, rot: 0 } })
  pos['YES'] = { x: 78, y: 58, rot: 0 }
  pos['NO'] = { x: 722, y: 58, rot: 0 }
  pos['GOODBYE'] = { x: 400, y: 428, rot: 0 }
  return pos
})()

// Planchette parks here — below GOODBYE (bottom ≈442), never covering a
// glyph. Planchette is ±33 units tall after scale(0.75) → spans 442..508.
const REST = { x: 400, y: 475 }

const QUESTION_LEAD_MS = 1800   // ghostly question fades in before spelling
const STEP_MS = 110             // per character
const QUESTION_LINGER_MS = 4000 // question stays (faint) after answer

interface BoardProps {
  text: string
  question?: string
  eventKey?: number   // changes on every SSE event so repeats re-animate
}

export default function Board({ text, question = '', eventKey = 0 }: BoardProps) {
  const [planchettePos, setPlanchettePos] = useState(REST)
  const [charIndex, setCharIndex] = useState(-1)
  const [spelling, setSpelling] = useState(false)
  const [ghost, setGhost] = useState<'hidden' | 'showing' | 'faint'>('hidden')
  const timers = useRef<ReturnType<typeof setTimeout>[]>([])
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)

  useEffect(() => {
    if (!text) return

    const clearAll = () => {
      timers.current.forEach(clearTimeout)
      timers.current = []
      if (intervalRef.current) clearInterval(intervalRef.current)
    }
    clearAll()

    setCharIndex(-1)
    setPlanchettePos(REST)
    setGhost(question ? 'showing' : 'hidden')

    const upper = text.toUpperCase()
    const startSpelling = () => {
      if (question) setGhost('faint')
      setSpelling(true)
      let idx = 0
      intervalRef.current = setInterval(() => {
        if (idx >= upper.length) {
          clearInterval(intervalRef.current!)
          setSpelling(false)
          timers.current.push(setTimeout(() => setPlanchettePos(POSITIONS['GOODBYE']), 1200))
          timers.current.push(setTimeout(() => setPlanchettePos(REST), 2600))
          timers.current.push(setTimeout(() => setGhost('hidden'), QUESTION_LINGER_MS))
          return
        }
        const p = POSITIONS[upper[idx]]
        if (p) setPlanchettePos(p)
        setCharIndex(idx)
        idx++
      }, STEP_MS)
    }
    timers.current.push(setTimeout(startSpelling, question ? QUESTION_LEAD_MS : 0))

    return clearAll
  }, [text, question, eventKey])

  const currentChar = spelling && charIndex >= 0 ? text[charIndex] : ''
  const activeKey = currentChar ? currentChar.toUpperCase() : ''
  const spelled = charIndex >= 0 && text ? text.slice(0, charIndex + 1) : ''

  const glyph = (ch: string, fontSize: number) => {
    const p = POSITIONS[ch]
    const active = ch === activeKey
    return (
      <text
        key={ch}
        x={p.x}
        y={p.y}
        transform={p.rot ? `rotate(${p.rot.toFixed(1)} ${p.x.toFixed(1)} ${p.y.toFixed(1)})` : undefined}
        textAnchor="middle"
        dominantBaseline="central"
        className={active ? 'glyph glyph-active' : 'glyph'}
        fontSize={fontSize}
      >
        {ch}
      </text>
    )
  }

  return (
    <div className="board-wrapper">
      <div className="board-stage">
        <svg
          viewBox="0 0 800 520"
          xmlns="http://www.w3.org/2000/svg"
          className="board-svg"
          role="img"
          aria-label="Ouija board"
        >
          {/* Board background */}
          <rect x="0" y="0" width="800" height="520" rx="24" fill="#1a1208" />
          <rect x="8" y="8" width="784" height="504" rx="20" fill="none" stroke="#8b6914" strokeWidth="2" />

          {/* Title — sits above the apex of the top arc (G at y≈140) */}
          <text x="400" y="40" textAnchor="middle" dominantBaseline="central"
                className="glyph" fontSize="30" letterSpacing="10">OUIJA</text>

          {/* YES / NO in the top corners, clear of the arcs */}
          <text x={POSITIONS.YES.x} y={POSITIONS.YES.y} textAnchor="middle" dominantBaseline="central"
                className="glyph" fontSize="32">YES</text>
          <text x={POSITIONS.NO.x} y={POSITIONS.NO.y} textAnchor="middle" dominantBaseline="central"
                className="glyph" fontSize="32">NO</text>

          {TOP.split('').map((ch) => glyph(ch, 40))}
          {BOTTOM.split('').map((ch) => glyph(ch, 38))}
          {DIGITS.split('').map((ch) => glyph(ch, 28))}

          <text x={POSITIONS.GOODBYE.x} y={POSITIONS.GOODBYE.y} textAnchor="middle" dominantBaseline="central"
                className="glyph" fontSize="28" letterSpacing="6">GOODBYE</text>

          {/* Planchette — hollow window so the letter beneath stays readable */}
          <g
            className="planchette"
            style={{ transform: `translate(${planchettePos.x}px, ${planchettePos.y}px) scale(0.75)` }}
          >
            <path
              d="M0,-44 C26,-44 40,-18 40,6 C40,30 18,44 0,44 C-18,44 -40,30 -40,6 C-40,-18 -26,-44 0,-44 Z"
              fill="rgba(240,192,96,0.10)"
              stroke="#f0c060"
              strokeWidth="2.5"
            />
            <circle r="24" fill="none" stroke="#f0c060" strokeWidth="2" />
          </g>
        </svg>

        {/* Incoming question: ghostly text that fades in before the answer */}
        <div className={`ghost-question ghost-${ghost}`} aria-live="polite">
          {question}
        </div>
      </div>

      {/* Current character + answer as it is spelled */}
      <div className="current-char">{currentChar}</div>
      <div className="answer-text">{spelled}</div>
    </div>
  )
}
