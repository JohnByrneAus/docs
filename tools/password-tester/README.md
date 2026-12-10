# AI password crack-time tester

A single-page tool that estimates how long a password would take to crack against modern GPU rigs and AI-assisted guessing, explains why, and suggests fixes.

## Privacy

- All analysis runs in the browser. The page has no server side, sends nothing, and stores nothing (no cookies, localStorage or logging).
- A `Content-Security-Policy` meta tag sets `connect-src 'none'` and `form-action 'none'`, so the page cannot make network requests or submit forms even by mistake.
- The password field turns off autocomplete, autocorrect and spellcheck (browser spellcheck services can send text off the device).
- `zxcvbn.js` is vendored here (v4.4.2 from npm, MIT licence, see `LICENSE-zxcvbn.txt`) rather than loaded from a CDN.
- The only external request is the Geist web font, loaded before anything is typed.

## Files

| File | Purpose |
| --- | --- |
| `index.html` | The page: layout, estimate model and the assumptions block |
| `zxcvbn.js` | Dropbox's zxcvbn 4.4.2 pattern matcher (leaked passwords, words, names, dates, keyboard walks, l33t) |
| `LICENSE-zxcvbn.txt` | zxcvbn's MIT licence |

## Assumptions (refresh monthly)

Every hash rate, scenario, AI factor and source lives in one place: the
`<script id="assumptions" type="application/json">` block in `index.html`,
under the `ASSUMPTIONS` banner comment. Nothing else in the page holds a rate.

To refresh benchmarks:

1. Update `perGpu` (hashes per second per GPU, hashcat `-b`) and `gpu` if a faster card is the new reference.
2. Adjust `scenarios` (GPU counts, hash mode) and `sources`.
3. Revisit `ai.humanPatternSpeedup` against new research on AI password guessing.
4. Set `updated` to the refresh date (YYYY-MM-DD). The page shows it under "Assumptions and sources".

The block must stay valid JSON (numbers such as `340.1e9` are valid).

## How the estimate works

1. zxcvbn's guess count, with unmatched characters priced by the character types they use instead of zxcvbn's flat 10 per character.
2. A word + digits + symbols template model (catches `Summer2024!`, including years after 2017).
3. A separated-words model for passphrases (`correct horse battery staple`).
4. If at least half of the password follows human patterns, the guess count is divided by the AI speed-up factor.
5. Capped by brute force over the character pool.

Crack time = guesses ÷ scenario guesses per second.

## Weekly check

Open the published page, confirm it loads with no console errors, that the example (`Summer2024!`) reads "Instantly", and that "Try a random 20-character password" reads "Longer than the universe's age".
