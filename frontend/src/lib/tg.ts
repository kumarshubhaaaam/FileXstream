// Thin, defensive wrapper around window.Telegram.WebApp.
/* eslint-disable @typescript-eslint/no-explicit-any */
const wa = (): any => (window as any).Telegram?.WebApp;

export const tg = {
  get app() {
    return wa();
  },
  get initData(): string {
    return wa()?.initData ?? "";
  },
  get inTelegram(): boolean {
    return !!wa()?.initData;
  },
  get startParam(): string {
    return wa()?.initDataUnsafe?.start_param ?? "";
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
  async enterFullscreen(el: HTMLElement) {
    const w = wa();
    try { if (w?.requestFullscreen && w.isVersionAtLeast?.("8.0")) w.requestFullscreen(); } catch { /* noop */ }
    try {
      if (el.requestFullscreen) await el.requestFullscreen();
      else if ((el as any).webkitRequestFullscreen) (el as any).webkitRequestFullscreen();
    } catch { /* noop */ }
  },
  async exitFullscreen() {
    const w = wa();
    try { if (w?.isFullscreen) w.exitFullscreen(); } catch { /* noop */ }
    try { if (document.fullscreenElement) await document.exitFullscreen(); } catch { /* noop */ }
  },
  async lockLandscape() {
    const w = wa();
    try { if (w?.lockOrientation && w.isVersionAtLeast?.("8.0")) { w.lockOrientation(); return; } } catch { /* noop */ }
    try { await (screen.orientation as any)?.lock?.("landscape"); } catch { /* unsupported */ }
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
      b.offClick?.((b as any).__fx);
      if (fn) { (b as any).__fx = fn; b.onClick(fn); b.show(); } else b.hide();
    } catch { /* noop */ }
  },
  confirm(message: string): Promise<boolean> {
    const w = wa();
    if (w?.showConfirm && w.isVersionAtLeast?.("6.2")) return new Promise((r) => w.showConfirm(message, (ok: boolean) => r(ok)));
    return Promise.resolve(window.confirm(message));
  },
  openLink(url: string) {
    const w = wa();
    if (w?.openLink) w.openLink(url); else window.open(url, "_blank", "noopener");
  },
};
