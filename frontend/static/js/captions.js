/**
 * Client-side mirror of the caption timing rules in backend/captions.py.
 *
 * The editor preview has to show what the burn will draw: the same word
 * groups, the same entry-relative timing, the same no-overlap sequencing and
 * the same karaoke centisecond split. It duplicates the rules on purpose (the
 * preview must answer instantly while the user edits options, with no
 * request), and tests/test_caption_parity.py runs both implementations over a
 * fixed set of entries so they cannot drift apart silently.
 *
 * Pure functions only: nothing here touches the DOM.
 */

export var CAPTION_MIN_DISPLAY = 0.40;   // shortest chunk worth reading
export var CAPTION_MIN_VISIBLE = 0.12;   // last resort so no chunk is zero-length
export var CAPTION_CHUNK_GAP = 0.02;     // air between chunks that had to be pushed

/** The cues that overlap the clip range, clipped and offset to clip time. */
export function clipCaptionEntries(lines, startSec, endSec) {
  var out = [];
  for (var i = 0; i < lines.length; i++) {
    var e = lines[i];
    if (e.end <= startSec || e.start >= endSec) continue;
    var s = Math.max(e.start, startSec) - startSec;
    var eEnd = Math.min(e.end, endSec) - startSec;
    if (eEnd - s >= 0.1) out.push({ start: s, end: eEnd, text: e.text });
  }
  return out;
}

function wordGroups(words, size) {
  size = Math.max(1, size);
  var n = Math.max(1, Math.ceil(words.length / size));
  var base = Math.floor(words.length / n);
  var extra = words.length % n;
  var groups = [];
  var cursor = 0;
  for (var g = 0; g < n; g++) {
    var take = base + (g < extra ? 1 : 0);
    if (take) groups.push(words.slice(cursor, cursor + take));
    cursor += take;
  }
  return groups;
}

/**
 * Split entries into word-group chunks: {start, end, words}.
 *
 * `words` is upper-cased, matching the burn. Mirrors captions.chunk_entries:
 * split proportionally to word count, re-balance when a group would flash
 * shorter than CAPTION_MIN_DISPLAY, then sequence so no two chunks overlap.
 */
export function chunkEntries(entries, wordsPerChunk) {
  var chunks = [];
  for (var i = 0; i < entries.length; i++) {
    var entry = entries[i];
    var words = String(entry.text || "").split(/\s+/).filter(function(w) { return w.length > 0; });
    if (!words.length) continue;
    var totalWords = words.length;
    var duration = Math.max(entry.end - entry.start, 0);

    var groups = wordGroups(words, wordsPerChunk);
    if (groups.length > 1 && duration / groups.length < CAPTION_MIN_DISPLAY) {
      var want = Math.max(1, Math.floor(duration / CAPTION_MIN_DISPLAY));
      var perGroup = Math.ceil(totalWords / want);
      groups = wordGroups(words, Math.max(wordsPerChunk, perGroup));
    }

    var cursor = 0;
    for (var g = 0; g < groups.length; g++) {
      var group = groups[g];
      var fracStart = cursor / totalWords;
      var fracEnd = Math.min((cursor + group.length) / totalWords, 1.0);
      cursor += group.length;
      chunks.push({
        start: entry.start + fracStart * duration,
        end: entry.start + fracEnd * duration,
        words: group.map(function(w) { return w.toUpperCase(); }),
      });
    }
  }
  sequenceChunks(chunks);
  return chunks;
}

/** Sort by start and push overlapping chunks forward, never backwards. */
export function sequenceChunks(chunks) {
  chunks.sort(function(a, b) { return a.start - b.start; });
  var prevEnd = null;
  for (var i = 0; i < chunks.length; i++) {
    var c = chunks[i];
    var start = c.start;
    if (prevEnd !== null && start < prevEnd) start = prevEnd + CAPTION_CHUNK_GAP;
    var end = c.end;
    if (end <= start) end = start + CAPTION_MIN_VISIBLE;
    c.start = start;
    c.end = end;
    prevEnd = end;
  }
  return chunks;
}

function roundHalfUp(x) {
  return Math.floor(x + 0.5);
}

/**
 * Centisecond \k durations for one chunk's words, proportional to word length.
 * Mirrors captions.karaoke_durations (same half-up rounding on cumulative
 * boundaries, so the parts sum to the chunk length exactly).
 */
export function karaokeDurations(words, duration) {
  var totalCs = Math.max(0, roundHalfUp(duration * 100));
  var weights = words.map(function(w) { return Math.max(1, w.length); });
  var totalW = 0;
  for (var j = 0; j < weights.length; j++) totalW += weights[j];
  if (!totalW) totalW = 1;
  var out = [];
  var done = 0;
  var running = 0;
  for (var i = 0; i < weights.length; i++) {
    running += weights[i];
    var end = (i === weights.length - 1)
      ? totalCs
      : roundHalfUp(totalCs * running / totalW);
    out.push(Math.max(0, end - done));
    done = end;
  }
  return out;
}

/**
 * Seconds at which each word of a reveal chunk starts.
 * Mirrors captions._reveal_start_times: the karaoke split (proportional to
 * word length) compressed into the first REVEAL_SPAN of the chunk, so the last
 * word is never left flashing for a frame at the end.
 */
export var REVEAL_SPAN = 0.65;

export function wordStartTimes(words, duration) {
  var ds = karaokeDurations(words, duration);
  var out = [];
  var acc = 0;
  for (var i = 0; i < ds.length; i++) {
    // acc is centiseconds: x10 -> ms, scaled, rounded half-up to the ms
    out.push(Math.floor(acc * 10 * REVEAL_SPAN + 0.5) / 1000);
    acc += ds[i];
  }
  return out;
}

/**
 * Per-word sweep progress for the karaoke look at `t` seconds into a chunk.
 * libass \kf fills each word left-to-right across its own window: 0 before the
 * window, 1 after it, linear inside it. The preview paints the same gradient.
 */
export function karaokeProgress(words, duration, t) {
  var ds = karaokeDurations(words, duration);
  var out = [];
  var acc = 0;
  for (var i = 0; i < ds.length; i++) {
    var w0 = acc / 100;
    var w1 = (acc + ds[i]) / 100;
    acc += ds[i];
    if (t <= w0) out.push(0);
    else if (t >= w1) out.push(1);
    else out.push((t - w0) / Math.max(w1 - w0, 1e-6));
  }
  return out;
}
