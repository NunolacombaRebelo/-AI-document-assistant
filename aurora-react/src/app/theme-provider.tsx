import { useLayoutEffect, useState, type ReactNode } from 'react'
import { ThemeContext, type Theme } from './theme-context'

const preferenceKey = 'aurora.theme'

function readTheme(): Theme {
  try {
    const saved = localStorage.getItem(preferenceKey)
    if (saved === 'light' || saved === 'dark') return saved
  } catch { /* Blocked storage still permits an in-memory preference. */ }
  return 'system'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState(readTheme)
  useLayoutEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const syncTheme = () => {
      const dark = theme === 'dark' || (theme === 'system' && media.matches)
      document.documentElement.classList.toggle('dark', dark)
    }
    syncTheme()
    if (theme === 'system') media.addEventListener('change', syncTheme)
    try { localStorage.setItem(preferenceKey, theme) } catch { /* Optional preference storage. */ }
    return () => media.removeEventListener('change', syncTheme)
  }, [theme])
  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>
}
