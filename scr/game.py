"""
ConMusic Game Logic - pure Python, no Qt/camera dependencies.

- RhythmGame: note judging (Perfect/Great/Good/Miss), score, combo, groove,
  timing statistics for sync calibration.
- MissionManager: Free-DJ mode pose missions with hold-to-clear and a single
  cooldown (fixes the old duplicated-singleShot "mission keeps changing" bug).

All times are song-time seconds supplied by the caller.
"""

import math
import random
from collections import deque

JUDGE_SCORES = {"perfect": 300, "great": 200, "good": 100, "miss": 0}
JUDGE_GROOVE = {"perfect": 0.05, "great": 0.04, "good": 0.02, "miss": -0.14}
JUDGE_WEIGHT = {"perfect": 1.0, "great": 0.7, "good": 0.4, "miss": 0.0}

DIR_VECTORS = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
}

RANKS = [
    (0.95, "S", "전설의 우주 믹스 마스터 👑"),
    (0.88, "A", "블랙홀 폭발 DJ 🚀"),
    (0.75, "B", "반짝반짝 은하계 DJ ✨"),
    (0.60, "C", "로켓 발사 준비 DJ 🛸"),
    (0.0, "D", "새싹 DJ 🌱"),
]


def rank_for(ratio):
    for threshold, letter, name in RANKS:
        if ratio >= threshold:
            return letter, name
    return RANKS[-1][1], RANKS[-1][2]


class _HandTrack:
    """Fingertip history for one hand, used for entry detection and swipe velocity."""

    def __init__(self):
        self.hist = deque(maxlen=6)  # (song_t, x, y)

    def push(self, t, x, y):
        self.hist.append((t, x, y))

    def velocity(self, aspect):
        """Velocity in frame-height units per second over the last ~100ms."""
        if len(self.hist) < 2:
            return 0.0, 0.0
        t1, x1, y1 = self.hist[-1]
        for t0, x0, y0 in reversed(list(self.hist)[:-1]):
            if t1 - t0 >= 0.08:
                break
        dt = t1 - t0
        if dt <= 1e-4:
            return 0.0, 0.0
        return (x1 - x0) * aspect / dt, (y1 - y0) / dt


class RhythmGame:
    SLASH_MIN_SPEED = 0.9  # frame-heights per second
    SLASH_DIR_COS = 0.5    # within ~60 degrees of the arrow
    HOVER_GRACE = 0.12     # entering this long before the window still counts as a tap

    def __init__(self, notes, difficulty_cfg, aspect=4.0 / 3.0):
        self.notes = sorted(notes, key=lambda n: n["t"])
        for i, n in enumerate(self.notes):
            n["id"] = i
            n["state"] = "pending"  # pending | hit | miss
            n["judge"] = None
            n["inside"] = {"left": False, "right": False}
        self.cfg = difficulty_cfg
        self.perfect_w, self.great_w, self.good_w = difficulty_cfg["windows"]
        self.radius = difficulty_cfg["radius"]
        self.strict = difficulty_cfg["strict_hands"]
        self.aspect = aspect

        self.score = 0
        self.combo = 0
        self.max_combo = 0
        self.counts = {"perfect": 0, "great": 0, "good": 0, "miss": 0}
        self.groove = 0.6
        self.errors = []  # signed timing errors (s) of hits; + = late
        self._next = 0    # first note not yet resolved
        self.tracks = {"left": _HandTrack(), "right": _HandTrack()}

    # --- queries ---
    @property
    def total(self):
        return len(self.notes)

    @property
    def judged(self):
        return sum(self.counts.values())

    @property
    def finished(self):
        return self._next >= len(self.notes)

    def accuracy(self):
        n = self.judged
        if n == 0:
            return 1.0
        return sum(JUDGE_WEIGHT[k] * v for k, v in self.counts.items()) / n

    def final_accuracy(self):
        """Accuracy over the whole chart (unplayed notes count as miss)."""
        if not self.notes:
            return 0.0
        return sum(JUDGE_WEIGHT[k] * v for k, v in self.counts.items()) / len(self.notes)

    def median_error(self):
        if not self.errors:
            return 0.0
        s = sorted(self.errors)
        return s[len(s) // 2]

    def visible_notes(self, now):
        """Pending notes within approach window, plus recently missed ones (for fade-out)."""
        appr = self.cfg["approach"]
        out = []
        for n in self.notes[self._next:]:
            if n["t"] - appr > now:
                break
            if n["state"] == "pending":
                out.append(n)
        return out

    # --- updates ---
    def _resolve(self, note, judge, err=None):
        note["state"] = "hit" if judge != "miss" else "miss"
        note["judge"] = judge
        self.counts[judge] += 1
        self.groove = min(1.0, max(0.0, self.groove + JUDGE_GROOVE[judge]))
        if judge == "miss":
            self.combo = 0
        else:
            self.combo += 1
            self.max_combo = max(self.max_combo, self.combo)
            mult = 1.0 + min(self.combo, 50) / 25.0  # up to x3
            self.score += int(JUDGE_SCORES[judge] * mult)
            if err is not None:
                self.errors.append(err)
        while self._next < len(self.notes) and self.notes[self._next]["state"] != "pending":
            self._next += 1
        return {"type": "judge", "judge": judge, "note": note, "err": err, "combo": self.combo}

    def update(self, now):
        """Expire notes whose window has passed. Returns list of miss events."""
        events = []
        for n in self.notes[self._next:]:
            if n["t"] + self.good_w >= now:
                break
            if n["state"] == "pending":
                events.append(self._resolve(n, "miss"))
        return events

    def _judge_for(self, err):
        a = abs(err)
        if a <= self.perfect_w:
            return "perfect"
        if a <= self.great_w:
            return "great"
        if a <= self.good_w:
            return "good"
        return None

    def process_hand(self, hand, x, y, t):
        """Feed one fingertip sample (normalized frame coords) taken at song time t."""
        tr = self.tracks[hand]
        tr.push(t, x, y)
        vx, vy = tr.velocity(self.aspect)
        events = []

        appr = self.cfg["approach"]
        for n in self.notes[self._next:]:
            if n["t"] - appr > t:
                break
            if n["state"] != "pending":
                continue
            if self.strict and n["hand"] != hand:
                continue

            dx = (x - n["x"]) * self.aspect
            dy = y - n["y"]
            r = self.radius * (1.35 if n["kind"] == "slash" else 1.0)
            inside = (dx * dx + dy * dy) <= r * r
            if inside and not n["inside"][hand]:
                n.setdefault("entered", {})[hand] = t
            n["inside"][hand] = inside
            if not inside:
                continue

            err = t - n["t"]
            if err < -self.good_w:
                continue  # visible but not yet hittable; entry time is remembered

            if n["kind"] == "slash":
                ux, uy = DIR_VECTORS[n["dir"]]
                speed = math.hypot(vx, vy)
                if speed < self.SLASH_MIN_SPEED:
                    continue
                if (vx * ux + vy * uy) / speed < self.SLASH_DIR_COS:
                    continue
            else:
                entered = n.get("entered", {}).get(hand, t)
                hovering = entered < n["t"] - self.good_w - self.HOVER_GRACE
                if hovering:
                    if not self.cfg.get("allow_hover", False):
                        continue  # parked on the target: must pull out and tap again
                    if err < 0:
                        continue  # easy mode: wait for the beat, then count it
                    # Not a real timing sample, keep it out of sync calibration
                    events.append(self._resolve(n, self._judge_for(err) or "good"))
                    break

            judge = self._judge_for(err)
            if judge is None:
                continue
            events.append(self._resolve(n, judge, err))
            break  # one note per sample
        return events


class MissionManager:
    """Free-DJ missions. One active mission at a time, hold-to-clear, single cooldown."""

    MISSIONS = [
        {"msg": "🎯 양손 볼륨을 최대로!!!", "type": "max_all"},
        {"msg": "🎯 빛의 속도로 양손을 벌려라!", "type": "fast_speed"},
        {"msg": "🎯 거북이처럼 양손을 좁혀라!", "type": "slow_speed"},
        {"msg": "🎯 [왼손]만 크게 볼륨 UP!", "type": "left_only"},
        {"msg": "🎯 [오른손]만 크게 볼륨 UP!", "type": "right_only"},
        {"msg": "🎯 양손 볼륨을 쉿! 작게!", "type": "quiet"},
    ]
    TIME_LIMIT = 10.0
    HOLD = 0.6
    COOLDOWN = 2.0

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.reset()

    def reset(self):
        self.state = "idle"  # idle | active | cooldown
        self.mission = None
        self.started = 0.0
        self.hold_since = None
        self.cooldown_until = 0.0
        self.score = 0
        self.combo = 0
        self.max_combo = 0
        self.total = 0
        self.success = 0

    @staticmethod
    def check(mtype, v1, v2, speed):
        if mtype == "max_all":
            return v1 > 1.7 and v2 > 1.7
        if mtype == "fast_speed":
            return speed > 1.6
        if mtype == "slow_speed":
            return speed < 0.8
        if mtype == "left_only":
            return v1 > 1.5 and v2 < 0.5
        if mtype == "right_only":
            return v2 > 1.5 and v1 < 0.5
        if mtype == "quiet":
            return v1 < 0.3 and v2 < 0.3
        return False

    def time_left(self, now):
        if self.state != "active":
            return 0.0
        return max(0.0, self.TIME_LIMIT - (now - self.started))

    def hold_progress(self, now):
        if self.state != "active" or self.hold_since is None:
            return 0.0
        return min(1.0, (now - self.hold_since) / self.HOLD)

    def _new_mission(self, now, state):
        # Never hand out a mission the player is already satisfying.
        choices = [m for m in self.MISSIONS
                   if not (state and self.check(m["type"], *state))
                   and (self.mission is None or m["type"] != self.mission["type"])]
        self.mission = self.rng.choice(choices or self.MISSIONS)
        self.state = "active"
        self.started = now
        self.hold_since = None
        self.total += 1
        return {"type": "new", "mission": self.mission}

    def update(self, now, state, hands_ok):
        """state = (v1, v2, speed). Returns an event dict or None."""
        if self.state == "idle":
            return self._new_mission(now, state)
        if self.state == "cooldown":
            if now >= self.cooldown_until:
                return self._new_mission(now, state)
            return None

        # active
        if hands_ok and self.check(self.mission["type"], *state):
            if self.hold_since is None:
                self.hold_since = now
            elif now - self.hold_since >= self.HOLD:
                self.success += 1
                self.combo += 1
                self.max_combo = max(self.max_combo, self.combo)
                fast_bonus = int(50 * self.time_left(now) / self.TIME_LIMIT)
                gained = 100 + self.combo * 20 + fast_bonus
                self.score += gained
                self.state = "cooldown"
                self.cooldown_until = now + self.COOLDOWN
                return {"type": "success", "gained": gained}
        else:
            self.hold_since = None

        if now - self.started > self.TIME_LIMIT:
            had_combo = self.combo > 0
            self.combo = 0
            self.state = "cooldown"
            self.cooldown_until = now + self.COOLDOWN
            return {"type": "fail", "combo_lost": had_combo}
        return None

    def success_ratio(self):
        return self.success / self.total if self.total else 0.0
