import React, { useEffect, useState } from 'react'
import { apiJson } from '../api.js'

const EMPTY_FORM = {
  base_url: '',
  model: '',
  api_key: '',
  temperature: 0.3,
  max_tokens: 3000,
}

const NAME_MAX = 30

function formFromProfile(p) {
  return {
    base_url: p?.base_url || '',
    model: p?.model || '',
    api_key: '',
    temperature: p?.temperature ?? 0.3,
    max_tokens: p?.max_tokens ?? 3000,
  }
}

function fieldErrors(form, requireKey) {
  const errs = {}
  const url = form.base_url.trim()
  if (!url) errs.base_url = '请填写 API 地址（base_url）'
  else if (!/^https?:\/\//i.test(url)) errs.base_url = '需以 http:// 或 https:// 开头'
  if (!form.model.trim()) errs.model = '请填写模型名'
  if (requireKey && !form.api_key.trim()) errs.api_key = '该方案尚未配置 KEY，请填写后再测试'
  const mt = Number(form.max_tokens)
  if (!Number.isFinite(mt) || mt < 500 || mt > 8000) errs.max_tokens = '需在 500 ~ 8000 之间'
  return errs
}

function parseLastTest(raw) {
  if (!raw) return null
  return {
    ok: / OK$/.test(raw),
    time: raw.replace(/ (OK|FAIL)$/, '').replace('T', ' '),
  }
}

function profileNameError(name, profiles) {
  const n = name.trim()
  if (!n) return '请填写方案名称'
  if (n.length > NAME_MAX) return `名称不超过 ${NAME_MAX} 个字符`
  if (profiles.some((p) => p.name === n)) return '已存在同名方案'
  return ''
}

export function LlmConfigView() {
  const [form, setForm] = useState(EMPTY_FORM)
  const [baseline, setBaseline] = useState(EMPTY_FORM)
  const [profiles, setProfiles] = useState([])
  const [activeName, setActiveName] = useState('')
  const [currentName, setCurrentName] = useState('')
  const [masked, setMasked] = useState(null)
  const [fieldErr, setFieldErr] = useState({})
  const [state, setState] = useState('')
  const [err, setErr] = useState('')
  const [testResult, setTestResult] = useState(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [clearing, setClearing] = useState(false)
  const [showKey, setShowKey] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const [savingAs, setSavingAs] = useState(false)
  const [newName, setNewName] = useState('')
  const [nameErr, setNameErr] = useState('')
  const [pendingSwitch, setPendingSwitch] = useState('')
  const [deletingProfile, setDeletingProfile] = useState('')

  function applyView(cfg, preferred) {
    const list = cfg.profiles || []
    setProfiles(list)
    setActiveName(cfg.active || '')
    const name = preferred && list.some((p) => p.name === preferred)
      ? preferred
      : (list.some((p) => p.name === cfg.active) ? cfg.active : '')
    setCurrentName(name)
    const p = name ? list.find((x) => x.name === name) : null
    const next = formFromProfile(p)
    setForm(next)
    setBaseline(next)
    setMasked(p)
    setFieldErr({})
  }

  function refreshMeta(cfg) {
    setProfiles(cfg.profiles || [])
    setActiveName(cfg.active || '')
  }

  function applyProfile(name) {
    const p = profiles.find((x) => x.name === name) || null
    setCurrentName(name)
    const next = formFromProfile(p)
    setForm(next)
    setBaseline(next)
    setMasked(p)
    setFieldErr({})
    setTestResult(null)
    setState('')
    setErr('')
  }

  async function load(preferred) {
    setErr('')
    setLoading(true)
    try {
      const cfg = await apiJson('/dvapi/config')
      applyView(cfg, preferred)
    } catch (e) {
      setErr(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load(currentName) }, [reloadKey])

  const dirty = !!(
    form.base_url.trim() !== baseline.base_url.trim() ||
    form.model.trim() !== baseline.model.trim() ||
    form.api_key.trim() !== '' ||
    form.temperature !== baseline.temperature ||
    Number(form.max_tokens) !== Number(baseline.max_tokens)
  )
  const sortedProfiles = [...profiles].sort(
    (a, b) => (b.updated_at || '').localeCompare(a.updated_at || ''),
  )

  function set(key, value) {
    setForm((f) => ({ ...f, [key]: value }))
    setFieldErr((fe) => (fe[key] ? { ...fe, [key]: '' } : fe))
    setState('')
    setErr('')
  }

  function blurUrl() {
    const url = form.base_url.trim()
    const stripped = url.replace(/\/chat\/completions\/?$/i, '')
    if (stripped !== url && /^https?:\/\//i.test(stripped)) {
      setForm((f) => ({ ...f, base_url: stripped }))
      setState('已自动去掉地址末尾的 /chat/completions 后缀')
    }
  }

  function payload() {
    return {
      base_url: form.base_url.trim(),
      model: form.model.trim(),
      api_key: form.api_key.trim(),
      temperature: form.temperature,
      max_tokens: Number(form.max_tokens),
    }
  }

  async function saveToProfile(name) {
    const errs = fieldErrors(form, false)
    if (Object.keys(errs).length) {
      setFieldErr(errs)
      setState('')
      return false
    }
    setErr('')
    setBusy(true)
    setState('保存中…')
    try {
      const cfg = await apiJson('/dvapi/config', {
        method: 'PUT',
        body: JSON.stringify({ profile: name, ...payload() }),
      })
      applyView(cfg, name)
      setTestResult(null)
      setState(`已保存到方案「${name}」`)
      return true
    } catch (e) {
      setErr(e.message)
      setState('')
      return false
    } finally {
      setBusy(false)
    }
  }

  function save() {
    if (!dirty) return
    if (!currentName) {
      setNewName('')
      setNameErr('')
      setSavingAs(true)
      return
    }
    return saveToProfile(currentName)
  }

  function openSaveAs() {
    setNewName('')
    setNameErr('')
    setSavingAs(true)
  }

  async function confirmSaveAs(e) {
    e.preventDefault()
    const ne = profileNameError(newName, profiles)
    if (ne) {
      setNameErr(ne)
      return
    }
    const errs = fieldErrors(form, false)
    if (Object.keys(errs).length) {
      setFieldErr(errs)
      setSavingAs(false)
      return
    }
    const ok = await saveToProfile(newName.trim())
    if (ok) {
      setSavingAs(false)
      setNewName('')
    }
  }

  async function activate() {
    if (!currentName || currentName === activeName) return
    setErr('')
    setBusy(true)
    setState('切换中…')
    try {
      const cfg = await apiJson('/dvapi/config/activate', {
        method: 'POST',
        body: JSON.stringify({ profile: currentName }),
      })
      refreshMeta(cfg)
      setState(`已切换为使用「${currentName}」`)
    } catch (e) {
      setErr(e.message)
      setState('')
    } finally {
      setBusy(false)
    }
  }

  async function deleteProfile() {
    const name = deletingProfile
    if (!name) return
    setErr('')
    setBusy(true)
    setState('删除中…')
    try {
      const cfg = await apiJson('/dvapi/config/profiles/delete', {
        method: 'POST',
        body: JSON.stringify({ profile: name }),
      })
      const next = currentName === name ? (cfg.active || '') : currentName
      applyView(cfg, next)
      setDeletingProfile('')
      setState(`已删除方案「${name}」`)
    } catch (e) {
      setErr(e.message)
      setState('')
    } finally {
      setBusy(false)
    }
  }

  async function test() {
    if (!currentName) {
      setErr('请先将当前配置保存为方案，再测试连通')
      return
    }
    const errs = fieldErrors(form, !masked?.configured)
    if (Object.keys(errs).length) {
      setFieldErr(errs)
      setState('')
      return
    }
    setErr('')
    setBusy(true)
    setTestResult(null)
    try {
      if (dirty) {
        setState('检测到未保存修改，已自动保存，正在测试…')
        const cfg = await apiJson('/dvapi/config', {
          method: 'PUT',
          body: JSON.stringify({ profile: currentName, ...payload() }),
        })
        applyView(cfg, currentName)
      } else {
        setState('测试中…')
      }
      const res = await apiJson('/dvapi/config/test', {
        method: 'POST',
        body: JSON.stringify({ profile: currentName }),
      })
      setTestResult(res)
      setState('')
      const cfg = await apiJson('/dvapi/config')
      refreshMeta(cfg)
      setMasked((cfg.profiles || []).find((x) => x.name === currentName) || null)
    } catch (e) {
      setErr(e.message)
      setState('')
    } finally {
      setBusy(false)
    }
  }

  async function clearKey() {
    if (!currentName) return
    setErr('')
    setBusy(true)
    setState('清除中…')
    try {
      const cfg = await apiJson('/dvapi/config/clear', {
        method: 'POST',
        body: JSON.stringify({ profile: currentName }),
      })
      applyView(cfg, currentName)
      setTestResult(null)
      setState(`已清除方案「${currentName}」的密钥`)
    } catch (e) {
      setErr(e.message)
      setState('')
    } finally {
      setBusy(false)
      setClearing(false)
    }
  }

  function onSelect(name) {
    if (name === currentName) return
    if (dirty) {
      setPendingSwitch(name)
    } else {
      applyProfile(name)
    }
  }

  const lastTest = parseLastTest(masked?.last_test)

  return (
    <div className="prepare">
      <header className="ingest-page-head">
        <h1 className="ingest-title">LLM 配置</h1>
      </header>
      <p className="prepare-lead">
        配置外部 OpenAI 兼容 API，用于应用更新后自动改写演示视频解说词。支持保存多个配置方案并一键切换当前使用的接入；密钥加密存储于宿主机，页面仅显示后四位。
      </p>

      <section className="card prepare-card">
        <div className="prepare-card-head">
          <div className="llm-title-row">
            <h2>接入参数</h2>
            {masked && (
              masked.configured
                ? <span className="dv-tag ok">KEY 已配置 ····{masked.key_tail}</span>
                : <span className="dv-tag fail">KEY 未配置</span>
            )}
            {masked?.updated_at && (
              <span className="prepare-note">更新于 {masked.updated_at.replace('T', ' ')}</span>
            )}
          </div>
          <div className="action-bar">
            <button type="button" className="btn" onClick={save} disabled={busy || loading || !dirty}>保存配置</button>
            <button type="button" className="btn" onClick={test} disabled={busy || loading}>测试连通</button>
            <button
              type="button"
              className="btn secondary"
              onClick={() => setClearing(true)}
              disabled={busy || loading || !masked?.configured}
            >清除密钥</button>
            {state
              ? <span className="prepare-msg">{state}</span>
              : dirty && !loading && <span className="llm-dirty">● 有未保存修改</span>}
          </div>
        </div>

        {loading && <p className="prepare-msg">读取配置中…</p>}
        <form className="llm-form" onSubmit={(e) => { e.preventDefault(); save() }}>
          <div className="llm-field">
            <span>配置方案{profiles.length ? `（已保存 ${profiles.length} 个）` : ''}</span>
            <div className="llm-profile-row">
              <select
                value={currentName}
                onChange={(e) => onSelect(e.target.value)}
                disabled={busy || loading || !profiles.length}
              >
                {profiles.length
                  ? sortedProfiles.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name}{p.name === activeName ? ' · 使用中' : ''}
                    </option>
                  ))
                  : <option value="">尚无保存的方案</option>}
              </select>
              <button
                type="button"
                className="btn secondary"
                onClick={activate}
                disabled={busy || loading || !currentName || currentName === activeName || dirty}
                title={dirty ? '有未保存修改，请先保存再切换' : '将当前方案设为文案改写所用的配置'}
              >设为当前使用</button>
              <button type="button" className="btn secondary" onClick={openSaveAs} disabled={busy || loading}>另存为新方案</button>
              <button
                type="button"
                className="btn ghost-inline"
                onClick={() => setDeletingProfile(currentName)}
                disabled={busy || loading || !currentName || currentName === activeName}
                title={currentName === activeName ? '使用中的方案不能删除，请先切换' : '删除该方案及其密钥'}
              >删除方案</button>
            </div>
          </div>
          <div className="llm-active-note prepare-note">
            当前使用：{activeName ? <b>「{activeName}」</b> : '未设置'}
            {currentName && currentName !== activeName && <>（正在编辑「{currentName}」，未被使用）</>}
            {!profiles.length && '——首次使用请填写下方参数并保存为方案'}
          </div>
          <hr className="llm-divider" />
          <label className="llm-field">
            <span>API 地址（base_url）</span>
            <input
              type="text"
              value={form.base_url}
              placeholder="https://api.example.com/v1"
              onChange={(e) => set('base_url', e.target.value)}
              onBlur={blurUrl}
              autoComplete="off"
            />
            {fieldErr.base_url && <span className="llm-field-err">{fieldErr.base_url}</span>}
          </label>
          <label className="llm-field">
            <span>模型名</span>
            <input
              type="text"
              value={form.model}
              placeholder="deepseek-chat"
              onChange={(e) => set('model', e.target.value)}
              autoComplete="off"
            />
            {fieldErr.model && <span className="llm-field-err">{fieldErr.model}</span>}
          </label>
          <label className="llm-field">
            <span>API KEY {masked?.configured ? `（已配置，末尾 ${masked.key_tail}，留空不更换）` : '（未配置）'}</span>
            <div className="llm-key-row">
              <input
                type={showKey ? 'text' : 'password'}
                value={form.api_key}
                placeholder={masked?.configured ? '留空表示不更换密钥' : '粘贴 KEY'}
                onChange={(e) => set('api_key', e.target.value)}
                onBlur={() => setForm((f) => ({ ...f, api_key: f.api_key.trim() }))}
                autoComplete="off"
              />
              <button
                type="button"
                className="llm-key-toggle"
                onClick={() => setShowKey((v) => !v)}
                disabled={busy || !form.api_key}
              >{showKey ? '隐藏' : '显示'}</button>
            </div>
            {fieldErr.api_key && <span className="llm-field-err">{fieldErr.api_key}</span>}
          </label>
          <label className="llm-field">
            <span>温度（temperature） · <span className="mono">{form.temperature}</span></span>
            <input
              type="range" min="0" max="1" step="0.1"
              value={form.temperature}
              onChange={(e) => set('temperature', Number(e.target.value))}
            />
          </label>
          <label className="llm-field">
            <span>最大输出 tokens</span>
            <input
              type="number" min="500" max="8000" step="100"
              value={form.max_tokens}
              onChange={(e) => set('max_tokens', Number(e.target.value))}
            />
            {fieldErr.max_tokens && <span className="llm-field-err">{fieldErr.max_tokens}</span>}
          </label>
        </form>

        {testResult && (
          <div className="llm-test-result" role="status">
            <div className="llm-test-head">
              <span className={`dv-tag ${testResult.ok ? 'ok' : 'fail'}`}>
                {testResult.ok ? '连通成功' : `连通失败 · ${testResult.kind || '请求失败'}`}
              </span>
              <span className="prepare-note">耗时 <span className="mono">{testResult.ms} ms</span></span>
            </div>
            {testResult.ok
              ? <p className="prepare-note">模型回复首 40 字：<span className="mono">{testResult.reply}</span></p>
              : <p className="llm-test-detail mono">{testResult.error}</p>}
          </div>
        )}
        {!testResult && lastTest && (
          <p className="prepare-note">
            最近测试（{currentName}）：
            <span className={`dv-tag ${lastTest.ok ? 'ok' : 'fail'}`}>{lastTest.ok ? '成功' : '失败'}</span>
            {' '}<span className="mono">{lastTest.time}</span>
          </p>
        )}

        {err && (
          <p className="warn">
            {err}
            {' '}
            <button type="button" className="btn ghost-inline" onClick={() => setReloadKey((n) => n + 1)}>重新加载</button>
          </p>
        )}
        {err && !loading && (
          <p className="llm-hint">
            无法连接 agent 时，请先在宿主机运行 <span className="mono">demo-video/agent/start.sh</span> 启动后再重试。
          </p>
        )}
        <p className="llm-hint">保存前会逐项校验地址、模型名与 tokens；「测试连通」若有未保存修改会先自动保存到当前方案，再真实发起一次最小请求，不保存回显密钥。</p>
      </section>

      <section className="card prepare-card">
        <div className="prepare-card-head"><h2>使用说明</h2></div>
        <ol className="prepare-steps">
          <li>填入你已有的外部 API 地址、KEY 与模型名，保存为配置方案；可保存多个方案（不同厂商或模型）。</li>
          <li>顶部下拉可切换已保存方案进行查看或编辑；「设为当前使用」后，文案改写与连通测试均使用该方案。</li>
          <li>点「测试连通」按当前方案真实发起一次最小请求；有未保存修改会先自动保存，失败会显示鉴权、网络、限流或模型错误分类。</li>
          <li>在「演示视频」页勾选「调用 LLM 改写文案」后重新生成，即按最新材料自动改写解说词。</li>
          <li>改写只影响解说文字与字幕，画面与合成仍走确定性脚本；原文案自动备份可回滚。</li>
          <li>「清除密钥」只作用于当前编辑的方案；「删除方案」不可恢复，使用中的方案需先切换。</li>
        </ol>
      </section>

      {savingAs && (
        <div className="dv-modal-back" onClick={() => setSavingAs(false)}>
          <form className="dv-modal" onClick={(e) => e.stopPropagation()} onSubmit={confirmSaveAs}>
            <h3>{currentName ? '另存为新方案' : '保存配置方案'}</h3>
            <p>将当前表单参数保存为新方案；首个保存的方案会自动设为当前使用。</p>
            <input
              type="text"
              className="llm-name-input"
              value={newName}
              placeholder="方案名称，如 DeepSeek / 本地 vLLM"
              onChange={(e) => { setNewName(e.target.value); setNameErr('') }}
              autoFocus
              maxLength={30}
            />
            {nameErr && <p className="llm-modal-err">{nameErr}</p>}
            <div className="action-bar">
              <button type="submit" className="btn" disabled={busy}>保存方案</button>
              <button type="button" className="btn secondary" onClick={() => setSavingAs(false)} disabled={busy}>取消</button>
            </div>
          </form>
        </div>
      )}

      {pendingSwitch && (
        <div className="dv-modal-back" onClick={() => setPendingSwitch('')}>
          <div className="dv-modal" onClick={(e) => e.stopPropagation()}>
            <h3>切换配置方案</h3>
            <p>当前修改尚未保存，切换到「{pendingSwitch}」将丢弃这些修改。确定切换吗？</p>
            <div className="action-bar">
              <button type="button" className="btn" onClick={() => { applyProfile(pendingSwitch); setPendingSwitch('') }}>切换并丢弃修改</button>
              <button type="button" className="btn secondary" onClick={() => setPendingSwitch('')}>继续编辑</button>
            </div>
          </div>
        </div>
      )}

      {deletingProfile && (
        <div className="dv-modal-back" onClick={() => setDeletingProfile('')}>
          <div className="dv-modal" onClick={(e) => e.stopPropagation()}>
            <h3>删除配置方案</h3>
            <p>将删除方案「{deletingProfile}」及其加密密钥，此操作不可恢复。确定删除吗？</p>
            <div className="action-bar">
              <button type="button" className="btn" onClick={deleteProfile} disabled={busy}>确认删除</button>
              <button type="button" className="btn secondary" onClick={() => setDeletingProfile('')} disabled={busy}>取消</button>
            </div>
          </div>
        </div>
      )}

      {clearing && (
        <div className="dv-modal-back" onClick={() => setClearing(false)}>
          <div className="dv-modal" onClick={(e) => e.stopPropagation()}>
            <h3>清除 API KEY</h3>
            <p>将清除方案「{currentName}」的加密密钥；清除后该方案的「调用 LLM 改写文案」将不可用，需重新填写 KEY 才能恢复。确定继续吗？</p>
            <div className="action-bar">
              <button type="button" className="btn" onClick={clearKey} disabled={busy}>确认清除</button>
              <button type="button" className="btn secondary" onClick={() => setClearing(false)} disabled={busy}>取消</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
