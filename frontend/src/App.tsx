import { useEffect, useState } from 'react'
import './App.css'

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

type BackendStatus = 'checking' | 'online' | 'offline'

const STATUS_TEXT: Record<BackendStatus, string> = {
  checking: 'Checking backend…',
  online: 'Backend is online',
  offline: 'Backend is offline',
}

async function isBackendOnline(signal: AbortSignal): Promise<boolean> {
  try {
    const response = await fetch(`${API_URL}/health`, { signal })
    if (!response.ok) return false
    const body: { status?: string } = await response.json()
    return body.status === 'ok'
  } catch {
    return false
  }
}

function App() {
  const [status, setStatus] = useState<BackendStatus>('checking')

  useEffect(() => {
    const controller = new AbortController()

    isBackendOnline(controller.signal).then((online) => {
      if (!controller.signal.aborted) setStatus(online ? 'online' : 'offline')
    })

    return () => controller.abort()
  }, [])

  return (
    <main>
      <h1>Hinglish Voice Receptionist</h1>
      <p>An AI receptionist for clinics. Work in progress.</p>
      <p className={`status ${status}`} role="status">
        {STATUS_TEXT[status]}
      </p>
    </main>
  )
}

export default App
