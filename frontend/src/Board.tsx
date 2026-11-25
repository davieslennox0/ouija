import { useEffect, useRef, useState } from 'react'

// Pre-computed positions for each character on the classic Ouija board SVG
// Board viewBox: 0 0 800 480
const POSITIONS: Record<string, { x: number; y: number }> = (() => {
  const pos: Record<string, { x: number; y: number }> = {}

  // Top arc: A–M (13 letters), centred around y=120
  const topLetters = 'ABCDEFGHIJKLM'
  const topCx = 400, topRx = 310, topRy = 85
  for (let i = 0; i < topLetters.length; i++) {
    const angle = Math.PI + (Math.PI / (topLetters.length - 1)) * i
    pos[topLetters[i]] = {
      x: topCx + topRx * Math.cos(angle),
      y: 150 + topRy * Math.sin(angle),
    }
  }

  // Bottom arc: N–Z (13 letters), centred around y=230
  const botLetters = 'NOPQRSTUVWXYZ'
  const botCx = 400, botRx = 310, botRy = 85
  for (let i = 0; i < botLetters.length; i++) {
    const angle = Math.PI + (Math.PI / (botLetters.length - 1)) * i
    pos[botLetters[i]] = {
      x: botCx + botRx * Math.cos(angle),
      y: 255 + botRy * Math.sin(angle),
    }
  }

  // Digits: 0–9 in a row
  for (let d = 0; d < 10; d++) {
    pos[String(d)] = { x: 115 + d * 58, y: 340 }
  }

  // Special positions
  pos['YES'] = { x: 130, y: 95 }
  pos['NO'] = { x: 670, y: 95 }
  pos['GOODBYE'] = { x: 400, y: 430 }

  return pos
})()

interface BoardProps {
  text: string
}

export default function Board({ text }: BoardProps) {
  const [planchettePos, setPlanchettePos] = useState({ x: 400, y: 430 })
  const [charIndex, setCharIndex] = useState(-1)
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    if (!text) return

    // Clear any running animation
    if (intervalRef.current) clearInterval(intervalRef.current)
    if (timeoutRef.current) clearTimeout(timeoutRef.current)

    const upper = text.toUpperCase()
    let idx = 0

    intervalRef.current = setInterval(() => {
      if (idx >= upper.length) {
        clearInterval(intervalRef.current!)
        timeoutRef.current = setTimeout(() => {
          setPlanchettePos(POSITIONS['GOODBYE'])
        }, 2000)
        return
      }
      const ch = upper[idx]
      const p = POSITIONS[ch]
      if (p) setPlanchettePos(p)
      setCharIndex(idx)
      idx++
    }, 80)

    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current)
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
    }
  }, [text])

  const currentChar = charIndex >= 0 ? text[charIndex] : ''

  return (
    <div className="board-wrapper">
      <svg
        viewBox="0 0 800 480"
        xmlns="http://www.w3.org/2000/svg"
        className="board-svg"
      >
        {/* Board background */}
        <rect x="0" y="0" width="800" height="480" rx="24" fill="#1a1208" />
        <rect x="8" y="8" width="784" height="464" rx="20" fill="none" stroke="#8b6914" strokeWidth="2" />

        {/* Title */}
        <text x="400" y="52" textAnchor="middle" fill="#c8a84b" fontSize="28" fontFamily="serif" letterSpacing="8">
          OUIJA
        </text>

        {/* YES / NO */}
        <text x="130" y="95" textAnchor="middle" fill="#c8a84b" fontSize="22" fontFamily="serif">YES</text>
        <text x="670" y="95" textAnchor="middle" fill="#c8a84b" fontSize="22" fontFamily="serif">NO</text>

        {/* Top arc letters A–M */}
        {'ABCDEFGHIJKLM'.split('').map((ch) => (
          <text
            key={ch}
            x={POSITIONS[ch].x}
            y={POSITIONS[ch].y}
            textAnchor="middle"
            dominantBaseline="middle"
            fill="#c8a84b"
            fontSize="18"
            fontFamily="serif"
          >
            {ch}
          </text>
        ))}

        {/* Bottom arc letters N–Z */}
        {'NOPQRSTUVWXYZ'.split('').map((ch) => (
          <text
            key={ch}
            x={POSITIONS[ch].x}
            y={POSITIONS[ch].y}
            textAnchor="middle"
            dominantBaseline="middle"
            fill="#c8a84b"
            fontSize="18"
            fontFamily="serif"
          >
            {ch}
          </text>
        ))}

        {/* Digits 0–9 */}
        {'0123456789'.split('').map((ch) => (
          <text
            key={ch}
            x={POSITIONS[ch].x}
            y={POSITIONS[ch].y}
            textAnchor="middle"
            dominantBaseline="middle"
            fill="#c8a84b"
            fontSize="16"
            fontFamily="serif"
          >
            {ch}
          </text>
        ))}

        {/* GOODBYE */}
        <text x="400" y="430" textAnchor="middle" fill="#c8a84b" fontSize="18" fontFamily="serif" letterSpacing="4">
          GOODBYE
        </text>

        {/* Planchette */}
        <ellipse
          cx={planchettePos.x}
          cy={planchettePos.y}
          rx="28"
          ry="20"
          fill="none"
          stroke="#f0c060"
          strokeWidth="2.5"
          style={{ transition: 'cx 0.08s ease, cy 0.08s ease', filter: 'drop-shadow(0 0 8px #f0c060)' }}
        />
        <circle
          cx={planchettePos.x}
          cy={planchettePos.y}
          r="6"
          fill="#f0c060"
          style={{ transition: 'cx 0.08s ease, cy 0.08s ease', filter: 'drop-shadow(0 0 6px #f0c060)' }}
        />
      </svg>

      {/* Current character display */}
      <div className="current-char">{currentChar}</div>
      <div className="answer-text">{text}</div>
    </div>
  )
}
