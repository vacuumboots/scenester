# UI vocabulary: what the editor says to someone who is not an editor

Owner rule: the person this tool is for is not a film editor. Developer
vocabulary belongs in code, logs, the API and these docs; the phone editor
says what a control does in plain words. The code keeps the old names
(`beats`, `_cutRanges`, `preset`, `in`/`out` marks, the `beat` API), so every
row below is a UI string change only.

| Code / docs call it | The editor used to say | The editor says now |
|---|---|---|
| beat index, beats | Beats, beat index, "98 beats · median 50s", "Build beat index" | Moments, "98 moments · about 50s apart", "Scan for moments (about 60 min)" |
| beat filter | With beats / No beats | Scanned / Not scanned |
| camera cuts | "its camera cuts become tappable" | "its scene changes become places you can tap" |
| preset 0 / free mode | Free, "free" as the length | Any, "any length" |
| start mark | IN | Start |
| end mark | OUT | End |
| frame nudge | −1f / +1f | −1 frame / +1 frame |
| cut tray, ranges | "Cut · 0 ranges", "+ Add current range", "Cut cleared" | "Clip · 0 parts", "+ Add this part", "Clip cleared" |
| cut ranges add | "Add selected lines to cut" | "Add the ticked lines to the clip" |
| clip status | "Cut: 2 ranges · 12.0s", "Cutting 2 ranges (12.0s)..." | "Clip: 2 parts · 12.0s", "Joining 2 parts (12.0s)..." |
| beat tap readout | "Beat 17:21 → 18:09 · 46.8s · IN and OUT set" | "Moment 17:21 → 18:09 · 46.8s · start and end set" |
| add this beat | "Add this beat to the cut" | "Add this moment to the clip" |
| remove a range | "Remove range 2 from the cut" | "Remove part 2 from the clip" |

Kept as they were: "Export clip", "Strip", "Lines", "No subtitles", "Set
Start"/"Set End", the export length on the button ("Export clip · 15.0s").

Not renamed in the code, on purpose: the API (`/api/beats/...`), the database
and cache file names, the log messages (`beats.built`, `cuts.*`) and the
skill/reference docs all keep the original terms, because those are read by
whoever maintains the tool, not by the person clipping a film.
