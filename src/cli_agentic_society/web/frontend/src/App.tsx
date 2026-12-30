import { Suspense, useEffect, useState } from 'react'
import { Boxes, FlaskConical, FolderCog, Home, Network, Play, Wifi, WifiOff } from 'lucide-react'
import { useStore, startJobsPolling } from './store'
import { ErrorBoundary } from './components/ErrorBoundary'
import { MockBanner } from './components/MockBanner'
import SkillsPage from './pages/SkillsPage'
import ArchitecturesPage from './pages/ArchitecturesPage'
import WorkspacePage from './pages/WorkspacePage'
import { Snackbar } from './components/Snackbar'
import HomePage from './pages/HomePage'
import ExperimentsPage from './pages/ExperimentsPage'
import RunPage from './pages/RunPage'

type TabKey = 'home' | 'experiments' | 'run' | 'skills' | 'architectures' | 'workspace'

const TABS: { key: TabKey; label: string; icon: React.ReactNode }[] = [
  { key: 'home', label: 'Home', icon: <Home size={16} /> },
  { key: 'experiments', label: 'Experiments', icon: <FlaskConical size={16} /> },
  { key: 'run', label: 'Run', icon: <Play size={16} /> },
  { key: 'skills', label: 'Skills', icon: <Boxes size={16} /> },
  { key: 'architectures', label: 'Architectures', icon: <Network size={16} /> },
  { key: 'workspace', label: 'Workspace', icon: <FolderCog size={16} /> },
]

export default function App() {
  const [tab, setTab] = useState<TabKey>('home')
  const [openId, setOpenId] = useState<string | null>(null)
  const connected = useStore((s) => s.connected)
  const session = useStore((s) => s.session)
  const fetchSession = useStore((s) => s.fetchSession)

  useEffect(() => {
    void fetchSession()
    const interval = setInterval(fetchSession, 10000)
    const stopJobs = startJobsPolling()
    return () => {
      clearInterval(interval)
      stopJobs()
    }
  }, [fetchSession])

  // Alt+1..N switches tabs.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.altKey && e.key >= '1' && e.key <= String(TABS.length)) {
        e.preventDefault()
        setTab(TABS[parseInt(e.key, 10) - 1].key)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  return (
    <div className="min-h-screen bg-[#0f0f14] text-gray-200">
      <header className="border-b border-gray-800 bg-gray-900/80 backdrop-blur-xs sticky top-0 z-40">
        <div className="max-w-7xl mx-auto px-6 py-3 flex items-center justify-between">
          <h1 className="text-lg font-bold text-white">CLI Agentic Society</h1>
          <div className="flex items-center gap-4">
            {session && <span className="text-xs text-gray-500">v{session.version}</span>}
            <div className="flex items-center gap-1.5" title={connected ? 'Connected' : 'Disconnected'}>
              {connected ? (
                <Wifi size={14} className="text-emerald-400" />
              ) : (
                <WifiOff size={14} className="text-red-400" />
              )}
              <span className={`text-xs ${connected ? 'text-emerald-400' : 'text-red-400'}`}>
                {connected ? 'Live' : 'Offline'}
              </span>
            </div>
          </div>
        </div>
      </header>

      <MockBanner />

      <div className="border-b border-gray-800">
        <div className="max-w-7xl mx-auto px-6">
          <nav className="flex gap-1 py-2" role="tablist">
            {TABS.map((t, i) => (
              <button
                key={t.key}
                role="tab"
                aria-selected={tab === t.key}
                onClick={() => {
                  setOpenId(null)
                  setTab(t.key)
                }}
                title={`Alt+${i + 1}`}
                className={`px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200 flex items-center gap-2 ${
                  tab === t.key
                    ? 'bg-linear-to-r from-emerald-600 to-emerald-500 text-white shadow-lg shadow-emerald-500/20'
                    : 'text-gray-400 hover:text-white hover:bg-gray-800/50'
                }`}
              >
                {t.icon}
                {t.label}
              </button>
            ))}
          </nav>
        </div>
      </div>

      <main className="max-w-7xl mx-auto px-6 py-6">
        <ErrorBoundary>
          <Suspense fallback={<div className="text-gray-500 text-sm py-12 text-center">Loading...</div>}>
            {tab === 'home' ? (
              <HomePage />
            ) : tab === 'experiments' ? (
              <ExperimentsPage key={openId ?? 'list'} openId={openId} />
            ) : tab === 'run' ? (
              <RunPage
                onOpenExperiment={(id) => {
                  setOpenId(id)
                  setTab('experiments')
                }}
              />
            ) : tab === 'skills' ? (
              <SkillsPage />
            ) : tab === 'architectures' ? (
              <ArchitecturesPage />
            ) : (
              <WorkspacePage />
            )}
          </Suspense>
        </ErrorBoundary>
      </main>

      <Snackbar />
    </div>
  )
}
