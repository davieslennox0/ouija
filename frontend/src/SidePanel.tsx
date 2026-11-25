import type { OuijaEvent } from './useSSE'

interface Props {
  events: OuijaEvent[]
}

export default function SidePanel({ events }: Props) {
  return (
    <div className="side-panel">
      <h2 className="panel-title">Séance Feed</h2>
      <div className="panel-table-wrap">
        <table className="panel-table">
          <thead>
            <tr>
              <th>Number</th>
              <th>Command</th>
              <th>Latency</th>
              <th>Tokens</th>
              <th>Segs</th>
              <th>Time</th>
            </tr>
          </thead>
          <tbody>
            {events.map((ev, i) => (
              <tr key={i} className="event-row">
                <td className="mono">{ev.masked_number}</td>
                <td>{ev.command}</td>
                <td>{ev.latency_ms != null ? `${ev.latency_ms}ms` : '—'}</td>
                <td>{ev.tokens || '—'}</td>
                <td>{ev.segments}</td>
                <td className="mono small">{new Date(ev.timestamp).toLocaleTimeString()}</td>
              </tr>
            ))}
            {events.length === 0 && (
              <tr>
                <td colSpan={6} className="empty">Waiting for spirits…</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
