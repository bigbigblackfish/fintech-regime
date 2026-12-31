import React, { useEffect, useRef, useState } from 'react'

function GearIcon() {
  return (
    <svg className="user-menu-gear" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path
        fill="currentColor"
        d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Zm8.94 4.5a7.96 7.96 0 0 0-.12-1.5l2.02-1.58-1.92-3.32-2.38.96a8.07 8.07 0 0 0-2.6-1.5l-.36-2.54H9.42l-.36 2.54a8.07 8.07 0 0 0-2.6 1.5l-2.38-.96-1.92 3.32 2.02 1.58c-.08.5-.12 1-.12 1.5s.04 1 .12 1.5l-2.02 1.58 1.92 3.32 2.38-.96c.78.64 1.65 1.14 2.6 1.5l.36 2.54h4.32l.36-2.54c.95-.36 1.82-.86 2.6-1.5l2.38.96 1.92-3.32-2.02-1.58c.08-.5.12-1 .12-1.5Z"
      />
    </svg>
  )
}

function AvatarIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
      <path
        fill="currentColor"
        d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4Zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4Z"
      />
    </svg>
  )
}

export function UserMenu({ roleLabel, onAbout, onLogout }) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    function onDocClick(e) {
      if (!rootRef.current?.contains(e.target)) setOpen(false)
    }
    function onKey(e) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function pick(item) {
    setOpen(false)
    item()
  }

  return (
    <div className="user-menu" ref={rootRef}>
      <div className="user-chip" title={roleLabel}>
        <span className="user-avatar"><AvatarIcon /></span>
        <span className="user-role-name">{roleLabel}</span>
      </div>
      <div className="user-menu-wrap">
        <button
          type="button"
          className="user-menu-trigger"
          aria-label="系统菜单"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          <GearIcon />
        </button>
        {open && (
          <div className="user-menu-dropdown" role="menu">
            <button type="button" role="menuitem" onClick={() => pick(onAbout)}>关于</button>
            <button type="button" role="menuitem" className="user-menu-danger" onClick={() => pick(onLogout)}>退出</button>
          </div>
        )}
      </div>
    </div>
  )
}
