"""Session timing — the rhythm a real web service answers in.

A flat, machine-regular answer rate is the one thing a traffic analyser reads as
something machine-generated. Real services answer in **bursts**: a page load is a handful of quick
responses (HTML, CSS, JS, icons), then the reader looks at the page and the
server goes quiet for a second or two, then the next page load.

This module models that rhythm explicitly:

    burst of N quick answers  ->  quiet window (seeded, persona-shaped)  ->  repeat

and adds the details that make a latency histogram look like a real service
rather than a generator:

  * log-normal per-answer delay (mostly fast, a thin slow tail)
  * an occasional "slow" answer (a heavy query, a cold cache) that a real API
    produces a few percent of the time
  * a per-install median and sigma, seeded from the identity, so two
    deployments do not share a latency distribution

It is deliberately small and pure-Python (no threads, no I/O): the caller
decides what to do with the number. The single mutable piece of state is a
per-process answer counter, which is what makes the burst/quiet alternation
happen.
"""
import math
import os
import random
import threading
import time

# every Nth answer starts the quiet window (a burst ends). The quiet window is
# drawn from the persona's burst tuple → this is the fallback when the persona
# is unavailable.
_DEFAULT_QUIET = (2.0, 8.0)      # seconds between page loads (medium persona)
_DEFAULT_MEDIAN_MS = 55.0
_DEFAULT_SIGMA = 0.45


def _persona_burst():
    """(quiet_lo, quiet_hi) from the install's persona, or the default."""
    try:
        import sys
        # wave/timing.py -> the package's parent (repo root, or /opt in the
        # container); one dirname too many pointed at the parent of that
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for p in (root, "/opt"):
            if p not in sys.path:
                sys.path.insert(0, p)
        from wave.personas import PERSONAS, traffic_of
        site = int(os.environ.get("WAVE_SITE", "0") or 0) % len(PERSONAS)
        b = traffic_of(PERSONAS[site]).get("burst") or ()
        if len(b) >= 5:
            return float(b[3]), float(b[4])
    except Exception:
        pass
    return _DEFAULT_QUIET


def _edge_or_persona_quiet():
    """The quiet window this install's edge profile chose.

    identity.py exports WAVE_EDGE_QUIET_LO/HI, already narrowed to the
    product's own family (a chat app pauses 1.5-6 s, a media product 4-16 s).
    When they are absent the persona tuple is the fallback, so a helper that
    runs without the identity still gets a sensible rhythm.
    """
    try:
        lo = float(os.environ.get("WAVE_EDGE_QUIET_LO") or 0)
        hi = float(os.environ.get("WAVE_EDGE_QUIET_HI") or 0)
        if 0.2 <= lo < hi <= 40:
            return lo, hi
    except (TypeError, ValueError):
        pass
    return _persona_burst()


class Timing:
    """One process-wide answer rhythm (thread-safe counter)."""

    def __init__(self, median_ms=None, sigma=None, quiet=None, burst_every=None):
        def _f(v, fb, lo, hi):
            if isinstance(v, bool):
                return fb      # True is not a 1 ms median / burst_every=1
            try:
                x = float(v)
            except (TypeError, ValueError):
                return fb
            # float("nan")/float("inf") parse fine from env values, and
            # max/min with NaN silently yielded the clamp ceiling (a 500 ms
            # median, burst_every=100) instead of the fallback
            if not math.isfinite(x):
                return fb
            return max(lo, min(hi, x))
        # the install identity exports the per-deploy values (WAVE_API_LATENCY_MS /
        # WAVE_API_SIGMA / WAVE_API_BURST_EVERY); the older WAVE_API_JITTER_MS and
        # WAVE_API_BURSTY names still work as explicit overrides.
        def _env(*names):
            # a whitespace-only value is "not set" (deploy panels pass it for
            # unset vars): " " is truthy, so it used to shadow the real
            # WAVE_API_LATENCY_MS / WAVE_API_BURST_EVERY and then fail float()
            for n in names:
                v = os.environ.get(n)
                if v and v.strip():
                    return v
            return None
        self.median = _f(median_ms if median_ms is not None else
                         (_env("WAVE_API_JITTER_MS", "WAVE_API_LATENCY_MS")
                          or _DEFAULT_MEDIAN_MS),
                         _DEFAULT_MEDIAN_MS, 0, 500) / 1000.0
        self.sigma = _f(sigma if sigma is not None else
                        (_env("WAVE_API_SIGMA") or _DEFAULT_SIGMA),
                        _DEFAULT_SIGMA, 0.05, 1.0)
        try:
            _q = tuple(quiet) if quiet else _edge_or_persona_quiet()
        except TypeError:
            _q = _edge_or_persona_quiet()
        if len(_q) < 2:             # a 1-tuple used to raise IndexError here
            _q = _edge_or_persona_quiet()
        # a quiet window is drawn in SECONDS (1.5-16 s for a real product);
        # next_delay() caps the total answer delay at 1 s regardless (see
        # there: the sleep runs inside a bounded worker pool).
        _lo, _hi = _f(_q[0], 2.0, 0.2, 20.0), _f(_q[1], 8.0, 0.2, 40.0)
        self.quiet = (min(_lo, _hi), max(_lo, _hi))
        self.burst_every = int(_f(burst_every if burst_every is not None else
                                  (_env("WAVE_API_BURSTY", "WAVE_API_BURST_EVERY") or 6), 6, 0, 100))
        self._n = 0
        self._lock = threading.Lock()
        self._rnd = random.Random()

    def next_delay(self):
        """Seconds to wait before this answer (0 = answer at once)."""
        # the burst counter advances on EVERY answer, so a zero median (jitter
        # switched off) still keeps the burst/quiet rhythm
        with self._lock:
            self._n += 1
            n = self._n
        d = 0.0
        m = max(0.0, self.median)
        # random.Random.gauss keeps a cached second value; concurrent handler
        # threads drawing at once can interleave that cache, so draw under lock
        with self._lock:
            if m > 0:
                d = min(0.6, m * math.exp(self._rnd.gauss(0, self.sigma)))
                # the occasional slow answer: a real service has a thin tail of slow
                # responses (a cold cache, a heavy query). 2-4% of answers.
                if self._rnd.random() < 0.03:
                    d += self._rnd.uniform(0.08, 0.22)
            # a burst ends every N answers: the reader is looking at the page
            if self.burst_every > 0 and n % self.burst_every == 0:
                d += self._rnd.uniform(self.quiet[0], self.quiet[1])
        # Hard ceiling on the TOTAL delay: the caller (wave/api/server.py
        # send()) sleeps synchronously inside one of only 16 pool workers,
        # so a multi-second quiet window (edge profiles draw 1.2-16 s, every
        # burst_every-th answer) parks that worker for the whole pause and a
        # panel refresh can queue behind several of them at once. The quiet
        # draw still shapes which answers are slow; it just cannot hold a
        # worker for more than a second.
        return min(d, 1.0)

    def sleep(self):
        d = self.next_delay()
        if d > 0:
            time.sleep(d)
        return d

    def reset(self):
        with self._lock:
            self._n = 0


# the process-wide instance the HTTP handler uses (built lazily, so importing
# this module in a test does not read the persona or touch the clock)
_DEFAULT = None
_DEFAULT_LOCK = threading.Lock()


def default():
    global _DEFAULT
    if _DEFAULT is None:
        with _DEFAULT_LOCK:
            if _DEFAULT is None:
                _DEFAULT = Timing()
    return _DEFAULT
