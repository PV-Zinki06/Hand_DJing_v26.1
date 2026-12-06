"""
Background song loading so the UI never freezes while decoding/analyzing.

Rhythm job: decode → beat analysis (cached) → snap the stage end to a bar
line → generate the chart → build the muffled copy.
DJ job: decode both songs and resample the second to the first's rate.
"""

import os
import zlib

from PySide6 import QtCore

import audio
import chart

LEAD_IN_S = 3.0        # silence + countdown before song time 0
FIRST_NOTE_S = 2.0     # no notes before this song time
LAST_NOTE_GAP_S = 3.5  # no notes in the final seconds (the song fades out there)


def stage_end_for(analysis, duration, stage_seconds):
    """Where the rhythm stage ends: the full song, or the bar line nearest the configured length."""
    if stage_seconds <= 0 or stage_seconds >= duration:
        return duration
    end = chart.snap_stage_end(analysis, float(stage_seconds), duration)
    print(f"스테이지 길이: 설정 {stage_seconds:.0f}초 → 마디 끝 {end:.2f}초")
    return end


def load_rhythm(job):
    path = job["paths"][0]
    sr, clean = audio.load_mono(path)
    analysis = chart.load_or_analyze(path, clean[:, 0], sr)
    stage_end = stage_end_for(analysis, len(clean) / sr, job["stage_seconds"])
    # Same song + difficulty → same chart every time
    seed = zlib.crc32(os.path.basename(path).encode("utf-8"))
    notes = chart.generate_notes(
        analysis, job["difficulty"],
        start=FIRST_NOTE_S, end=stage_end - LAST_NOTE_GAP_S, seed=seed,
    )
    if not notes:
        raise RuntimeError("이 노래에서는 박자를 찾지 못했어요.")
    return {
        **job, "sr": sr, "clean": clean, "muffled": audio.muffle(clean, sr),
        "analysis": analysis, "notes": notes, "stage_end": stage_end,
    }


def load_dj(job):
    sr1, a1 = audio.load_mono(job["paths"][0])
    sr2, a2 = audio.load_mono(job["paths"][1])
    return {**job, "sr": sr1, "a1": a1, "a2": audio.resample_to(a2, sr2, sr1)}


class LoaderThread(QtCore.QThread):
    loaded = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        try:
            load = load_rhythm if self.job["mode"] == "rhythm" else load_dj
            self.loaded.emit(load(self.job))
        except Exception as e:
            self.failed.emit(str(e))
