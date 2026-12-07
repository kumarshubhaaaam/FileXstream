// Telegram's platform plus browser fallbacks cover iPhone and desktop-mode iPad.
export function isIOSDevice(platform = "", userAgent = "", touchPoints = 0): boolean {
  return platform.toLowerCase() === "ios" || /\b(iPhone|iPad|iPod)\b/i.test(userAgent) ||
    (/Macintosh|MacIntel/i.test(userAgent) && touchPoints > 1);
}
