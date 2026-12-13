#!/usr/bin/env python3
"""
HeadMouse - control your Mac cursor with your head, using the webcam + mic.

  Move head ............ moves the cursor, like a trackpad
  Eyebrows up .......... left click
  Fast double blink .... double left click
  Smile ................ right click
  Hand clap ............ pause / resume tracking

Preview window keys:
  [ / ]  slower / faster cursor        - / =  steadier / more responsive
  r reset   p pause/resume   q or ESC quit
"""

import math
import os
import sys
import threading
import time
import urllib.request
from collections import deque

project_venv = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv")
venv_python = os.path.join(project_venv, "bin", "python")
if (__name__ == "__main__" and os.path.isfile(venv_python)
        and os.path.realpath(sys.prefix) != os.path.realpath(project_venv)):
    print(f"Using project virtual environment: {venv_python}", flush=True)
    os.execv(venv_python, [venv_python, os.path.abspath(__file__), *sys.argv[1:]])

import numpy as np

# ----------------------------------------------------------------------------
# SETTINGS - tweak these while testing
# ----------------------------------------------------------------------------
CAMERA_INDEX = 0            # 0 = built-in webcam; try 1 for an external one
SHOW_PREVIEW = True         # needed for the keys and for tuning

# --- Cursor feel (trackpad style) -------------------------------------------
# The cursor moves by (head turn in degrees) x (gain in pixels per degree).
# The gain depends on how fast you turn, like trackpad acceleration: slow,
# careful turns give fine control; quick turns travel far.
# You can change SENSITIVITY and SMOOTH_MIN_CUTOFF live with [ ] and - =.
SENSITIVITY = 1.0           # overall speed multiplier
SENS_Y = 1.0                # extra vertical multiplier (raise if up/down needs too much head movement)
GAIN_SLOW = 20.0            # px per degree for slow, careful turns (on a 1440 px wide screen)
GAIN_FAST = 90.0            # px per degree the gain climbs towards on fast sweeps
SPEED_SLOW = 8.0            # deg/s: at or below this the slow gain applies
SPEED_RISE = 60.0           # deg/s above SPEED_SLOW over which the gain climbs most of the way
                            # (smaller = the cursor speeds up sooner)
NOISE_GATE_LOW = 1.5        # deg/s: slower head motion is ignored (camera noise, sway)
NOISE_GATE_HIGH = 5.0       # deg/s: head motion counts fully above this

# Steadiness. Head angle is smoothed with a One Euro filter: very steady when
# you hold still, almost no lag when you move.
SMOOTH_MIN_CUTOFF = 1.2     # Hz. Lower = steadier at rest. Higher = more responsive
                            # (tightens automatically if your camera is noisy)
SMOOTH_BETA = 0.15          # higher = less lag during fast moves
SMOOTH_D_CUTOFF = 4.0       # Hz, speed-estimate smoothing inside the filter
SMOOTH_SPEED_FLOOR = 12.0   # deg/s: head speeds below this (camera noise) don't loosen the filter
SPEED_SMOOTH = 0.03         # seconds, smoothing of the speed that picks the gain

# Rest hold. Camera noise would otherwise creep the cursor around while you
# hold still. The program measures how noisy your camera is (it adapts to
# lighting by itself) and holds the cursor still inside that small noise zone.
# The zone shrinks to nothing as soon as you move, so moves are not delayed.
HOLD_K = 1.1                # bigger = steadier at rest, but slightly stickier starts
HOLD_MIN = 0.15             # degrees, smallest hold zone
HOLD_MAX = 1.5              # degrees, largest hold zone
HOLD_FADE_LOW = 10.0        # deg/s: hold zone starts shrinking above this head speed
HOLD_FADE_HIGH = 25.0       # deg/s: hold zone is gone above this head speed

# Output: the camera gives ~30 updates/s; the cursor is moved OUTPUT_HZ times/s
# so it glides instead of stepping.
OUTPUT_HZ = 120
OUTPUT_TAU = 0.025          # seconds. Lower = snappier, higher = silkier

MAX_STEP_DEG = 12.0         # ignore one-frame jumps bigger than this (tracking glitches)
NOSE_PROTRUSION = 0.40      # converts face landmarks to degrees. If cursor speed feels
                            # off on a different face, use [ ] or SENSITIVITY instead.
INVERT_X = False            # flip if the cursor moves the wrong way left/right
INVERT_Y = False            # flip if the cursor moves the wrong way up/down

# Left click: eyebrows up (both brows). Blendshape scores are 0.0 - 1.0
BROW_ON = 0.40              # brow-raise score needed (see the brow bar)
BROW_OFF = 0.20             # must relax below this before the next click
BROW_HOLD = 0.12            # seconds the brows must stay raised
BROW_LOOKBACK = 0.35        # click lands where the cursor was this long ago

# Double left click: fast double blink (both eyes)
BLINK_ON = 0.55             # eye-closure score that counts as "closed"
BLINK_OFF = 0.30            # must open past this to finish the blink
BLINK_MIN_CLOSED = 0.06     # seconds; shorter closures are sensor noise
BLINK_MAX_CLOSED = 0.45     # seconds; longer closures are ignored
BLINK_GAP_MIN = 0.12        # seconds between the starts of the two blinks
BLINK_GAP_MAX = 0.50        # "fast": both blinks within this time
BLINK_LOOKBACK = 0.12       # click lands where the cursor was this long before blink 1

# Right click: smile (a clear, relaxed smile is enough)
SMILE_ON = 0.35             # smile score needed (see the smile bar)
SMILE_OFF = 0.18            # must relax below this before the next click
SMILE_HOLD = 0.20           # seconds the smile must be held
SMILE_LOOKBACK = 0.40       # click lands where the cursor was this long ago

CLICK_COOLDOWN = 0.5        # minimum seconds between clicks

# The cursor pauses briefly when a click gesture is about to fire, so the
# gesture doesn't drag it off the target. This is only when the expression is
# close to its trigger level, so normal head movement (which also raises your
# brows or narrows your eyes a little) is never blocked.
FREEZE_RATIO = 0.80         # freeze at this fraction of the trigger level
FREEZE_AFTER = 0.10         # seconds to stay frozen after the face relaxes

# Clap to pause / resume (uses the microphone)
CLAP_ENABLED = True
CLAP_COUNT = 1              # set to 2 for a double clap if you get false triggers
CLAP_WINDOW = 0.8           # seconds allowed between claps when CLAP_COUNT > 1
CLAP_MIN_LEVEL = 0.06       # loudness needed (see the mic bar in the preview)
CLAP_RATIO = 6.0            # must also be this many times louder than the room
TOGGLE_COOLDOWN = 1.0       # minimum seconds between pause/resume toggles
CLAP_SAMPLE_RATE = 16000
CLAP_BLOCK = 256            # samples per audio block (16 ms)

# Head shake to pause/resume (off by default; the clap does this now)
SHAKE_ENABLED = False
SHAKE_AMP = 8.0             # degrees per swing
SHAKE_REVERSALS = 3
SHAKE_WINDOW = 1.4
SHAKE_COOLDOWN = 2.0
# ----------------------------------------------------------------------------

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/"
             "face_landmarker/float16/1/face_landmarker.task")
MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "face_landmarker.task")


def ensure_model():
    if os.path.exists(MODEL_PATH):
        return
    print("Downloading face model (one time, ~4 MB)...")
    urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
    print("Done.")


# ----------------------------------------------------------------------------
# Pointer maths (no camera or screen needed, so it can be tested on its own)
# ----------------------------------------------------------------------------
class OneEuro:
    """Adaptive low-pass filter: very steady when still, responsive when moving."""

    def __init__(self, min_cutoff=1.0, beta=0.0, d_cutoff=1.0, d_floor=0.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.d_floor = d_floor      # speeds below this don't raise the cutoff
        self.x = None
        self.dx = 0.0
        self.t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.x is None:
            self.x, self.t, self.dx = x, t, 0.0
            return x
        dt = max(t - self.t, 1e-3)
        self.t = t
        dx = (x - self.x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * max(abs(self.dx) - self.d_floor, 0.0)
        a = self._alpha(cutoff, dt)
        self.x = a * x + (1 - a) * self.x
        return self.x

    def reset(self):
        self.x = None
        self.dx = 0.0


def smoothstep(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)


def accel_gain(speed, noise_scale=1.0):
    """Pixels of cursor travel per degree of head turn, for a head speed in deg/s
    (before sensitivity and screen-size scaling). Smooth everywhere: a soft noise
    gate at the bottom, then a gain that rises from GAIN_SLOW to GAIN_FAST.
    noise_scale > 1 widens the gate for a noisier camera."""
    lo, hi = NOISE_GATE_LOW * noise_scale, NOISE_GATE_HIGH * noise_scale
    gate = smoothstep((speed - lo) / (hi - lo))
    k = 1.0 - math.exp(-max(speed - SPEED_SLOW, 0.0) / SPEED_RISE)
    return gate * (GAIN_SLOW + (GAIN_FAST - GAIN_SLOW) * k)


def to_degrees(yaw_u, pitch_u):
    """Convert the face-landmark head signals (units of eye distance) to
    approximate degrees of head turn (right and down are positive)."""
    p = NOSE_PROTRUSION
    yaw = math.degrees(math.asin(max(-0.9, min(0.9, yaw_u / p))))
    pitch = math.degrees(pitch_u / p)
    return yaw, pitch


class HeadPointer:
    """Turns a stream of head angles into cursor movement, trackpad style.
    update() returns how many pixels the cursor should move for this frame."""

    def __init__(self, screen_w):
        self.scale = screen_w / 1440.0
        self.sens = SENSITIVITY
        self.cutoff_base = SMOOTH_MIN_CUTOFF
        self.f_yaw = OneEuro(SMOOTH_MIN_CUTOFF, SMOOTH_BETA, SMOOTH_D_CUTOFF,
                             SMOOTH_SPEED_FLOOR)
        self.f_pitch = OneEuro(SMOOTH_MIN_CUTOFF, SMOOTH_BETA, SMOOTH_D_CUTOFF,
                               SMOOTH_SPEED_FLOOR)
        self.reset()

    def set_cutoff(self, hz):
        self.cutoff_base = hz

    def _apply_cutoff(self):
        """A noisier camera gets more smoothing at rest (never less)."""
        n = max(self.noise_deg(), 0.05)
        c = self.cutoff_base * min(max((0.5 / n) ** 1.5, 0.35), 1.0)
        # camera noise also looks like head speed (about 24 deg/s per degree of
        # noise), so the filter must not loosen up for speeds at that level
        floor = min(max(SMOOTH_SPEED_FLOOR * n / 0.5, 6.0), 45.0)
        for f in (self.f_yaw, self.f_pitch):
            f.min_cutoff = c
            f.d_floor = floor

    def reset(self):
        self.f_yaw.reset()
        self.f_pitch.reset()
        self.prev = None
        self.last_raw = None
        self.raw2 = deque(maxlen=2)          # last two raw samples (for noise estimate)
        self.rejects = 0
        self.speed = 0.0                     # speed that picks the gain
        self.vf = 0.0                        # speed of the filtered head angle
        self.cx = self.cy = None             # angle the cursor has followed so far
        self.noise_mad = 1.0                 # start by assuming ~0.5 deg camera noise
        self.yaw = None
        self.pitch = None

    def noise_deg(self):
        """Estimated camera noise (degrees, standard deviation)."""
        return 0.5116 * self.noise_mad

    def hold_radius(self):
        """Size of the rest-hold zone in degrees."""
        return min(max(HOLD_K * self.noise_deg(), HOLD_MIN), HOLD_MAX)

    def noise_scale(self):
        """1.0 for a clean camera, bigger for a noisy one. Camera noise looks like
        head speed (in proportion), so the speed thresholds are scaled with it."""
        return max(1.0, self.noise_deg() / 0.5)

    def _track_noise(self, t, yaw_deg, pitch_deg):
        """Estimate camera noise from the jitter between neighbouring frames
        (second difference), only while the head is nearly still."""
        h = self.raw2
        if len(h) == 2 and self.prev is not None and self.vf < 12.0 * self.noise_scale():
            d2 = (abs(yaw_deg - 2 * h[1][0] + h[0][0])
                  + abs(pitch_deg - 2 * h[1][1] + h[0][1])) / 2.0
            a = 1.0 - math.exp(-max(t - self.prev[2], 1e-3) / 1.5)
            self.noise_mad += a * (min(d2, 6.0) - self.noise_mad)
        h.append((yaw_deg, pitch_deg))

    def update(self, t, yaw_deg, pitch_deg):
        # Reject one-frame tracking glitches before they reach the filter. If the
        # jump persists for 3 frames it was real, so lock on to the new angle.
        if self.last_raw is not None:
            jump = math.hypot(yaw_deg - self.last_raw[0], pitch_deg - self.last_raw[1])
            if jump > MAX_STEP_DEG:
                if self.rejects < 2:
                    self.rejects += 1
                    return 0.0, 0.0
                self.reset()
        self.rejects = 0
        self.last_raw = (yaw_deg, pitch_deg)
        self._track_noise(t, yaw_deg, pitch_deg)
        self._apply_cutoff()
        ya = self.f_yaw(yaw_deg, t)
        pa = self.f_pitch(pitch_deg, t)
        self.yaw, self.pitch = ya, pa
        prev, self.prev = self.prev, (ya, pa, t)
        if prev is None:
            self.cx, self.cy = ya, pa
            return 0.0, 0.0
        dt = t - prev[2]
        if dt <= 0.0 or dt > 0.25:           # camera stalled: don't jump
            self.speed = 0.0
            self.cx, self.cy = ya, pa
            return 0.0, 0.0

        # Rest hold: ignore head motion inside a small zone around where the
        # cursor last followed, unless the head is clearly moving.
        vinst = math.hypot(ya - prev[0], pa - prev[1]) / dt
        self.vf += (1.0 - math.exp(-dt / 0.06)) * (vinst - self.vf)
        ns = self.noise_scale()
        fade = smoothstep((self.vf - HOLD_FADE_LOW * ns)
                          / ((HOLD_FADE_HIGH - HOLD_FADE_LOW) * ns))
        r = self.hold_radius() * (1.0 - fade)
        ex, ey = ya - self.cx, pa - self.cy
        e = math.hypot(ex, ey)
        if e <= r:
            dyaw = dpitch = 0.0
        else:
            k = (e - r) / e
            dyaw, dpitch = ex * k, ey * k
            self.cx += dyaw
            self.cy += dpitch
        step = math.hypot(dyaw, dpitch)
        a = 1.0 - math.exp(-dt / SPEED_SMOOTH)
        self.speed += a * (step / dt - self.speed)
        gain = accel_gain(self.speed, ns) * self.scale * self.sens
        sx = -1.0 if INVERT_X else 1.0
        sy = -1.0 if INVERT_Y else 1.0
        return dyaw * gain * sx, dpitch * gain * SENS_Y * sy


class CursorDriver:
    """Moves the cursor smoothly. The camera delivers head movement about 30
    times a second; this spreads each bit of movement over many small steps
    (OUTPUT_HZ per second), so the cursor glides like a trackpad instead of
    jumping 30 times a second.

    move_to(x, y) puts the cursor somewhere; get_pos() reads where it is."""

    RESYNC_PX = 3.0         # real mouse moved this far while we were idle: follow it
    IDLE_BEFORE_RESYNC = 0.15

    def __init__(self, get_pos, move_to, screen_w, screen_h):
        self.get_pos, self.move_to = get_pos, move_to
        self.w, self.h = screen_w, screen_h
        self.lock = threading.Lock()
        self.px = self.py = None          # where we think the cursor is (float)
        self.sent = None                  # last position we posted
        self.pend_x = self.pend_y = 0.0   # movement not yet applied
        self.last_post = -1e9
        self.hist = deque(maxlen=600)     # (time, x, y)
        self._stop = threading.Event()
        self._thread = None
        self._warned = False

    # --- called from the camera loop ---
    def add(self, dx, dy):
        with self.lock:
            self.pend_x += dx
            self.pend_y += dy

    def clear(self):
        with self.lock:
            self.pend_x = self.pend_y = 0.0

    def warp(self, x, y):
        """The cursor was moved by something else (a click): follow it."""
        with self.lock:
            self.pend_x = self.pend_y = 0.0
            self.px, self.py = float(x), float(y)
            self.sent = (self.px, self.py)

    def position_at(self, t):
        with self.lock:
            snap = list(self.hist)
        for ts_, x_, y_ in reversed(snap):
            if ts_ <= t:
                return x_, y_
        if snap:
            return snap[0][1], snap[0][2]
        return None

    # --- output ---
    def step(self, dt, now):
        actual = self.get_pos()
        with self.lock:
            if self.px is None:
                self.px, self.py = float(actual[0]), float(actual[1])
                self.sent = (self.px, self.py)
            elif (now - self.last_post > self.IDLE_BEFORE_RESYNC
                  and math.hypot(actual[0] - self.sent[0],
                                 actual[1] - self.sent[1]) > self.RESYNC_PX):
                # a real mouse / trackpad moved the cursor while we were idle
                self.px, self.py = float(actual[0]), float(actual[1])
                self.sent = (self.px, self.py)
                self.pend_x = self.pend_y = 0.0
            a = 1.0 - math.exp(-dt / OUTPUT_TAU)
            tx, ty = self.pend_x * a, self.pend_y * a
            self.pend_x -= tx
            self.pend_y -= ty
            nx, ny = self.px + tx, self.py + ty
            cx = min(max(nx, 0.0), self.w - 1.0)
            cy = min(max(ny, 0.0), self.h - 1.0)
            if cx != nx:
                self.pend_x = 0.0             # hit a screen edge
            if cy != ny:
                self.pend_y = 0.0
            self.px, self.py = cx, cy
            self.hist.append((now, cx, cy))
            if abs(cx - self.sent[0]) >= 0.2 or abs(cy - self.sent[1]) >= 0.2:
                self.sent = (cx, cy)
                self.last_post = now
                post = (cx, cy)
            else:
                post = None
        if post is not None:
            self.move_to(post[0], post[1])

    def _loop(self):
        last = time.monotonic()
        period = 1.0 / OUTPUT_HZ
        while not self._stop.wait(period):
            now = time.monotonic()
            dt = min(now - last, 0.05)
            last = now
            try:
                self.step(dt, now)
            except Exception as e:             # keep running, but say so once
                if not self._warned:
                    self._warned = True
                    print(f"Cursor output error: {e}")

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


class Mouse:
    """Moves the pointer. Uses macOS Quartz directly (smooth, low overhead) and
    falls back to pyautogui if Quartz isn't available."""

    def __init__(self, pg):
        self.pg = pg
        self.q = None
        try:
            import Quartz
            self.q = Quartz
            self.move(*self.position())      # make sure posting works
        except Exception:
            self.q = None

    def position(self):
        if self.q is not None:
            p = self.q.CGEventGetLocation(self.q.CGEventCreate(None))
            return float(p.x), float(p.y)
        x, y = self.pg.position()
        return float(x), float(y)

    def move(self, x, y):
        if self.q is not None:
            ev = self.q.CGEventCreateMouseEvent(
                None, self.q.kCGEventMouseMoved, (x, y), self.q.kCGMouseButtonLeft)
            self.q.CGEventPost(self.q.kCGHIDEventTap, ev)
        else:
            self.pg.moveTo(round(x), round(y), _pause=False)


# ----------------------------------------------------------------------------
# Gestures
# ----------------------------------------------------------------------------
class HoldTrigger:
    """Fires once when value stays >= on_level for `hold` seconds, then re-arms
    only after the value drops below off_level."""

    def __init__(self, on_level, off_level, hold):
        self.on, self.off, self.hold = on_level, off_level, hold
        self.start = None
        self.armed = True

    def update(self, t, value):
        if value < self.off:
            self.armed = True
        if not self.armed:
            self.start = None
            return False
        if value >= self.on:
            if self.start is None:
                self.start = t
            if t - self.start >= self.hold:
                self.armed = False
                self.start = None
                return True
        else:
            self.start = None
        return False


class DoubleBlinkDetector:
    """Detects two deliberate both-eye blinks in quick succession.

    update() returns the time the FIRST blink started when a double blink
    completes (so the click can land where you were looking), else None."""

    def __init__(self, on, off, min_closed, max_closed, gap_min, gap_max):
        self.on, self.off = on, off
        self.min_closed, self.max_closed = min_closed, max_closed
        self.gap_min, self.gap_max = gap_min, gap_max
        self.reset()

    def reset(self):
        self.closed = False
        self.t_close = 0.0
        self.starts = deque(maxlen=4)

    def update(self, t, score):
        if not self.closed:
            if score >= self.on:
                self.closed = True
                self.t_close = t
            return None
        if score > self.off:
            return None                      # still closed
        self.closed = False
        dur = t - self.t_close
        if dur > self.max_closed:            # deliberate long close, not a blink
            self.starts.clear()
            return None
        if dur < self.min_closed:            # sensor noise
            return None
        self.starts.append(self.t_close)
        if len(self.starts) >= 2:
            gap = self.starts[-1] - self.starts[-2]
            if self.gap_min <= gap <= self.gap_max:
                first = self.starts[-2]
                self.starts.clear()
                return first
        return None


class ClapDetector:
    """Detects a hand clap from microphone audio: a sudden loud burst that dies
    away quickly (speech and music stay loud for longer, so they are ignored).
    process() is called from the audio thread; the main loop reads .events."""

    def __init__(self, min_level, ratio, count, window, sample_rate, block):
        self.min_level, self.ratio = min_level, ratio
        self.count, self.window = count, window
        self.dt = block / sample_rate
        self.floor = 0.005                 # running estimate of room noise
        self.level = 0.0
        self.thresh = min_level
        self.t = 0.0
        self.state = 0                     # 0 idle, 1 measuring, 2 waiting for quiet
        self.t_on = 0.0
        self.peak = 0.0
        self.tail = 0.0
        self.resume_at = 0.0
        self.claps = deque()
        self.events = deque()

    def process(self, x):
        rms = float(np.sqrt(np.mean(np.square(x))))
        self.t += self.dt
        self.level = rms
        self.thresh = max(self.min_level, self.ratio * self.floor)
        if self.state == 0:
            if rms > self.thresh:
                self.state = 1
                self.t_on = self.t
                self.peak = rms
                self.tail = 0.0
            else:
                self.floor = max(0.001, 0.97 * self.floor + 0.03 * rms)
            return
        if self.state == 2:                # wait for quiet before listening again
            if rms < 0.5 * self.thresh and self.t >= self.resume_at:
                self.state = 0
            return
        el = self.t - self.t_on
        if el < 0.05:
            self.peak = max(self.peak, rms)
        elif 0.10 <= el < 0.22:
            self.tail = max(self.tail, rms)
        elif el >= 0.22:
            self.state = 2
            self.resume_at = self.t + 0.05
            if self.tail < 0.35 * self.peak:
                self._register()

    def _register(self):
        if self.count <= 1:
            self.events.append(self.t)
            return
        self.claps.append(self.t)
        while self.claps and self.t - self.claps[0] > self.window:
            self.claps.popleft()
        if len(self.claps) >= self.count:
            self.claps.clear()
            self.events.append(self.t)


def start_clap_listener():
    """Start listening on the mic. Returns (detector, stream) or (None, None)."""
    if not CLAP_ENABLED:
        return None, None
    try:
        import sounddevice as sd
    except Exception as e:  # missing package or PortAudio
        print(f"Clap control disabled (sounddevice unavailable: {e})")
        return None, None
    det = ClapDetector(CLAP_MIN_LEVEL, CLAP_RATIO, CLAP_COUNT, CLAP_WINDOW,
                       CLAP_SAMPLE_RATE, CLAP_BLOCK)

    def callback(indata, frames, time_info, status):
        try:
            det.process(indata[:, 0])
        except Exception:
            pass

    try:
        stream = sd.InputStream(samplerate=CLAP_SAMPLE_RATE, channels=1,
                                blocksize=CLAP_BLOCK, dtype="float32",
                                callback=callback)
        stream.start()
    except Exception as e:
        print(f"Clap control disabled (microphone unavailable: {e})")
        return None, None
    print("Clap control on: clap once to pause/resume." if CLAP_COUNT <= 1
          else f"Clap control on: clap {CLAP_COUNT} times to pause/resume.")
    return det, stream


class ShakeDetector:
    """Detects a quick left-right-left head shake from the yaw angle (degrees)."""

    def __init__(self, amp, reversals, window):
        self.amp, self.need, self.window = amp, reversals, window
        self.reset()

    def reset(self):
        self.ext = None
        self.dir = 0
        self.hits = deque()

    def update(self, t, v):
        if self.ext is None:
            self.ext = v
            return False
        if self.dir == 0:
            if v - self.ext > self.amp:
                self.dir, self.ext = 1, v
            elif self.ext - v > self.amp:
                self.dir, self.ext = -1, v
        elif self.dir == 1:
            if v > self.ext:
                self.ext = v
            elif self.ext - v > self.amp:
                self.dir, self.ext = -1, v
                self.hits.append(t)
        else:
            if v < self.ext:
                self.ext = v
            elif v - self.ext > self.amp:
                self.dir, self.ext = 1, v
                self.hits.append(t)
        while self.hits and t - self.hits[0] > self.window:
            self.hits.popleft()
        if len(self.hits) >= self.need:
            self.reset()
            return True
        return False


def head_signals(lm, w, h):
    """Return (yaw, pitch) proxies from face landmarks, in units of eye distance.

    Uses the nose relative to the centre of the eyes, so it ignores where your
    face is in the frame and compensates head roll. Several landmarks are
    averaged to cut jitter. The frame is mirrored, so turning right gives a
    positive yaw.
    """
    a, b = lm[33], lm[263]                      # outer eye corners
    c, e = lm[133], lm[362]                     # inner eye corners
    ax, ay, bx, by = a.x * w, a.y * h, b.x * w, b.y * h
    ux, uy = bx - ax, by - ay
    d = math.hypot(ux, uy)
    if d < 1e-6:
        return None
    ux, uy = ux / d, uy / d
    if ux < 0:
        ux, uy = -ux, -uy
    vx, vy = -uy, ux                            # perpendicular, points "down"
    mx = (a.x + b.x + c.x + e.x) / 4 * w
    my = (a.y + b.y + c.y + e.y) / 4 * h
    nx = (lm[1].x + lm[4].x) / 2 * w - mx
    ny = (lm[1].y + lm[4].y) / 2 * h - my
    yaw = (nx * ux + ny * uy) / d
    pitch = (nx * vx + ny * vy) / d
    return yaw, pitch


def draw_bar(img, label, value, y, on_level):
    import cv2
    value = max(0.0, min(value, 1.0))
    cv2.putText(img, label, (10, y), cv2.FONT_HERSHEY_SIMPLEX,
                0.5, (255, 255, 255), 1, cv2.LINE_AA)
    x0, bw = 80, 150
    cv2.rectangle(img, (x0, y - 11), (x0 + bw, y + 2), (80, 80, 80), 1)
    cv2.rectangle(img, (x0, y - 11), (x0 + int(bw * value), y + 2),
                  (0, 200, 0), -1)
    tx = x0 + int(bw * min(on_level, 1.0))
    cv2.line(img, (tx, y - 14), (tx, y + 5), (0, 0, 255), 1)


def main():
    import cv2
    import mediapipe as mp
    import pyautogui
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    pyautogui.FAILSAFE = False   # allow the cursor to reach screen corners
    pyautogui.PAUSE = 0
    pyautogui.MINIMUM_DURATION = 0

    ensure_model()

    options = vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        output_face_blendshapes=True,
        num_faces=1,
    )
    landmarker = vision.FaceLandmarker.create_from_options(options)

    if sys.platform == "win32":
        cap = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_DSHOW)   # opens faster on Windows
    else:
        cap = cv2.VideoCapture(CAMERA_INDEX)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cap.set(cv2.CAP_PROP_FPS, 30)
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)      # newest frame only, less lag
    except Exception:
        pass
    if not cap.isOpened():
        sys.exit("Could not open the webcam. Check Camera permission for "
                 "your terminal in System Settings > Privacy & Security.")

    clap, stream = start_clap_listener()

    screen_w, screen_h = pyautogui.size()
    mouse = Mouse(pyautogui)
    driver = CursorDriver(mouse.position, mouse.move, screen_w, screen_h)
    driver.start()
    pointer = HeadPointer(screen_w)
    cutoff = SMOOTH_MIN_CUTOFF
    brow_trig = HoldTrigger(BROW_ON, BROW_OFF, BROW_HOLD)
    smile_trig = HoldTrigger(SMILE_ON, SMILE_OFF, SMILE_HOLD)
    blink = DoubleBlinkDetector(BLINK_ON, BLINK_OFF, BLINK_MIN_CLOSED,
                                BLINK_MAX_CLOSED, BLINK_GAP_MIN, BLINK_GAP_MAX)
    shake = ShakeDetector(SHAKE_AMP, SHAKE_REVERSALS, SHAKE_WINDOW)

    enabled = True
    last_click = 0.0
    last_toggle = 0.0
    last_busy = -1e9
    last_ts = -1
    flash_text, flash_until = "", 0.0
    t0 = time.monotonic()

    def set_enabled(value, why=""):
        nonlocal enabled, flash_text, flash_until
        enabled = value
        flash_text = "TRACKING ON" if enabled else "TRACKING OFF"
        flash_until = time.monotonic() + 1.5
        pointer.reset()
        driver.clear()
        blink.reset()
        brow_trig.start = None
        smile_trig.start = None
        print(flash_text + why)

    def click_at(button, pos, label, now_, count=1):
        nonlocal last_click, flash_text, flash_until
        if pos is None:
            pos = mouse.position()
        x_, y_ = round(pos[0]), round(pos[1])
        if count == 2:
            pyautogui.doubleClick(x=x_, y=y_, button=button, _pause=False)
        else:
            pyautogui.click(x=x_, y=y_, button=button, _pause=False)
        driver.warp(x_, y_)
        last_click = now_
        flash_text, flash_until = label, now_ + 0.8

    print("HeadMouse running. Move your head like a trackpad.")
    print("Keys in the preview window: [ ] speed | - = steadiness | r reset | p pause | q quit")

    while True:
        ok, frame = cap.read()
        if not ok:
            continue
        now = time.monotonic()                   # as close to capture time as we can get
        frame = cv2.flip(frame, 1)               # mirror so right = right
        h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        ts = int((now - t0) * 1000)
        if ts <= last_ts:
            ts = last_ts + 1
        last_ts = ts
        res = landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

        status = "NO FACE"
        brow = smile = bl = 0.0
        sig = None

        # clap -> pause/resume (works even when no face is visible)
        if clap is not None:
            fired = False
            while clap.events:
                clap.events.popleft()
                fired = True
            if fired and now - last_toggle > TOGGLE_COOLDOWN:
                last_toggle = now
                set_enabled(not enabled, " (clap)")

        if res.face_landmarks and res.face_blendshapes:
            lm = res.face_landmarks[0]
            bs = {c.category_name: c.score for c in res.face_blendshapes[0]}
            brow = (bs.get("browInnerUp", 0.0) + bs.get("browOuterUpLeft", 0.0)
                    + bs.get("browOuterUpRight", 0.0)) / 3
            smile = (bs.get("mouthSmileLeft", 0.0)
                     + bs.get("mouthSmileRight", 0.0)) / 2
            bl = min(bs.get("eyeBlinkLeft", 0.0), bs.get("eyeBlinkRight", 0.0))

            sig = head_signals(lm, w, h)
            if sig is not None:
                yaw_deg, pitch_deg = to_degrees(*sig)
                dx_px, dy_px = pointer.update(now, yaw_deg, pitch_deg)

                if (SHAKE_ENABLED and now - last_toggle > SHAKE_COOLDOWN
                        and shake.update(now, pointer.yaw)):
                    last_toggle = now
                    set_enabled(not enabled, " (shake)")

                if enabled:
                    status = "TRACKING"
                    busy = (bl >= FREEZE_RATIO * BLINK_ON
                            or brow >= FREEZE_RATIO * BROW_ON
                            or smile >= FREEZE_RATIO * SMILE_ON)
                    if busy:
                        last_busy = now
                    if now - last_busy < FREEZE_AFTER:
                        driver.clear()
                    else:
                        driver.add(dx_px, dy_px)

                    first_blink = blink.update(now, bl)
                    brow_up = brow_trig.update(now, brow)
                    smiled = smile_trig.update(now, smile)
                    if now - last_click > CLICK_COOLDOWN:
                        if first_blink is not None:
                            pos = driver.position_at(first_blink - BLINK_LOOKBACK)
                            click_at("left", pos, "DOUBLE CLICK (double blink)",
                                     now, count=2)
                        elif brow_up:
                            pos = driver.position_at(now - BROW_LOOKBACK)
                            click_at("left", pos, "LEFT CLICK (eyebrows)", now)
                        elif smiled:
                            pos = driver.position_at(now - SMILE_LOOKBACK)
                            click_at("right", pos, "RIGHT CLICK (smile)", now)
        else:
            pointer.reset()
            driver.clear()
            blink.reset()
            brow_trig.start = None
            smile_trig.start = None

        if SHOW_PREVIEW:
            view = frame.copy()
            if not enabled:
                status = "PAUSED - clap to resume (or press p)"
            color = (0, 200, 0) if status == "TRACKING" else (0, 165, 255)
            cv2.putText(view, status, (10, 24), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, color, 2, cv2.LINE_AA)
            draw_bar(view, "brow", brow, 50, BROW_ON)
            draw_bar(view, "blink", bl, 72, BLINK_ON)
            draw_bar(view, "smile", smile, 94, SMILE_ON)
            y_bar = 116
            if clap is not None:
                draw_bar(view, "mic", clap.level * 4, y_bar, clap.thresh * 4)
                y_bar += 22
            draw_bar(view, "speed", pointer.speed / 60.0, y_bar, NOISE_GATE_HIGH / 60.0)
            cv2.putText(view, f"sens {pointer.sens:.2f}   smooth {cutoff:.2f}Hz   "
                              f"noise {pointer.noise_deg():.2f}deg",
                        (10, h - 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (255, 255, 255), 1, cv2.LINE_AA)
            if now < flash_until:
                cv2.putText(view, flash_text, (10, h - 14),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2,
                            cv2.LINE_AA)
            cv2.imshow("HeadMouse ([ ] speed | - = steady | r reset | p pause | q quit)", view)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("]"):
                pointer.sens = min(pointer.sens * 1.15, 5.0)
                print(f"Sensitivity {pointer.sens:.2f}")
            if key == ord("["):
                pointer.sens = max(pointer.sens / 1.15, 0.2)
                print(f"Sensitivity {pointer.sens:.2f}")
            if key == ord("-"):
                cutoff = max(cutoff / 1.25, 0.3)
                pointer.set_cutoff(cutoff)
                print(f"Smoothing {cutoff:.2f} Hz (steadier)")
            if key == ord("="):
                cutoff = min(cutoff * 1.25, 8.0)
                pointer.set_cutoff(cutoff)
                print(f"Smoothing {cutoff:.2f} Hz (more responsive)")
            if key == ord("r"):
                pointer.reset()
                driver.clear()
                print("Reset.")
            if key == ord("p"):
                set_enabled(not enabled, " (key)")

    driver.stop()
    cap.release()
    cv2.destroyAllWindows()
    landmarker.close()
    if stream is not None:
        stream.stop()
        stream.close()
    print("\nTo keep your tuned feel, set these at the top of headmouse.py:")
    print(f"SENSITIVITY = {pointer.sens:.2f}")
    print(f"SMOOTH_MIN_CUTOFF = {cutoff:.2f}")


if __name__ == "__main__":
    main()
