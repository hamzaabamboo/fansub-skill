"""Display timing for `independent_turns` episodes, used by build.py.

Every turn is its own track: it appears at its own onset and stays until the later of its aligned and its cue end,
whatever any other voice does. Text may outlast its speech only through silence; lyric turns keep their released end.
"""
import bisect
import math


def onset_cs(t):
    return math.ceil(round(t * 100, 8)) / 100


def voice_active(cues, c, t):
    return any(o is not c and o["speech_start"] < t < o["speech_end"] for o in cues)


def next_onset(onsets, t, default):
    i = bisect.bisect_left(onsets, t - 0.001)
    return onsets[i] if i < len(onsets) else default


def time_turns(cues, video_end, linger, min_dur, hold_gap, max_tail, read_cps, overlap_min):
    for c in cues:
        c["disp_start"], c["speech_end"] = onset_cs(c["speech_start"]), max(c["speech_end"], c["end"])
    onsets = sorted(c["disp_start"] for c in cues)
    for c in cues:
        spoken = c["speech_end"]
        if c.get("kind") == "song":
            c["disp_end"] = max(c["disp_start"], c["end"])
            continue
        silence = spoken if voice_active(cues, c, spoken) else next_onset(onsets, spoken, video_end)
        if c["role"] != "main":
            wanted = max(spoken + 0.4, c["disp_start"] + overlap_min)
        elif silence - spoken <= hold_gap:
            wanted = max(silence, c["disp_start"] + min_dur)
        else:
            wanted = max(spoken + linger, min(c["disp_start"] + len(c["target"]) / read_cps, spoken + max_tail), c["disp_start"] + min_dur)
        c["disp_end"] = max(spoken, min(wanted, silence), c["disp_start"] + 0.1)


def time_lanes(cues, video_end, linger, min_dur, max_tail, read_cps, max_cps):
    """Every turn on screen long enough to read, each in the lowest free stacked lane. A turn that has finished
    speaking and has been readable gives up its lane to the next onset."""
    for c in cues:
        c["disp_start"], c["speech_end"] = onset_cs(c["speech_start"]), max(c["speech_end"], c["end"])
    order = sorted(cues, key=lambda c: (c["disp_start"], c["speech_end"]))
    upcoming = {}
    for c in reversed(order):
        spoken, start = c["speech_end"], c["disp_start"]
        wanted = max(spoken + linger, start + min_dur, min(start + len(c["target"]) / read_cps, spoken + max_tail))
        same = upcoming.get(c["speaker"], video_end)
        c["disp_end"] = max(spoken, min(wanted, same), start + 0.1)
        c["readable"] = start + max(min_dur, math.ceil(len(c["target"]) / max_cps * 100) / 100)
        upcoming[c["speaker"]] = start
    lanes = {}
    for c in order:
        for k, o in list(lanes.items()):
            if o["disp_end"] <= c["disp_start"] + 0.001:
                del lanes[k]
            elif o["speech_end"] <= c["disp_start"] and o["readable"] <= c["disp_start"]:
                o["disp_end"] = c["disp_start"]
                del lanes[k]
        c["lane"] = next(k for k in range(len(cues)) if k not in lanes)
        lanes[c["lane"]] = c


def lane_gates(cues):
    base = turn_gates(cues)
    turns = sorted(cues, key=lambda c: c["disp_start"])
    clashes = [f"{a['id']}+{b['id']}" for i, a in enumerate(turns) for b in turns[i + 1:]
               if a["lane"] == b["lane"] and b["disp_start"] < a["disp_end"] - 0.001]
    return {k: base[k] for k in ("cut_speech", "delayed_onset", "simultaneous_pairs", "same_speaker_simultaneous")} | {
        "main_overlaps": 0, "lane_collisions": clashes, "lanes_used": max(c["lane"] for c in cues) + 1,
        "en_cps_over_20": [c["id"] for c in cues if len(c["target"]) > 20 * (c["disp_end"] - c["disp_start"]) + 0.001]}


def turn_gates(cues):
    turns = sorted(cues, key=lambda c: c["speech_start"])
    onsets = sorted(c["disp_start"] for c in cues)
    mains = [c for c in turns if c["role"] == "main"]
    lingering = [c for c in turns if c.get("kind") != "song" and not c.get("read_hold") and c["disp_end"] > max(c["speech_end"], c["disp_start"] + 0.1) + 0.001]
    pairs = [(a, b) for i, a in enumerate(turns) for b in turns[i + 1:] if b["speech_start"] < a["speech_end"] - 0.001]
    voices = lambda c: set(c.get("voices") or [c["speaker"]])
    return {
        "cut_speech": [c["id"] for c in turns if c["disp_end"] < c["speech_end"] - 0.001],
        "delayed_onset": [c["id"] for c in turns if c["disp_start"] > onset_cs(c["speech_start"]) + 0.001],
        "held_into_turn": [c["id"] for c in lingering if voice_active(cues, c, c["speech_end"]) or next_onset(onsets, c["speech_end"], math.inf) < c["disp_end"] - 0.001],
        "main_overlaps": sum(a["disp_end"] > b["disp_start"] + 0.001 and a["speech_end"] <= b["speech_start"] + 0.001 for a, b in zip(mains, mains[1:])),
        "simultaneous_pairs": len(pairs),
        "same_speaker_simultaneous": [f"{a['id']}+{b['id']}" for a, b in pairs if voices(a) & voices(b)],
    }
