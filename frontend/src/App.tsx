import Board from './Board'
import SidePanel from './SidePanel'
import { useSSE } from './useSSE'
import './App.css'

export default function App() {
  const { events, latestText } = useSSE('/events')

  return (
    <div className="app">
      <Board text={latestText} />
      <SidePanel events={events} />
    </div>
  )
}
