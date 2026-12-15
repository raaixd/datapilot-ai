/** True on macOS / iOS, where the command-palette shortcut is ⌘K rather than Ctrl K. */
export const isApplePlatform =
  typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent);

export const modKeyLabel = isApplePlatform ? "⌘" : "Ctrl";
