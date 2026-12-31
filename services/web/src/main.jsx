import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { apiJson, clearSession, currentRoleLabel, currentToken, saveSession } from './api.js'
import { AboutView } from './AboutView.jsx'
import { UserMenu } from './UserMenu.jsx'
import { Dashboard } from './Dashboard.jsx'
import { InvestBoard } from './InvestBoard.jsx'
import { LiteBoard } from './LiteBoard.jsx'
import { ResearchSpace } from './ResearchSpace.jsx'
import { ModelLibrary } from './ModelLibrary.jsx'
import { CrossResearch } from './CrossResearch.jsx'
import { Heatmap } from './Heatmap.jsx'
import { IngestView } from './Ingest.jsx'
import { GyzqBoard } from './GyzqBoard.jsx'
import { PrepareView } from './PrepareView.jsx'
import { OpsRunLogsView } from './OpsRunLogsView.jsx'
import { NewsDesk } from './unstruct/NewsDesk.jsx'
import { BrowserView } from './browser/BrowserView.jsx'
import { IamGrantsView, IamRolesView, IamUsersView } from './IamView.jsx'
import { LlmConfigView } from './llm/LlmConfigView.jsx'
import { DemoVideoView } from './video/DemoVideoView.jsx'
import './theme.css'

function groupSide(menus) {
  const groups = []
  for (const item of menus) {
    if (item.placement !== 'side') continue
    let group = groups.find((entry) => entry.id === item.group_code)
    if (!group) {
      group = { id: item.group_code, name: item.group_name, items: [] }
      groups.push(group)
    }
    group.items.push(item)
  }
  return groups
}

function Login({ onIn }) {
  const [username, setUsername] = useState('analyst')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState('')

  async function submit(e) {
    e.preventDefault()
    setErr('')
    try {
      const body = await apiJson('/feat/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
      saveSession(body.access_token, body.role_label || '')
      onIn(body)
    } catch (ex) {
      setErr(ex.body?.detail || ex.message || '登录失败')
    }
  }

  return (
    <div className="gate">
      <section className="gate-side">
        <div>
          <div className="brand-mark-text">上科大 & 国元证券</div>
          <h1>金融市场状态识别与智能投研平台</h1>
          <p className="en">服务投资分析与研究人员，识别市场状态并给出方向研判与可追溯证据链</p>
          <div className="stripes" aria-hidden="true"><i /><i /><i /><i /></div>
        </div>
        <div className="gate-side-foot" aria-label="赛事与参赛队伍">
          <p className="gate-side-foot-line">上海科技大学第一届金融科技竞赛</p>
          <p className="gate-side-foot-line">
            参赛小组：<span className="gate-side-team-name">桂花糕</span>
          </p>
          <p className="gate-side-foot-line">队长：信院 Simon</p>
        </div>
      </section>
      <section className="gate-main">
        <form className="login" onSubmit={submit}>
          <h2>登录</h2>
          <p className="muted">使用已分配的账号。登录后能看到的功能，由系统管理员在「权限管理」中勾选。</p>
          <label>账号<input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
          <label>口令<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
          {err && <div className="warn">{String(err)}</div>}
          <button className="btn" type="submit">进入工作台</button>
        </form>
      </section>
    </div>
  )
}

const NAV_COLLAPSED_KEY = 'regime-nav-collapsed'

function App() {
  const [authed, setAuthed] = useState(() => Boolean(currentToken()))
  const [label, setLabel] = useState(currentRoleLabel)
  const [menus, setMenus] = useState([])
  const [menusReady, setMenusReady] = useState(false)
  const [menuErr, setMenuErr] = useState('')
  const [view, setView] = useState('')
  const [returnView, setReturnView] = useState('')
  const [ingestSection, setIngestSection] = useState('overview')
  const [navCollapsed, setNavCollapsed] = useState(() => {
    try { return localStorage.getItem(NAV_COLLAPSED_KEY) === '1' } catch { return false }
  })
  const [marketTradeDate, setMarketTradeDate] = useState('')

  async function refreshMenus() {
    try {
      const body = await apiJson('/feat/api/v1/auth/menus')
      setMenus(body.menus || [])
      setLabel(body.role_label || '')
      if (body.role_label) saveSession(currentToken(), body.role_label)
      setMenuErr('')
    } catch (ex) {
      if (!currentToken()) {
        setAuthed(false)
        setMenus([])
        return
      }
      setMenuErr(ex.body?.detail || ex.message || '权限读取失败')
    } finally {
      setMenusReady(true)
    }
  }

  useEffect(() => {
    if (!authed) return undefined
    refreshMenus()
    return undefined
  }, [authed])

  useEffect(() => {
    if (!authed) return undefined
    const onFocus = () => { refreshMenus() }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [authed])

  useEffect(() => {
    const lost = () => {
      setAuthed(false)
      setMenus([])
      setMenusReady(false)
      setLabel('')
    }
    window.addEventListener('regime-auth-lost', lost)
    return () => window.removeEventListener('regime-auth-lost', lost)
  }, [])

  useEffect(() => {
    try { localStorage.setItem(NAV_COLLAPSED_KEY, navCollapsed ? '1' : '0') } catch { /* ignore */ }
  }, [navCollapsed])

  const groups = groupSide(menus)
  const sideIds = groups.flatMap((group) => group.items.map((item) => item.menu_code))
  const sideKey = sideIds.join('|')

  useEffect(() => {
    if (!menusReady || !authed) return
    if (view === 'about') return
    if (sideIds.includes(view)) return
    setView(sideIds[0] || '')
  }, [menusReady, authed, view, sideKey])

  function enter(body) {
    setLabel(body.role_label || '')
    setMenus(body.menus || [])
    setMenuErr('')
    setMenusReady(true)
    setView('')
    setAuthed(true)
  }

  function openAbout() {
    setReturnView(view === 'about' ? returnView : view)
    setView('about')
  }

  function closeAbout() {
    setView(returnView || sideIds[0] || '')
  }

  function logout() {
    clearSession()
    setAuthed(false)
    setMenus([])
    setMenusReady(false)
    setLabel('')
    setMarketTradeDate('')
  }

  if (!authed) return <Login onIn={enter} />
  if (!menusReady) return <p className="muted iam-loading">正在读取已授权功能</p>

  const allowed = new Set(sideIds)
  const show = (id) => view === id && allowed.has(id)
  const canIngest = menus.some((item) => item.menu_code === 'ingest')
  const showApiFooter = menus.some((item) => item.menu_code === 'api-docs') && view !== 'about'
  const ingestWide = view === 'ingest' || view === 'prepare' || view === 'news' || view === 'browser'
  const liteView = view === 'lite'
  const aboutView = view === 'about'

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">研</div>
          <div>
            <h1>金融市场状态识别与智能投研平台</h1>
            <p>状态、方向与证据链 · 投资分析人员与研究人员</p>
          </div>
        </div>
        <div className="top-actions">
          {marketTradeDate ? <span className="topbar-day">交易日 {marketTradeDate}</span> : null}
          <UserMenu
            roleLabel={label || '未分配角色'}
            onAbout={openAbout}
            onLogout={logout}
          />
        </div>
      </header>
      <div className={`workspace${navCollapsed ? ' nav-collapsed' : ''}`}>
        <nav className="side" aria-label="功能菜单">
          <button
            type="button"
            className="side-toggle"
            onClick={() => setNavCollapsed((c) => !c)}
            title={navCollapsed ? '展开菜单' : '收起菜单'}
            aria-expanded={!navCollapsed}
          >
            <span className="side-toggle-icon" aria-hidden="true">{navCollapsed ? '»' : '«'}</span>
            <span className="side-toggle-text">{navCollapsed ? '展开' : '收起菜单'}</span>
          </button>
          {groups.map((group) => (
            <div className="nav-group" key={group.id}>
              <div className="nav-label">{group.name}</div>
              {group.items.map((item) => (
                <button
                  key={item.menu_code}
                  type="button"
                  className={view === item.menu_code ? 'active' : ''}
                  onClick={() => {
                    if (item.menu_code === 'ingest') setIngestSection('overview')
                    setView(item.menu_code)
                  }}
                  title={item.label}
                >
                  <span className="nav-full">{item.label}</span>
                  <span className="nav-short">{item.short_label || item.label.slice(0, 2)}</span>
                </button>
              ))}
            </div>
          ))}
        </nav>
        <main
          className={`content${ingestWide ? ' content-wide' : ''}${aboutView ? ' content-about' : ''}${liteView ? ' content-lite' : ''}`}
        >
          {menuErr && <div className="warn">{menuErr}</div>}
          {view === 'about' && <AboutView onBack={closeAbout} />}
          {!aboutView && sideIds.length === 0 && (
            <p className="muted">当前账号没有已授权的功能，请联系系统管理员。</p>
          )}
          {show('dashboard') && <Dashboard onMarketTradeDate={setMarketTradeDate} />}
          {show('lite') && <LiteBoard />}
          {/* 2026-12-31：升级板并入投资看板；旧菜单键 invest-plus 兼容渲染合并页 */}
          {(show('invest') || show('invest-plus')) && <InvestBoard />}
          {show('heatmap') && <Heatmap />}
          {show('news') && <NewsDesk />}
          {show('browser') && <BrowserView />}
          {show('gyzq-board') && (
            <GyzqBoard
              onOpenIngest={canIngest ? () => {
                setIngestSection('gyzq')
                setView('ingest')
              } : null}
            />
          )}
          {show('research-models') && <ModelLibrary />}
          {show('research-cross') && <CrossResearch />}
          {show(view) && view.startsWith('research-') && view !== 'research-models' && view !== 'research-cross' && (
            <ResearchSpace assetId={view.slice('research-'.length)} />
          )}
          {show('prepare') && <PrepareView />}
          {show('ingest') && <IngestView initialSection={ingestSection} />}
          {show('run-logs') && <OpsRunLogsView />}
          {show('iam-roles') && <IamRolesView />}
          {show('iam-users') && <IamUsersView />}
          {show('iam') && <IamGrantsView />}
          {show('llm-config') && <LlmConfigView />}
          {show('demo-video') && <DemoVideoView />}
        </main>
      </div>
      <footer className="docs">
        {showApiFooter && (
          <>
            <a href="http://127.0.0.1:8001/docs" target="_blank" rel="noreferrer">数据服务</a>
            <a href="http://127.0.0.1:8002/docs" target="_blank" rel="noreferrer">特征服务</a>
            <a href="http://127.0.0.1:8003/docs" target="_blank" rel="noreferrer">预警服务</a>
            <a href="http://127.0.0.1:8004/docs" target="_blank" rel="noreferrer">合规服务</a>
            <a href="/feat/graphql" target="_blank" rel="noreferrer">GraphQL 查询页</a>
          </>
        )}
        <button type="button" className="docs-link-btn" onClick={openAbout}>关于 · 技术栈</button>
        {showApiFooter && (
          <span className="muted">OpenAPI 请求头需 Bearer 令牌。</span>
        )}
      </footer>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
