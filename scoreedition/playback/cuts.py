"""Performance cuts: remove performed occurrences while keeping a playable route.

A cut names an inclusive span of *performed* occurrences by written label and,
when a bar belongs to a repeat, the pass number. Working on the performed route
is what lets a cut address one alternate ending without touching the other.

The surviving occurrences must form a connected performance: the natural next
step after every kept bar (the next performed occurrence, including a repeat
back) has to survive as well. That rule accepts removing the first ending of a
repeat while the shared body and second ending stay, and rejects removing only
the second ending, which would leave the repeat with no way out.
"""

from dataclasses import dataclass

from ..model import repeat_positions
from . import performed


@dataclass(frozen=True)
class Cut:
    """Inclusive cut on the performed route.

    ``first_label``/``last_label`` are written measure labels. ``pass_no``
    restricts the span to one pass of a repeat; ``None`` matches every pass and
    bars outside repeats.
    """

    name: str
    first_label: str
    last_label: str
    pass_no: int | None = None

    def range_text(self):
        span = self.first_label if self.first_label == self.last_label else f"{self.first_label}–{self.last_label}"
        return f"{span} (pass {self.pass_no})" if self.pass_no else span


@dataclass(frozen=True)
class CutPoint:
    """A printed landmark where the part leaves and rejoins the written score."""

    index: int
    kind: str  # "jump" leaves a kept bar; "rejoin" lands on the next kept bar
    cut: Cut
    from_label: str
    from_mark: str
    from_pass: int | None
    to_label: str
    to_mark: str
    to_pass: int | None

    @staticmethod
    def _place(label, mark, pass_no):
        head = mark or f"bar {label}"
        return f"{head} (pass {pass_no})" if pass_no else head

    def origin(self):
        return self._place(self.from_label, self.from_mark, self.from_pass)

    def target(self):
        return self._place(self.to_label, self.to_mark, self.to_pass)

    def caption(self):
        if self.kind == "jump":
            return f"Cut {self.cut.name}: after {self.origin()} jump to {self.target()}"
        return f"Cut {self.cut.name}: rejoin at {self.target()} (from {self.origin()})"


@dataclass(frozen=True)
class CutPlan:
    cuts: tuple
    kept: tuple
    cut_points: tuple
    removed_ordinals: tuple


def _label_index(score):
    positions = {}
    for index, measure in enumerate(score.measures):
        if measure.label in positions:
            raise ValueError(f"Measure label {measure.label} is not unique.")
        positions[measure.label] = index
    return positions


def _membership(score, route, cut):
    positions = _label_index(score)
    try:
        first, last = positions[cut.first_label], positions[cut.last_label]
    except KeyError as exc:
        raise ValueError(f"Cut {cut.name} references unknown bar {exc.args[0]}.") from exc
    if first > last:
        raise ValueError(f"Cut {cut.name} must run forward across the written score.")
    matches = []
    for ordinal, occurrence in enumerate(route):
        measure = occurrence.measure
        position = positions[measure.label]
        if not first <= position <= last:
            continue
        if cut.pass_no is not None and occurrence.pass_no != cut.pass_no:
            continue
        matches.append(ordinal)
    if not matches:
        raise ValueError(f"Cut {cut.name} matches no performed bars; check the label and pass.")
    return tuple(matches)


def _ending_positions(score, route):
    """Group alternate-ending occurrences by their repeat region.

    Returns ``{repeat_first: (ending_route_positions, exit_position)}`` where
    ``exit_position`` is the region's last played occurrence — the only ending
    whose flow reaches the junction bar after the repeat. The other endings
    turn back to the shared body instead.
    """
    written_index = {measure.id: index for index, measure in enumerate(score.measures)}
    regions = {}
    for start, stop, repeat, endings in repeat_positions(score):
        if not endings:
            continue
        ending_written = {index for first, last in endings for index in range(first, last + 1)}
        positions = tuple(
            position for position, occurrence in enumerate(route)
            if occurrence.repeat_start == repeat.first
            and written_index[occurrence.measure.id] in ending_written
        )
        region_positions = [position for position, occurrence in enumerate(route)
                            if occurrence.repeat_start == repeat.first]
        regions[repeat.first] = (positions, max(region_positions))
    return regions


def plan_cuts(score, cuts):
    """Resolve cuts against the performed route and prove the result is playable."""
    route = performed(score)
    if not cuts:
        return CutPlan((), route, (), ())
    removed = set()
    spans = []
    for cut in cuts:
        members = _membership(score, route, cut)
        spans.append((cut, members))
        if removed.intersection(members):
            raise ValueError(f"Cuts overlap on the performed route near {cut.range_text()}.")
        removed.update(members)
    if len(route) - len(removed) == 0:
        raise ValueError("A performance cut cannot remove every bar.")
    if 0 in removed:
        raise ValueError("A performance cut cannot begin before the first bar.")

    # Repeat-exit rule. A repeat's last ending is the only path that reaches
    # the junction bar after the region. Cutting it while another ending still
    # plays strands that surviving ending at a closed junction. It is safe to
    # cut the exiting ending only when every ending goes together (the whole
    # repeat collapses into one forward jump) or nothing after the region
    # survives (the cut simply ends the piece early).
    for region, (ending_positions, exit_position) in _ending_positions(score, route).items():
        removed_endings = set(ending_positions) & removed
        if exit_position not in removed_endings:
            continue
        if set(ending_positions) - removed and any(
            index not in removed for index in range(exit_position + 1, len(route))
        ):
            cut = next(cut for cut, members in spans if exit_position in members)
            bar = route[exit_position].measure.label
            raise ValueError(
                f"Cut {cut.name} removes the exiting ending at bar {bar} while another ending still plays. "
                "Cut all of the repeat's endings together, or keep its last ending to reach the junction."
            )

    # Build the printed landmarks for every gap between surviving bars.
    kept_positions = [index for index in range(len(route)) if index not in removed]
    cut_points = []
    for kept_index, (position, following) in enumerate(zip(kept_positions, kept_positions[1:])):
        natural_next = position + 1
        if natural_next == following:
            continue  # adjacency preserved: no jump
        cut = next(cut for cut, members in spans if natural_next in members)
        origin_occ, landing_occ = route[position], route[following]
        origin, landing = origin_occ.measure, landing_occ.measure
        cut_points.append(CutPoint(kept_index, "jump", cut, origin.label, origin.mark,
                                   origin_occ.pass_no, landing.label, landing.mark, landing_occ.pass_no))
        cut_points.append(CutPoint(kept_index + 1, "rejoin", cut, origin.label, origin.mark,
                                   origin_occ.pass_no, landing.label, landing.mark, landing_occ.pass_no))
    return CutPlan(
        tuple(cuts),
        tuple(route[index] for index in kept_positions),
        tuple(cut_points),
        tuple(route[index].ordinal for index in sorted(removed)),
    )


def points_at(cut_points, index, kind=None):
    return tuple(point for point in cut_points
                 if point.index == index and (kind is None or point.kind == kind))


def format_cuts(cuts):
    """Compact one-line form used by the editing dialog, e.g. ``3:3:1`` or ``5:6``."""
    parts = []
    for cut in cuts:
        span = f"{cut.first_label}:{cut.last_label}"
        if cut.pass_no is not None:
            span += f":{cut.pass_no}"
        if cut.name:
            span += f"={cut.name}"
        parts.append(span)
    return ", ".join(parts)


def parse_cuts(text):
    cuts = []
    for raw in filter(None, (entry.strip() for entry in text.split(","))):
        spec, _, name = raw.partition("=")
        fields = [field.strip() for field in spec.split(":")]
        if len(fields) not in (2, 3) or any(not field for field in fields):
            raise ValueError(f"Invalid cut {raw!r}; use first:last[:pass][=name].")
        first, last = fields[0], fields[1]
        pass_no = None
        if len(fields) == 3:
            try:
                pass_no = int(fields[2])
            except ValueError as exc:
                raise ValueError(f"Invalid pass number in {raw!r}.") from exc
        cuts.append(Cut(name.strip() or f"Cut {len(cuts) + 1}", first, last, pass_no))
    return tuple(cuts)
