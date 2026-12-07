// Thin, defensive wrapper around window.Telegram.WebApp.
/* eslint-disable @typescript-eslint/no-explicit-any */
const wa = (): any => (window as any).Telegram?.WebApp;

export const tg = {
  get initData(): string {
    return wa()?.initData ?? "";
  },
  get colorScheme(): "light" | "dark" {
    return wa()?.colorScheme ?? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
  },
  ready() {
    const w = wa();
    if (!w) return;
    w.ready();
    w.expand();
    try { w.disableVerticalSwipes?.(); } catch { /* older clients */ }
  },
  setChrome(bg: string) {
    const w = wa();
    try { w?.setHeaderColor?.(bg); w?.setBackgroundColor?.(bg); w?.setBottomBarColor?.(bg); } catch { /* noop */ }
  },
  haptic(kind: "light" | "medium" | "success" | "error" | "select" = "light") {
    const h = wa()?.HapticFeedback;
    if (!h) return;
    try {
      if (kind === "select") h.selectionChanged();
      else if (kind === "success" || kind === "error") h.notificationOccurred(kind);
      else h.impactOccurred(kind);
    } catch { /* noop */ }
  },
  async readClipboard(): Promise<string> {
    try {
      if (navigator.clipboard?.readText) return await navigator.clipboard.readText();
    } catch { /* fall through to Telegram */ }
    const w = wa();
    if (w?.readTextFromClipboard && w.isVersionAtLeast?.("6.4")) {
      return new Promise((res) => w.readTextFromClipboard((t: string | null) => res(t ?? "")));
    }
    return "";
  },
  get isFullscreen(): boolean {
    return !!(document.fullscreenElement || (document as any).webkitFullscreenElement || wa()?.isFullscreen);
  },
  onFullscreenChange(fn: () => void) {
    const w = wa();
    document.addEventListener("fullscreenchange", fn);
    document.addEventListener("webkitfullscreenchange", fn);
    try { w?.onEvent?.("fullscreenChanged", fn); w?.onEvent?.("fullscreenFailed", fn); } catch { /* older clients */ }
    return () => {
      document.removeEventListener("fullscreenchange", fn);
      document.removeEventListener("webkitfullscreenchange", fn);
      try { w?.offEvent?.("fullscreenChanged", fn); w?.offEvent?.("fullscreenFailed", fn); } catch { /* older clients */ }
    };
  },
  async enterFullscreen(el: HTMLElement) {
    const w = wa();
    // Prefer browser fullscreen; do not request both modes simultaneously.
    try {
      if (el.requestFullscreen) { await el.requestFullscreen(); return; }
      if ((el as any).webkitRequestFullscreen) { await (el as any).webkitRequestFullscreen(); return; }
    } catch { /* fall back to Telegram fullscreen */ }
    try { if (w?.requestFullscreen && w.isVersionAtLeast?.("8.0")) w.requestFullscreen(); } catch { /* unavailable */ }
  },
  async exitFullscreen() {
    const w = wa();
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if ((document as any).webkitFullscreenElement) await (document as any).webkitExitFullscreen?.();
    } catch { /* noop */ }
    try { if (w?.isFullscreen) w.exitFullscreen(); } catch { /* noop */ }
  },
  // Telegram's own lockOrientation() freezes the *current* orientation (portrait), so only the standard API is used.
  async lockLandscape() {
    try { await (screen.orientation as any)?.lock?.("landscape"); } catch { /* unsupported (e.g. iOS): rotation then follows the device */ }
  },
  unlockOrientation() {
    const w = wa();
    try { w?.unlockOrientation?.(); } catch { /* noop */ }
    try { (screen.orientation as any)?.unlock?.(); } catch { /* noop */ }
  },
  onBack(fn: (() => void) | null) {
    const b = wa()?.BackButton;
    if (!b) return;
    try {
      if ((b as any).__fx) b.offClick?.((b as any).__fx);
      (b as any).__fx = fn;
      if (fn) { b.onClick(fn); b.show(); } else b.hide();
    } catch { /* noop */ }
  },
  confirm(message: string): Promise<boolean> {
    const w = wa();
    if (w?.showConfirm && w.isVersionAtLeast?.("6.2")) return new Promise((r) => w.showConfirm(message, (ok: boolean) => r(ok)));
    return Promise.resolve(window.confirm(message));
  },
};
