import Board from './Board'
import SidePanel from './SidePanel'
import { useSSE } from './useSSE'
import './App.css'

export default function App() {
  const { events, latestText, latestQuestion, eventKey } = useSSE('/events')

  return (
    <div className="app">
      <Board text={latestText} question={latestQuestion} eventKey={eventKey} />
      <SidePanel events={events} />
    </div>
  )
}
