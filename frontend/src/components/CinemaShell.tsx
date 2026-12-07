import { ArrowUp, Bookmark, CalendarDays, Film, History, Home, Link2, Search, Tv, User } from "lucide-react";
import Logo from "./Logo";
import { Avatar } from "../screens/Home";
import type { Me, CatalogSection } from "../lib/types";

type Tab = "home" | "history" | "saved" | "profile";
type Props = { tab: Tab; me: Me | null; movies: boolean; series: boolean; onTab: (tab: Tab) => void; onBrowse: (section: CatalogSection) => void; onSearch: () => void; onLink: () => void; onTop: () => void };

export function CinemaHeader({ tab, me, movies, series, onTab, onBrowse, onSearch }: Props) {
  return <header className="cinema-header"><div className="cinema-header-inner">
    <button className="wordmark cinema-brand" onClick={() => onTab("home")} aria-label="File XStream home"><Logo size={36}/><span>File <em>X</em>Stream</span></button>
    <nav className="cinema-desktop-nav" aria-label="Browse">
      <button aria-current={tab === "home" ? "page" : undefined} onClick={() => onTab("home")}>Home</button>
      {movies && <button onClick={() => onBrowse("movie")}>Movies</button>}
      {series && <button onClick={() => onBrowse("tv")}>TV</button>}
      {movies && <button onClick={() => onBrowse("upcoming")}>Upcoming</button>}
    </nav>
    <div className="cinema-header-spacer" />
    {(movies || series) && <button className="cinema-search" onClick={onSearch} aria-label="Search titles"><Search size={19}/><span>Search titles</span><kbd>Ctrl K</kbd></button>}
    <button className="cinema-header-icon" aria-label="My list" onClick={() => onTab("saved")}><Bookmark size={19}/></button>
    <button className="cinema-avatar" aria-label="Profile" onClick={() => onTab("profile")}><Avatar me={me}/></button>
  </div></header>;
}

export function CinemaDock({ tab, movies, series, onTab, onBrowse }: Props) {
  return <nav className="tabbar cinema-dock" aria-label="Main navigation">
    <button className="tab" aria-current={tab === "home" ? "page" : undefined} onClick={() => onTab("home")}><Home size={21}/>Home</button>
    {movies && <button className="tab" onClick={() => onBrowse("movie")}><Film size={21}/>Movies</button>}
    {series && <button className="tab" onClick={() => onBrowse("tv")}><Tv size={21}/>TV</button>}
    <button className="tab" aria-current={tab === "saved" ? "page" : undefined} onClick={() => onTab("saved")}><Bookmark size={21}/>My List</button>
    <button className="tab" aria-current={tab === "history" ? "page" : undefined} onClick={() => onTab("history")}><History size={21}/>History</button>
    <button className="tab" aria-current={tab === "profile" ? "page" : undefined} onClick={() => onTab("profile")}><User size={21}/>Profile</button>
  </nav>;
}

export function CinemaFooter({ movies, series, onTab, onBrowse, onSearch, onLink, onTop }: Props) {
  return <footer className="cinema-footer"><div className="cinema-footer-panel">
    <div className="cinema-footer-grid">
      <div className="cinema-footer-brand"><button className="wordmark cinema-brand" onClick={() => onTab("home")}><Logo size={38}/><span>File <em>X</em>Stream</span></button><p>Your personal media library, all in one place.</p></div>
      <nav aria-label="Footer browse"><h3>Browse</h3><button onClick={() => onTab("home")}>Home</button>{movies && <button onClick={() => onBrowse("movie")}>Movies</button>}{series && <button onClick={() => onBrowse("tv")}>TV Series</button>}{movies && <button onClick={() => onBrowse("upcoming")}>Upcoming</button>}</nav>
      <nav aria-label="Your library"><h3>You</h3><button onClick={() => onTab("saved")}>My List</button><button onClick={() => onTab("history")}>History</button><button onClick={() => onTab("profile")}>Profile</button></nav>
      <nav aria-label="Media tools"><h3>Explore</h3>{(movies || series) && <button onClick={onSearch}><Search size={15}/> Search titles</button>}<button onClick={onLink}><Link2 size={15}/> Open a link</button></nav>
      <nav aria-label="Quick links"><h3>Quick links</h3>{movies && <button onClick={() => onBrowse("upcoming")}><CalendarDays size={15}/> Coming soon</button>}<button onClick={onTop}><ArrowUp size={15}/> Back to top</button></nav>
    </div>
    <div className="cinema-footer-bottom"><span>© {new Date().getFullYear()} File XStream</span><span>Made for your media library.</span></div>
  </div></footer>;
}
