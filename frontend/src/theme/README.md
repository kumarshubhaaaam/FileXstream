# File XStream theme

Everything visual lives in this folder. It is loaded once, after `styles.css`, from `main.tsx` and `admin/main.tsx`.

| File | Purpose |
|---|---|
| `tokens.css` | Brand primitives (sampled from the logo) and semantic tokens for dark and light. Overrides the older `:root` blocks in `styles.css`. |
| `skin.css` | Restyles existing components (buttons, fields, cards, tabs, sheets, playlist, admin) using tokens only. |
| `theme.css` | Single entry point that imports the two files above. |

## Rules for new features (Movies and Series, etc.)

- Use semantic tokens only: `--bg --surface --surface-2 --surface-3 --line --line-strong --text --text-2 --accent --accent-text --on-accent --danger --ok`.
- Use `--accent` for fills (switches, progress, indicators) and `--accent-text` when the accent is text or an icon. It is darker on light backgrounds to keep contrast.
- Never put white text on `--accent`. The pure logo red is 3.85:1 with white. Use `.btn` (it uses `--grad-brand`, white text 4.5:1 or better).
- Reuse existing classes (`.btn`, `.card`, `.thumb`, `.group`, `.cell`, `.chip-btn`, `.pill`, `.sheet`) and new components inherit the look.
- Do not hard-code hex colours. If a new colour is needed, add a token in `tokens.css`.

## Palette (from `public/logo-512.png`)

Red `#FB252D`, white `#FEFEFE`, black `#000000`. The logo is flat (no gradient). The only gradient is `--grad-brand`, a small step inside the same red (`#E8202A` to `#CC171F`), used on primary buttons.

## After merging

`styles.css` still contains the old `:root` token blocks. They are harmless (overridden by `tokens.css`) and left in place to avoid merge conflicts. They can be deleted later.
