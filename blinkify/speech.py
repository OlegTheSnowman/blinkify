"""Speaks short confirmations through the running screen reader.

Only real screen readers are used (NVDA, JAWS and so on). If none is running,
nothing is spoken, so sighted users never hear a SAPI voice out of nowhere.
"""

_output = None
enabled = True
# Set by the app: speak only while Blinkify is the active window, so a
# minimized or background Blinkify never talks over what the user is doing.
allowed = lambda: True  # noqa: E731


def _find_output():
    try:
        from accessible_output2.outputs.auto import Auto
    except Exception:
        return None
    try:
        for out in Auto().outputs:
            if type(out).__name__.upper().startswith("SAPI"):
                continue
            try:
                if out.is_active():
                    return out
            except Exception:
                continue
    except Exception:
        return None
    return None


def speak(text, interrupt=True):
    global _output
    if not enabled or not text:
        return
    try:
        if not allowed():
            return
    except Exception:
        return
    if _output is None:
        _output = _find_output() or False
    if not _output:
        return
    try:
        _output.speak(text, interrupt=interrupt)
    except Exception:
        _output = None
