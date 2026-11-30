import { useEffect, useState } from 'react'
import { Routes, Route, NavLink, Link, useLocation } from 'react-router-dom'
import { Activity, ArrowUpRight, ArrowRight, Bug, ChevronRight, CircleHelp, FlaskConical, GitPullRequest, History, Menu, Radio, RefreshCw, ScanLine, Sparkles, X } from 'lucide-react'
import clsx from 'clsx'
import { getConfiguration } from './api/client'
import BugAnalysisPage from './pages/BugAnalysis'
import HistoryPage from './pages/History'
import RepositoryDetailsPage from './pages/RepositoryDetails'
import EvaluationPage from './pages/Evaluation'
import ObservabilityPage from './pages/Observability'
import PRReviewPage from './pages/PRReview'

const navigation = [
  { to: '/', label: 'Bug analysis', icon: ScanLine },
  { to: '/pr-review', label: 'PR review', icon: GitPullRequest },
  { to: '/history', label: 'History', icon: History },
  { to: '/observability', label: 'Observability', icon: Activity },
  { to: '/evaluation', label: 'Evaluation', icon: FlaskConical },
]

export default function App() {
  const location = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  const [connection, setConnection] = useState<'loading' | 'connected' | 'offline'>('loading')
  const [model, setModel] = useState('')
  async function checkConnection() {
    setConnection('loading')
    try {
      const config = await getConfiguration()
      setModel(config.llm_model || '')
      setConnection('connected')
    } catch {
      setConnection('offline')
    }
  }
  useEffect(() => { void checkConnection() }, [])
  useEffect(() => {
    if (!menuOpen) return
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenuOpen(false) }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [menuOpen])
  const page = navigation.find(item => item.to === location.pathname)
  const pageLabel = page?.label || (location.pathname.startsWith('/repository/') ? 'Analysis details' : 'Workspace')

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">Skip to content</a>
      {menuOpen && <button className="navigation-scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
      <aside className={clsx('app-sidebar', menuOpen && 'is-open')} id="workspace-navigation">
        <Link to="/" className="workspace-brand" onClick={() => setMenuOpen(false)}>
          <span className="brand-mark"><Bug size={22} strokeWidth={1.8} /></span>
          <span>Bug Localizer<span className="brand-caption">AI ENGINEERING WORKSPACE</span></span>
        </Link>
        <div className="sidebar-workspace"><span className="workspace-avatar"><Sparkles size={16} /></span>
          <div><strong>Research workspace</strong><span>Repository-aware debugging</span></div>
        </div>
        <div className="navigation-label">WORKSPACE</div>
        <nav aria-label="Main navigation" className="sidebar-navigation">
          {navigation.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === '/'} onClick={() => setMenuOpen(false)}
              className={({ isActive }) => clsx('sidebar-link', isActive && 'is-active')}>
              <Icon size={19} strokeWidth={1.7} /><span>{label}</span><ChevronRight className="nav-chevron" size={15} />
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-note">
          <span className="sidebar-note-icon"><ScanLine size={20} /></span>
          <h3>Less searching.<br />More understanding.</h3>
          <p>Connect the report, the code, and the evidence in one investigation.</p>
          <Link to="/evaluation" onClick={() => setMenuOpen(false)}>Explore the research <ArrowUpRight size={14} /></Link>
        </div>
        <div className="sidebar-bottom">
          <span className="sidebar-bottom-icon"><CircleHelp size={17} /></span>
          <div><strong>Evidence, before assumptions.</strong><span>Review every proposed fix.</span></div>
        </div>
      </aside>
      <div className="workspace-shell">
        <header className="workspace-topbar">
          <div className="topbar-location">
            <button className="mobile-menu-button" aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}
              aria-expanded={menuOpen} aria-controls="workspace-navigation" onClick={() => setMenuOpen(value => !value)}>
              {menuOpen ? <X size={20} /> : <Menu size={20} />}
            </button>
            <span className="breadcrumb-root">Workspace</span><ChevronRight size={14} /><span>{pageLabel}</span>
          </div>
          <div className="topbar-actions">
            {model && <span className="model-name" title={'Configured model: ' + model}><Sparkles size={13} />{model}</span>}
            <span className="connection-state" data-state={connection}>
              <span className="status-dot" />{connection === 'connected' ? 'API connected' : connection === 'loading' ? 'Connecting' : 'API offline'}
            </span>
            <button className="icon-button" onClick={checkConnection} disabled={connection === 'loading'} aria-label="Check API connection">
              <RefreshCw size={15} className={connection === 'loading' ? 'animate-spin' : ''} />
            </button>
          </div>
        </header>
        <main className="workspace-page" id="main-content" tabIndex={-1}>
          <Routes>
            <Route path="/" element={<BugAnalysisPage />} />
            <Route path="/pr-review" element={<PRReviewPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/observability" element={<ObservabilityPage />} />
            <Route path="/evaluation" element={<EvaluationPage />} />
            <Route path="/repository/:analysisId" element={<RepositoryDetailsPage />} />
            <Route path="*" element={<div className="empty-state card"><Radio size={30} /><h1>Page not found</h1><p>Return to your workspace to start an investigation.</p><Link className="btn-primary" to="/">Go to analysis <ArrowRight size={16} /></Link></div>} />
          </Routes>
          <footer className="workspace-footer"><span><Bug size={13} /> AI Bug Localizer</span><span>Built around your repository. Grounded in evidence.</span></footer>
        </main>
      </div>
    </div>
  )
}
