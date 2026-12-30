"""Portrait lifetime, shared by the compositor and its checks: lit while the turn speaks, however long its text is held."""


def lit_end(turn, kind="speech"):
    shown = turn.get("disp_end", turn.get("end"))
    if "portrait_end" in turn:
        return turn["portrait_end"]
    return shown if kind == "song" else min(turn.get("speech_end", shown), shown)
