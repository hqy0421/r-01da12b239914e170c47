"""Release creation and the revision-bound part projection."""

from dataclasses import dataclass, replace

from ..model import Release, Revision
from ..notation import transpose
from ..playback import performed, written
from ..playback.cuts import plan_cuts


@dataclass(frozen=True)
class Part:
    revision: Revision
    voice: str
    semitones: int
    expanded: bool
    occurrences: tuple
    lines: tuple
    cuts: tuple = ()
    cut_points: tuple = ()


def project_part(project, revision_id, voice, semitones=0, expanded=False, cuts=()):
    revision = project.revision(revision_id)
    if voice not in revision.score.voices:
        raise ValueError("Select a voice from the chosen revision.")
    if not -24 <= semitones <= 24:
        raise ValueError("Transposition must be between -24 and +24 semitones.")
    cuts = tuple(cuts)
    if cuts and not expanded:
        raise ValueError("A performance cut requires the part to be in performed order.")
    plan = plan_cuts(revision.score, cuts) if expanded else None
    index = revision.score.voices.index(voice)
    occurrences = plan.kept if plan is not None else (
        performed(revision.score) if expanded else written(revision.score)
    )
    lines = tuple(tuple(transpose(e, semitones) for e in item.measure.lines[index])
                  for item in occurrences)
    return Part(revision, voice, semitones, expanded, occurrences, lines,
                cuts, plan.cut_points if plan is not None else ())


def publish(project, revision_id, name, voice, semitones, expanded, cuts=()):
    name = name.strip()
    if not name or any(release.name == name for release in project.releases):
        raise ValueError("Enter a distinct release name.")
    cuts = tuple(cuts)
    project_part(project, revision_id, voice, semitones, expanded, cuts)
    release = Release(name, revision_id, voice, semitones, expanded, cuts)
    return replace(project, releases=project.releases + (release,))


def released_part(project, release):
    return project_part(project, release.revision, release.voice, release.semitones,
                        release.expanded, release.cuts)
