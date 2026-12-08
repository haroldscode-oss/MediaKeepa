import { NavLink, useLocation } from "react-router-dom"
import { DownloadSimple, Image, Waveform } from "@phosphor-icons/react"
import { MediaKeepaLogo } from "@/components/MediaKeepaLogo"
import { ThemeToggle } from "@/components/ThemeToggle"
import { cn } from "@/lib/utils"

const navItems = [
  { to: "/downloader", label: "Media Downloader", icon: DownloadSimple },
  { to: "/audio-separator", label: "Audio Separator", icon: Waveform },
  { to: "/background-remover", label: "Background Remover", icon: Image },
]

export function AppHeader() {
  const { pathname } = useLocation()

  return (
    <header className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-1 gap-y-2 lg:grid-cols-[auto_minmax(0,1fr)_auto] lg:gap-x-6">
      <div className="col-start-1 row-start-1 justify-self-start">
        <MediaKeepaLogo />
      </div>

      <nav
        className="col-span-2 col-start-1 row-start-2 flex items-center gap-0.5 justify-self-start rounded-full border border-border bg-card p-1 shadow-sm lg:col-span-1 lg:col-start-2 lg:row-start-1"
        aria-label="MediaKeepa tools"
      >
        {navItems.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) => {
              const isCurrent = isActive || (to === "/downloader" && pathname === "/")
              return cn(
                "flex h-7 items-center gap-1.5 rounded-full px-2.5 text-[0.6875rem] font-medium text-muted-foreground transition-colors hover:text-foreground",
                isCurrent && "bg-foreground text-background hover:text-background"
              )
            }}
            aria-label={label}
          >
            <Icon size={13} className="size-[0.8125rem]" weight="bold" />
            <span className="hidden whitespace-nowrap sm:inline">{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="col-start-2 row-start-1 lg:col-start-3">
        <ThemeToggle />
      </div>
    </header>
  )
}
