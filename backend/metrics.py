"""
The Prometheus scrape: counters, histograms and the text they render to.

GET /metrics with no exporter and no dependency: Prometheus text format is
string formatting, and every number below is already counted somewhere in the
process. No label is derived from a media id, a filename or a query string:
the library is 2,107 films and a label per title is a cardinality bomb. Labels
are bounded enums only (tier, cache, route, status).
"""

import time

import config

S_BUCKETS = (1, 2, 5, 10, 20, 30, 60, 120, 300, 600)
Q_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 15, 60)


class Histogram:
    """Per-bucket counts plus count and sum, rendered cumulatively at scrape."""

    __slots__ = ("edges", "counts", "count", "total")

    def __init__(self, edges):
        self.edges = tuple(edges)
        self.counts = [0] * len(self.edges)
        self.count = 0
        self.total = 0.0

    def observe(self, value: float) -> None:
        self.count += 1
        self.total += value
        for i, edge in enumerate(self.edges):
            if value <= edge:
                self.counts[i] += 1
                return


MET_HTTP = {}          # route -> _Histogram
MET_HTTP_TOTAL = {}    # (route, status) -> int
MET_CLIP_S = {}        # tier -> _Histogram
MET_CLIP_TOTAL = {}    # (tier, result) -> int
MET_CLIP_WAIT = Histogram(Q_BUCKETS)
MET_FRAME_S = Histogram(S_BUCKETS)
MET_FRAME_TOTAL = {}   # result -> int
MET_CACHE = {}         # (name, result) -> int
MET_BEAT_S = Histogram(S_BUCKETS)
MET_BEAT_TOTAL = {}    # result -> int
MET_STARTED = time.time()
# Depth, not just concurrency. The semaphores bound execution and say nothing
# about how many requests are parked behind them, which is the number that
# explains a client sitting at 0% with no ETA.
CLIP_WAITING = 0
CLIP_RUNNING = 0


def met_inc(table: dict, key) -> None:
    table[key] = table.get(key, 0) + 1


def met_hist(table: dict, key, edges) -> Histogram:
    hist = table.get(key)
    if hist is None:
        hist = table[key] = Histogram(edges)
    return hist


def metric_line(name: str, labels: str, value) -> str:
    return f"{name}{{{labels}}} {value}" if labels else f"{name} {value}"


def render_histogram(out: list, name: str, labels: str, hist: Histogram) -> None:
    """Prometheus histograms are cumulative; the buckets are stored exclusive."""
    cumulative = 0
    for edge, count in zip(hist.edges, hist.counts, strict=True):
        cumulative += count
        inner = f'le="{edge}"' + (f",{labels}" if labels else "")
        out.append(metric_line(name + "_bucket", inner, cumulative))
    inf = 'le="+Inf"' + (f",{labels}" if labels else "")
    out.append(metric_line(name + "_bucket", inf, hist.count))
    out.append(metric_line(name + "_sum", labels, round(hist.total, 4)))
    out.append(metric_line(name + "_count", labels, hist.count))


def route_label(path: str) -> str:
    """Bounded route label: /api/frame/1234 becomes /api/frame."""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "/"
    if parts[0] == "api" and len(parts) > 1:
        return "/api/" + parts[1]
    if parts[0] == "static":
        return "/static"
    return "/" + parts[0]


clips_bytes_cache = {"value": 0, "ts": 0.0}


def clips_dir_bytes() -> int:
    """Bytes in the clips directory, cached for a minute.

    A scrape every 15 seconds must never become the load it is measuring, and
    this directory is where the disk pressure shows up (the media volume is at
    95%).
    """
    now = time.time()
    if now - clips_bytes_cache["ts"] > 60:
        total = 0
        try:
            for entry in config.CLIPS_DIR.iterdir():
                try:
                    if entry.is_file():
                        total += entry.stat().st_size
                except OSError:
                    continue
        except OSError:
            pass
        clips_bytes_cache.update(value=total, ts=now)
    return clips_bytes_cache["value"]



def render(beat_queue_depth: int) -> str:
    """The full Prometheus text: every series this process exports.

    `beat_queue_depth` is passed in rather than read from the beats routes so
    the scrape stays a function of the tables here plus that one gauge.
    """
    out: list[str] = []

    out.append("# HELP scenester_info Build information; the value is always 1.")
    out.append("# TYPE scenester_info gauge")
    out.append(metric_line("scenester_info", f'version="{config.APP_VERSION}"', 1))

    out.append("# TYPE scenester_uptime_seconds gauge")
    out.append(metric_line("scenester_uptime_seconds", "",
                            round(time.time() - MET_STARTED, 1)))

    # Encode admission. waiting is the number of requests parked behind
    # CLIP_CONCURRENCY; before this existed, a queued export showed 0% with no
    # explanation because the semaphore was acquired inside the task.
    out.append("# TYPE scenester_clip_queue_depth gauge")
    out.append(metric_line("scenester_clip_queue_depth", "", CLIP_WAITING))
    out.append("# TYPE scenester_clip_running gauge")
    out.append(metric_line("scenester_clip_running", "", CLIP_RUNNING))
    out.append("# TYPE scenester_clip_concurrency gauge")
    out.append(metric_line("scenester_clip_concurrency", "", config.CLIP_CONCURRENCY))

    out.append("# TYPE scenester_clip_seconds histogram")
    out.append("# HELP scenester_clip_seconds Encode wall time by encoder tier.")
    for tier, hist in sorted(MET_CLIP_S.items()):
        render_histogram(out, "scenester_clip_seconds", f'tier="{tier}"', hist)

    out.append("# TYPE scenester_clip_wait_seconds histogram")
    out.append("# HELP scenester_clip_wait_seconds Accepted to a free slot.")
    render_histogram(out, "scenester_clip_wait_seconds", "", MET_CLIP_WAIT)

    out.append("# TYPE scenester_clip_total counter")
    for (tier, result), n in sorted(MET_CLIP_TOTAL.items()):
        out.append(metric_line("scenester_clip_total",
                                f'tier="{tier}",result="{result}"', n))

    out.append("# TYPE scenester_frame_seconds histogram")
    out.append("# HELP scenester_frame_seconds Frame extraction wall time.")
    render_histogram(out, "scenester_frame_seconds", "", MET_FRAME_S)
    out.append("# TYPE scenester_frame_total counter")
    for result, n in sorted(MET_FRAME_TOTAL.items()):
        out.append(metric_line("scenester_frame_total", f'result="{result}"', n))

    out.append("# TYPE scenester_cache_total counter")
    for (name, result), n in sorted(MET_CACHE.items()):
        out.append(metric_line("scenester_cache_total",
                                f'cache="{name}",result="{result}"', n))

    out.append("# TYPE scenester_beat_scan_seconds histogram")
    render_histogram(out, "scenester_beat_scan_seconds", "", MET_BEAT_S)
    out.append("# TYPE scenester_beat_scan_total counter")
    for result, n in sorted(MET_BEAT_TOTAL.items()):
        out.append(metric_line("scenester_beat_scan_total",
                                f'result="{result}"', n))
    out.append("# TYPE scenester_beat_queue_depth gauge")
    # One scan runs at a time (BEAT_CONCURRENCY=1), so everything else in the
    # job table is waiting.
    out.append(metric_line("scenester_beat_queue_depth", "", beat_queue_depth))

    out.append("# TYPE scenester_http_seconds histogram")
    for route, hist in sorted(MET_HTTP.items()):
        render_histogram(out, "scenester_http_seconds", f'route="{route}"', hist)
    out.append("# TYPE scenester_http_total counter")
    for (route, status), n in sorted(MET_HTTP_TOTAL.items()):
        out.append(metric_line("scenester_http_total",
                                f'route="{route}",status="{status}"', n))

    out.append("# TYPE scenester_clips_bytes gauge")
    out.append(metric_line("scenester_clips_bytes", "", clips_dir_bytes()))
    return "\n".join(out) + "\n"
