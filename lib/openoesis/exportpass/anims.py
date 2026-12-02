"""-loadanim, -loadanimscale, -loadanimsingle <file>, -animfilter <name> (noesis.dll).

-loadanim / -loadanimscale (handler 180039fb0 -> 18011c540) load a file at once (180107e60:
the path, else the name next to the input file; the loaded model set's animation, decoded)
and keep its frames as the extra animation data (+0x2f22, what Noesis_SetExtraAnimData sets):
"Loaded '%s'.", or "Animation file '%s' is not found or in a suitable format.". A second one
is appended to the first (180069340: the frames one after the other), "WARNING: Anim bone count
mismatch on '%s'!" when the bone counts differ (the data is then left as it was).
-loadanimscale also runs 180066950 on the loaded animation: without -transleg that only looks
the bone modifiers up (their "Could not find bone" warnings).
-loadanimsingle (18003a030 -> 1801080a0) loads the file's animations as they are (no concat,
names and sequences kept) as the deferred animation (18005adf0, "Successfully loaded
animations from '%s'."; "WARNING: Deferred anim already exists, freeing." over an earlier one).
Writers get either through rapi.getDeferredAnims (Noesis_GetDeferredAnim, 18005b150: the
deferred animation, else the extra data as one animation named "animdata"); here the step sets
rapi.this.deferredAnims (what rapi.setDeferredAnims sets).

Files are loaded with NoesisApplication.loadFile (preview=False, on a separate application, so
the loaded models do not join the export); it prints its usual "Loading ... with '...'" line,
which openoesis' app.loadFile does not. The engine loads at option parsing; here the step loads before the writer, -loadanim and
-loadanimscale files in the order given (one list each, so how the two interleave on the
command line is not kept), then -loadanimsingle.

-animfilter <name> (18003f910: "Added anim filter: %s", several allowed, +0xe98) keeps an
animation in the animation writes only when its name matches one case-insensitively
(180122e20 / 1801160a0; the engine also keeps an animation's matching sequences, which
openoesis' animations do not have). Applied here to the models' animations.
"""
import os

import numpy as np

import rapi
from openoesis.exportpass import _skel as S

OPTIONS = {"-loadanim": True, "-loadanimsingle": True, "-loadanimscale": True, "-animfilter": True}
REPEAT = {"-loadanim", "-loadanimsingle", "-loadanimscale", "-animfilter"}
NOTES = {
    "-loadanim": "on export: rapi.getDeferredAnims (several are appended)",
    "-loadanimscale": "on export: as -loadanim (the scales need -transleg)",
    "-loadanimsingle": "on export: rapi.getDeferredAnims",
    "-animfilter": "on export: the models' animations (several allowed)",
}


def _list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _path(name):
    """180107e60: the name as given, else in the input file's folder."""
    if os.path.isfile(name):
        return name
    alt = os.path.join(os.path.dirname(rapi.this.inputName or ""), name)
    return alt if os.path.isfile(alt) else None


def loadAnims(name):
    """The animations of a file loaded with the plugins (None when nothing loads it). The
    export's input/output names are kept."""
    from NoesisApplication import NoesisApplication

    path = _path(name)
    if path is None:
        return None
    st = rapi.this
    saved = (st.inputName, st.lastCheckedName, st.outputName, st.deferral)
    preview = dict(st.previewOptions)
    app = NoesisApplication()
    try:
        handler = app.loadFile(path, preview=False)
    except Exception:
        handler = None
    finally:
        st.inputName, st.lastCheckedName, st.outputName, st.deferral = saved
        st.previewOptions.clear()
        st.previewOptions.update(preview)
    if handler is None:
        return None
    return [a for m in app.models for a in (getattr(m, "anims", None) or [])]


def concat(anims):
    """(frames, bones, frameRate) of animations one after the other (180069340), or None when
    there are none or the bone counts differ."""
    out, bones, rate = [], None, None
    for anim in anims:
        frames, abones = S.animFrames(anim)
        if frames.ndim != 3:
            return None
        if bones is None:
            bones, rate = abones, anim.frameRate
        elif frames.shape[1] != len(bones):
            return None
        out.append(frames)
    if not out:
        return None
    return np.concatenate(out), bones, rate


class _Extra:
    """The extra animation data of -loadanim (frames, bones, frame rate)."""

    def __init__(self):
        self.data = None

    def add(self, name, anims, log):
        data = concat(anims) if anims else None
        if data is None:
            log("Animation file '%s' is not found or in a suitable format.\n" % name)
            return
        log("Loaded '%s'.\n" % name)
        if self.data is None:
            self.data = data
            return
        if self.data[0].shape[1] != data[0].shape[1]:
            log("WARNING: Anim bone count mismatch on '%s'!\n" % name)
            return
        self.data = (np.concatenate([self.data[0], data[0]]), self.data[1], self.data[2])

    def anim(self):
        import inc_noesis as N

        frames, bones, rate = self.data
        mats = [S.toMat43(m) for m in frames.reshape(-1, 12)]
        return N.NoeAnim("animdata", list(bones), len(frames), mats, rate)


def nameMatches(name, filters):
    """1801160a0: a case-insensitive match with one of the filters."""
    lower = str(name or "").lower()
    return bool(lower) and any(lower == f.lower() for f in filters)


def apply(ctx):
    opts, log = ctx.opts, ctx.log
    filters = [str(f) for f in _list(opts.get("-animfilter"))]
    for f in filters:
        log("Added anim filter: %s\n" % f)

    extra, single = _Extra(), None
    for option in ("-loadanim", "-loadanimscale"):
        for name in _list(opts.get(option)):
            anims = loadAnims(name)
            extra.add(name, anims, log)
            if option == "-loadanimscale" and anims and extra.data is not None:
                # 180066950 without -transleg: the bone modifiers' lookup
                from openoesis.exportpass import bones as bonestep

                names = bonestep.removals(opts) + [n for n, _ in bonestep.rotations(opts)]
                if names:
                    bonestep.resolve(list(extra.data[1]), names, log)
    for name in _list(opts.get("-loadanimsingle")):
        anims = loadAnims(name)
        if not anims:
            continue
        log("Successfully loaded animations from '%s'.\n" % name)
        if single is not None:
            log("WARNING: Deferred anim already exists, freeing.\n")
        single = list(anims)
    if single is not None:
        rapi.this.deferredAnims = single
    elif extra.data is not None:
        rapi.this.deferredAnims = [extra.anim()]

    if filters:
        for mdl in ctx.models:
            anims = list(getattr(mdl, "anims", None) or [])
            if anims:
                mdl.setAnims([a for a in anims if nameMatches(a.name, filters)])
