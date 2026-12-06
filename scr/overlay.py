"""
Free-DJ neon overlay drawn with OpenCV onto the camera frame (BGR).

Pinch lines + glowing fingertip nodes per hand, a laser link between the two
hands, spark particles whose spawn rate follows the volume, and a one-shot
"PERFECT!" flash when a mission is cleared.

Runs entirely on the video thread.
"""

import cv2
import numpy as np

CYAN_BGR = (255, 229, 0)
PINK_BGR = (109, 42, 255)
LINK_BGR = (255, 200, 100)
MAX_PARTICLES = 220
PERFECT_FRAMES = 20

# side -> (line color, hue offset for particles)
HAND_STYLES = {
    "left": (CYAN_BGR, 0.0),
    "right": (PINK_BGR, 0.5),
}


def _neon_bgr(t):
    """Cyan ↔ magenta blend cycling with t."""
    k = (np.sin(t * np.pi * 2) + 1) / 2.0
    c = np.array(CYAN_BGR) * k + np.array(PINK_BGR) * (1 - k)
    return int(c[0]), int(c[1]), int(c[2])


class DJOverlay:
    def __init__(self):
        self.particles = []
        self._rng = np.random.default_rng()
        self._hue_phase = 0.0
        self._perfect_left = 0  # frames remaining for the PERFECT flash

    def trigger_perfect(self):
        """Start the PERFECT flash (called from the UI thread; int store is atomic)."""
        self._perfect_left = PERFECT_FRAMES

    # --- particles ---
    def _spawn(self, x, y, count, base_hue):
        rng = self._rng
        for _ in range(count):
            angle = rng.uniform(-np.pi, 0.0)
            speed = rng.uniform(4.0, 10.0)
            drift = rng.uniform(-2.0, 2.0)
            self.particles.append({
                "x": float(x) + rng.uniform(-2, 2),
                "y": float(y) + rng.uniform(-2, 2),
                "px": float(x),
                "py": float(y),
                "vx": float(np.cos(angle)) * drift,
                "vy": -abs(float(np.sin(angle)) * speed) - 2.0,
                "life": 1.0,
                "size": int(rng.integers(2, 5)),
                "color": _neon_bgr(base_hue + rng.uniform(-0.1, 0.1)),
            })

    def _step_particles(self):
        for p in self.particles:
            p["px"], p["py"] = p["x"], p["y"]
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vx"] *= 0.92  # sharp slow-down (electric spark feel)
            p["vy"] *= 0.92
            p["life"] -= 0.04
        self.particles = [p for p in self.particles if p["life"] > 0.0][-MAX_PARTICLES:]

    def _draw_particles(self, frame):
        for p in self.particles:
            a = max(0.0, min(1.0, p["life"]))
            c = p["color"]
            faded = (int(c[0] * a), int(c[1] * a), int(c[2] * a))
            thick = max(1, int(p["size"] * a))
            cv2.line(frame, (int(p["px"]), int(p["py"])), (int(p["x"]), int(p["y"])),
                     faded, thick, cv2.LINE_AA)

    # --- shapes ---
    @staticmethod
    def _glow_dot(frame, x, y, color, radius=10):
        halo = tuple(int(c * 0.4) for c in color)
        cv2.circle(frame, (x, y), radius + 4, halo, 2, cv2.LINE_AA)
        cv2.line(frame, (x - radius, y), (x + radius, y), color, 2, cv2.LINE_AA)
        cv2.line(frame, (x, y - radius), (x, y + radius), color, 2, cv2.LINE_AA)
        cv2.circle(frame, (x, y), radius // 2, (255, 255, 255), -1, cv2.LINE_AA)

    def _draw_perfect(self, frame, w, h):
        if self._perfect_left <= 0:
            return
        self._perfect_left -= 1
        left = self._perfect_left

        alpha = max(0.0, left / float(PERFECT_FRAMES))
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, h), (255, 255, 255), -1)
        cv2.addWeighted(overlay, alpha * 0.4, frame, 1.0, 0, frame)

        text = "PERFECT!"
        font = cv2.FONT_HERSHEY_DUPLEX
        scale = 2.0 + (1.0 - alpha) * 0.5
        tw = cv2.getTextSize(text, font, scale, 4)[0][0]
        org = ((w - tw) // 2, h // 2)
        cv2.putText(frame, text, org, font, scale, PINK_BGR, 8, cv2.LINE_AA)
        cv2.putText(frame, text, org, font, scale, CYAN_BGR, 3, cv2.LINE_AA)

        if left == PERFECT_FRAMES - 1:
            self._spawn(w // 2, h // 2, 80, 0.8)

    # --- main entry ---
    def draw(self, frame, hands, volumes):
        """Draw onto `frame` in place. `hands`: side -> landmarks, `volumes`: side -> 0..2."""
        h, w = frame.shape[:2]
        # Always advance particles so they keep rising even if a hand drops out
        self._hue_phase = (self._hue_phase + 0.008) % 1.0
        self._step_particles()

        pts = {
            side: ((int(lm[4].x * w), int(lm[4].y * h)),   # thumb tip
                   (int(lm[8].x * w), int(lm[8].y * h)))   # index tip
            for side, lm in hands.items()
        }

        if "left" in pts and "right" in pts:
            link = frame.copy()
            cv2.line(link, pts["left"][0], pts["right"][0], LINK_BGR, 1, cv2.LINE_AA)
            cv2.line(link, pts["left"][1], pts["right"][1], LINK_BGR, 1, cv2.LINE_AA)
            cv2.addWeighted(link, 0.5, frame, 0.5, 0, frame)

        for side, (thumb, index) in pts.items():
            color, hue = HAND_STYLES[side]
            v = max(0.0, min(2.0, float(volumes.get(side, 1.0))))
            thick = 2 + int(v * 4)
            cv2.line(frame, thumb, index, tuple(int(c * 0.5) for c in color), thick + 4, cv2.LINE_AA)
            cv2.line(frame, thumb, index, color, thick, cv2.LINE_AA)
            self._glow_dot(frame, *thumb, color)
            self._glow_dot(frame, *index, color)

            # Sparks from fingertips — rate scales with volume
            spawn = int(v * 2.2)
            if spawn > 0:
                self._spawn(*index, spawn, self._hue_phase + hue)
                self._spawn(*thumb, max(1, spawn // 2), self._hue_phase + hue + 0.1)

        self._draw_particles(frame)
        self._draw_perfect(frame, w, h)
