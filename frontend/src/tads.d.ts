/** Tads.me widget (https://w.tads.me/widget.js) – only the part we use. */
interface TadsController { showAd: () => Promise<unknown> }
interface TadsApi {
  init: (opts: Record<string, unknown>) => TadsController;
  controllers?: Record<string, TadsController>;
}
interface Window { tads?: TadsApi }
