# Scenester keyboard map

Everything the phone and desktop editor can do with a mouse or a finger has a
key. The map is small on purpose: it is the set of keys the code binds, not a
wish list. `tests/frontend/specs/keyboard.spec.js` presses each of these and
checks the result, so a key that stops working fails CI.

## Library

| Key | Does |
| --- | --- |
| `Tab` / `Shift+Tab` | Move between controls (search, sort, filters, cards). The library is one grid of `role="button"` cards, so a card is a tab stop. |
| `Enter` or `Space` on a card | Open that film. |
| `Escape` | Close the sort and filter sheet, and the download-options sheet. |

## Film (detail view)

| Key | Does |
| --- | --- |
| `I` | Set **Start** at the playhead (the same as tapping Set Start). |
| `O` | Set **End** at the playhead. |
| `←` / `→` | Nudge **Start** by 1 second. With `Shift`, 10 seconds. |
| `Alt+←` / `Alt+→` | Nudge **End** (with `Shift`, 10 seconds). |
| `Space` | Play or pause, when focus is not on a button. |
| `Enter` | Export the clip, when focus is not on a button. |
| `Escape` | Back to the library; focus returns to the card the film was opened from. |

Opening a film parks focus on **Back**, so the first `Tab` goes forward into the
film rather than to a card hidden behind it.

## Tabs (Moments / Lines)

The two tabs are one tab stop (the ARIA pattern: the chosen tab is
`tabindex="0"`, the other `-1`).

| Key | Does |
| --- | --- |
| `←` / `→` | Move to the other tab and switch to it. |
| `Home` / `End` | Jump to the first or last available tab. |
| `Enter` / `Space` | Choose the focused tab (native button behaviour). |

Arrow keys on a tab belong to the tab row and never nudge the selection.

## Time fields (Start / End)

Type the time as digits, then `Enter` commits and leaves the field; leaving the
field commits too.

| You type | It means |
| --- | --- |
| `12.5` | 12.5 seconds |
| `5` | 5 seconds |
| `10525` | 1:05.25 (five or more digits: the last two are hundredths) |
| `7525` | 75 min 25 s (three or four digits: the last two are seconds) |
| `1:05.25` | 1:05.25 (colon form, `H:MM:SS.ss` up to three parts) |

Out of range or out of order values are refused with a sentence next to the
field ("End must be after Start") and the field keeps the old time.

## Focus

`:focus-visible` draws a 2px accent outline, 2px outside the control, on every
button, link, field and card. The search field draws its focus state on the
wrapper (a ring around the whole field), so it does not double up. Pointer taps
do not show the outline, only keyboard focus does.
