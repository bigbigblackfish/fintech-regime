import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'

const ADMIN_LOCK = new Set(['iam-roles', 'iam-users', 'iam'])

function errText(ex) {
  const detail = ex.body?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((item) => item.msg || String(item)).join('；')
  return ex.message || '保存失败'
}

function groupMenus(menus) {
  const groups = []
  for (const menu of menus) {
    let group = groups.find((item) => item.name === menu.group_name)
    if (!group) {
      group = { name: menu.group_name, items: [] }
      groups.push(group)
    }
    group.items.push(menu)
  }
  return groups
}

function useCatalog() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [info, setInfo] = useState('')
  const [busy, setBusy] = useState(false)

  function applyCatalog(body) {
    setData(body)
  }

  async function load() {
    setErr('')
    try {
      applyCatalog(await apiJson('/feat/api/v1/iam/catalog'))
    } catch (ex) {
      setErr(errText(ex))
    }
  }

  useEffect(() => { load() }, [])

  async function run(task, done) {
    setBusy(true)
    setErr('')
    setInfo('')
    try {
      applyCatalog(await task())
      setInfo(done)
      return true
    } catch (ex) {
      setErr(errText(ex))
      return false
    } finally {
      setBusy(false)
    }
  }

  return { data, err, info, busy, run }
}

function Page({ title, lead, err, info, children }) {
  return (
    <section className="iam-page">
      <h2>{title}</h2>
      <p className="muted">{lead}</p>
      {err && <div className="warn">{err}</div>}
      {info && <p className="iam-info">{info}</p>}
      {children}
    </section>
  )
}

export function IamRolesView() {
  const { data, err, info, busy, run } = useCatalog()
  const [roleCode, setRoleCode] = useState('')
  const [roleName, setRoleName] = useState('')
  if (!data) {
    return (
      <section className="iam-page">
        <h2>角色管理</h2>
        {err ? <div className="warn">{err}</div> : <p className="muted">正在读取角色。</p>}
      </section>
    )
  }
  return (
    <Page title="角色管理" lead="只维护角色本身。新建之后，到「权限管理」里给它勾选子菜单。" err={err} info={info}>
      <form className="iam-form" onSubmit={(e) => {
        e.preventDefault()
        run(
          () => apiJson('/feat/api/v1/iam/roles', {
            method: 'POST',
            body: JSON.stringify({ role_code: roleCode.trim(), display_name: roleName.trim() }),
          }),
          '已新建角色',
        ).then((ok) => { if (ok) { setRoleCode(''); setRoleName('') } })
      }}>
        <label>代码<input value={roleCode} onChange={(e) => setRoleCode(e.target.value)} autoComplete="off" /></label>
        <label>显示名<input value={roleName} onChange={(e) => setRoleName(e.target.value)} /></label>
        <button className="btn" type="submit" disabled={busy}>新建角色</button>
      </form>
      <table className="grid-table">
        <thead>
          <tr><th>代码</th><th>显示名</th><th>启用</th><th></th></tr>
        </thead>
        <tbody>
          {data.roles.map((role) => (
            <RoleRow key={role.role_code} role={role} busy={busy} onSave={(patch) => run(
              () => apiJson(`/feat/api/v1/iam/roles/${encodeURIComponent(role.role_code)}`, {
                method: 'PATCH',
                body: JSON.stringify(patch),
              }),
              '已保存角色',
            )} />
          ))}
        </tbody>
      </table>
    </Page>
  )
}

export function IamUsersView() {
  const { data, err, info, busy, run } = useCatalog()
  const [account, setAccount] = useState('')
  const [accountName, setAccountName] = useState('')
  const [accountPassword, setAccountPassword] = useState('')
  if (!data) {
    return (
      <section className="iam-page">
        <h2>账号管理</h2>
        {err ? <div className="warn">{err}</div> : <p className="muted">正在读取账号。</p>}
      </section>
    )
  }
  return (
    <Page title="账号管理" lead="只维护登录身份。新建的账号还没有角色，到「权限管理」里指定。" err={err} info={info}>
      <form className="iam-form" onSubmit={(e) => {
        e.preventDefault()
        run(
          () => apiJson('/feat/api/v1/iam/users', {
            method: 'POST',
            body: JSON.stringify({
              username: account.trim(),
              display_name: accountName.trim(),
              password: accountPassword,
            }),
          }),
          '已新建账号',
        ).then((ok) => {
          if (ok) { setAccount(''); setAccountName(''); setAccountPassword('') }
        })
      }}>
        <label>账号<input value={account} onChange={(e) => setAccount(e.target.value)} autoComplete="off" /></label>
        <label>显示名<input value={accountName} onChange={(e) => setAccountName(e.target.value)} /></label>
        <label>初始口令<input type="password" value={accountPassword} onChange={(e) => setAccountPassword(e.target.value)} autoComplete="new-password" /></label>
        <button className="btn" type="submit" disabled={busy}>新建账号</button>
      </form>
      <table className="grid-table">
        <thead>
          <tr><th>账号</th><th>显示名</th><th>启用</th><th>重置口令</th><th></th></tr>
        </thead>
        <tbody>
          {data.users.map((user) => (
            <UserRow
              key={user.username}
              user={user}
              busy={busy}
              onSave={(patch) => run(
                () => apiJson(`/feat/api/v1/iam/users/${encodeURIComponent(user.username)}`, {
                  method: 'PATCH',
                  body: JSON.stringify(patch),
                }),
                '已保存账号',
              )}
            />
          ))}
        </tbody>
      </table>
    </Page>
  )
}

export function IamGrantsView() {
  const { data, err, info, busy, run } = useCatalog()
  const [grants, setGrants] = useState({})
  useEffect(() => {
    if (data) setGrants(data.grants || {})
  }, [data])

  function toggleGrant(roleCodeValue, menuCode) {
    if (roleCodeValue === 'admin' && ADMIN_LOCK.has(menuCode)) return
    setGrants((prev) => {
      const next = new Set(prev[roleCodeValue] || [])
      if (next.has(menuCode)) next.delete(menuCode)
      else next.add(menuCode)
      return { ...prev, [roleCodeValue]: [...next] }
    })
  }

  if (!data) {
    return (
      <section className="iam-page">
        <h2>权限管理</h2>
        {err ? <div className="warn">{err}</div> : <p className="muted">正在读取授权。</p>}
      </section>
    )
  }
  const groups = groupMenus(data.menus || [])
  return (
    <Page
      title="权限管理"
      lead="先给账号指定角色，再给角色勾选子菜单。侧栏和页脚按角色的勾选显示，保存后对方重新打开页面即生效。"
      err={err}
      info={info}
    >
      <div className="iam-block">
        <h3>账号授权</h3>
        <table className="grid-table">
          <thead>
            <tr><th>账号</th><th>显示名</th><th>角色</th><th></th></tr>
          </thead>
          <tbody>
            {data.users.map((user) => (
              <AssignRow
                key={user.username}
                user={user}
                roles={data.roles}
                busy={busy}
                onSave={(roles) => run(
                  () => apiJson(`/feat/api/v1/iam/assignments/${encodeURIComponent(user.username)}`, {
                    method: 'PUT',
                    body: JSON.stringify({ roles }),
                  }),
                  '已保存账号授权',
                )}
              />
            ))}
          </tbody>
        </table>
      </div>
      <div className="iam-block">
        <h3>子菜单授权</h3>
        <div className="iam-matrix">
          <table className="grid-table">
            <thead>
              <tr>
                <th>子菜单</th>
                {data.roles.map((role) => <th key={role.role_code}>{role.display_name}</th>)}
              </tr>
            </thead>
            <tbody>
              {groups.map((group) => (
                <React.Fragment key={group.name}>
                  <tr>
                    <td colSpan={1 + data.roles.length} className="iam-group">{group.name}</td>
                  </tr>
                  {group.items.map((menu) => (
                    <tr key={menu.menu_code}>
                      <td>
                        {menu.label}
                        <span className="muted"> {menu.placement === 'footer' ? '页脚' : '侧栏'}</span>
                        {!menu.implemented && <span className="muted"> 未挂载</span>}
                        {menu.implemented && !menu.enabled && <span className="muted"> 已停用</span>}
                      </td>
                      {data.roles.map((role) => {
                        const locked = role.role_code === 'admin' && ADMIN_LOCK.has(menu.menu_code)
                        const checked = locked || (grants[role.role_code] || []).includes(menu.menu_code)
                        return (
                          <td key={role.role_code}>
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={locked}
                              aria-label={`${role.display_name} ${menu.label}`}
                              onChange={() => toggleGrant(role.role_code, menu.menu_code)}
                            />
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
        <button
          className="btn"
          type="button"
          disabled={busy}
          onClick={() => run(async () => {
            let latest = data
            for (const role of data.roles) {
              let codes = grants[role.role_code] || []
              if (role.role_code === 'admin') {
                codes = [...new Set([...codes, ...ADMIN_LOCK])]
              }
              latest = await apiJson(`/feat/api/v1/iam/grants/${encodeURIComponent(role.role_code)}`, {
                method: 'PUT',
                body: JSON.stringify({ menu_codes: codes }),
              })
            }
            return latest
          }, '已保存子菜单授权')}
        >
          保存子菜单授权
        </button>
      </div>
    </Page>
  )
}

function RoleRow({ role, busy, onSave }) {
  const [name, setName] = useState(role.display_name)
  const [enabled, setEnabled] = useState(role.enabled)
  useEffect(() => { setName(role.display_name); setEnabled(role.enabled) }, [role.display_name, role.enabled])
  return (
    <tr>
      <td>{role.role_code}</td>
      <td><input value={name} onChange={(e) => setName(e.target.value)} /></td>
      <td>
        {role.protected ? '保护' : (
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} aria-label={`${role.display_name}启用`} />
        )}
      </td>
      <td>
        <button
          className="btn secondary"
          type="button"
          disabled={busy}
          onClick={() => onSave({ display_name: name.trim(), enabled: role.protected ? true : enabled })}
        >
          保存
        </button>
      </td>
    </tr>
  )
}

function UserRow({ user, busy, onSave }) {
  const [name, setName] = useState(user.display_name)
  const [enabled, setEnabled] = useState(user.enabled)
  const [password, setPassword] = useState('')
  useEffect(() => {
    setName(user.display_name)
    setEnabled(user.enabled)
    setPassword('')
  }, [user.display_name, user.enabled])
  return (
    <tr>
      <td>{user.username}</td>
      <td><input value={name} onChange={(e) => setName(e.target.value)} /></td>
      <td>
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} aria-label={`${user.username}启用`} />
      </td>
      <td><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" placeholder="留空则不改" /></td>
      <td>
        <button
          className="btn secondary"
          type="button"
          disabled={busy}
          onClick={() => {
            const patch = { display_name: name.trim(), enabled }
            if (password) patch.password = password
            onSave(patch).then((ok) => { if (ok) setPassword('') })
          }}
        >
          保存
        </button>
      </td>
    </tr>
  )
}

function AssignRow({ user, roles, busy, onSave }) {
  const [picked, setPicked] = useState(user.roles)
  const roleKey = (user.roles || []).join('|')
  useEffect(() => { setPicked(user.roles || []) }, [roleKey, user.username])
  return (
    <tr>
      <td>{user.username}</td>
      <td>{user.display_name}</td>
      <td className="iam-checks">
        {roles.map((role) => (
          <label key={role.role_code}>
            <input
              type="checkbox"
              checked={picked.includes(role.role_code)}
              onChange={() => setPicked((prev) => (
                prev.includes(role.role_code)
                  ? prev.filter((code) => code !== role.role_code)
                  : [...prev, role.role_code]
              ))}
            />
            {role.display_name}
          </label>
        ))}
      </td>
      <td>
        <button className="btn secondary" type="button" disabled={busy} onClick={() => onSave(picked)}>
          保存
        </button>
      </td>
    </tr>
  )
}
