"""Define performance cuts and compare the cut route with the working score."""

import tkinter as tk
from tkinter import messagebox, ttk

from ..playback import describe, performed
from ..playback.cuts import format_cuts, parse_cuts, plan_cuts, points_at
from ..notation import bar_beats
from ..outputs.tables import csv_text
from .report_widgets import Grid, ReportWindow, detail_text, show_detail, subsection


class CutStudio(ReportWindow):
    """Edit the cut list for the active part and preview the played route."""

    def __init__(self, work):
        part = work.active_part()
        if not part.expanded:
            raise ValueError("Switch the part to Performed order before defining a performance cut.")
        super().__init__(work.root, "Performance cuts", "940x640")
        self.work = work
        self.part = part
        self.score = part.revision.score
        self.full_route = performed(self.score)
        line = subsection(self.filters)
        ttk.Label(line, text='Cuts as first:last[:pass][=name], comma separated').pack(side="left")
        self.entry = tk.StringVar(value=format_cuts(part.cuts))
        field = ttk.Entry(line, textvariable=self.entry)
        field.pack(side="left", fill="x", expand=True, padx=8)
        field.bind("<Return>", lambda _: self.refresh())
        ttk.Button(line, text="Apply cuts", command=self.refresh).pack(side="left")
        self.action("Use these cuts when publishing", self.adopt)
        self.action("Save cut route CSV…", self.export)
        self.table = Grid(self.body, [
            ("Played", 58), ("Written bar", 92), ("Mark", 92), ("Pass", 58),
            ("Status", 110), ("Cut landmark", 360),
        ], on_pick=self.details)
        self.detail = detail_text(self.body, 5)
        self.plan = None
        self.refresh()

    def current_cuts(self):
        return parse_cuts(self.entry.get())

    def refresh(self):
        try:
            cuts = self.current_cuts()
            self.plan = plan_cuts(self.score, cuts)
        except ValueError as error:
            self.plan = None
            self.table.refresh((), lambda _: ())
            self.headline.set(f"Cut not playable: {error}")
            show_detail(self.detail, str(error))
            return
        removed = set(self.plan.removed_ordinals)
        rows = []
        for occurrence in self.full_route:
            kept = occurrence.ordinal not in removed
            index = self._kept_index(occurrence.ordinal)
            landmarks = " · ".join(point.caption() for point in points_at(self.plan.cut_points, index)) \
                if kept and index is not None else ""
            rows.append((occurrence, "Played" if kept else "Cut", landmarks))
        self.table.refresh(rows, lambda row: (
            row[0].ordinal if row[1] == "Played" else "—",
            row[0].measure.label, row[0].measure.mark, row[0].pass_no or "—",
            row[1], row[2],
        ))
        removed_beats = sum(
            bar_beats(self.full_route[ordinal - 1].measure.meter)
            for ordinal in self.plan.removed_ordinals
        )
        self.headline.set(
            f"{len(self.plan.kept)} of {len(self.full_route)} bars played · "
            f"{len(self.plan.removed_ordinals)} cut · {len(cuts)} cut definition(s) · "
            f"{removed_beats} quarter beats removed"
        )
        self.details(None)

    def _kept_index(self, ordinal):
        for index, occurrence in enumerate(self.plan.kept):
            if occurrence.ordinal == ordinal:
                return index
        return None

    def details(self, row):
        if not row:
            show_detail(self.detail, "")
            return
        occurrence, status, landmarks = row
        measure = occurrence.measure
        text = (f"{describe(occurrence)}\nWritten bar {measure.label} · source {measure.source}\n"
                f"Status in this cut edition: {status}")
        if landmarks:
            text += f"\n{landmarks}"
        show_detail(self.detail, text)

    def adopt(self):
        if self.plan is None:
            self.report_error(ValueError("Resolve the cut definition first."))
            return
        self.work.pending_cuts = self.current_cuts()
        self.work.refresh(reset=True)
        self.notice.set(f"{len(self.work.pending_cuts)} cut(s) ready — publish the part to sign this edition.")

    def export(self):
        if self.plan is None:
            self.report_error(ValueError("Resolve the cut definition first."))
            return
        columns = ("played_order", "original_occurrence", "written_bar", "rehearsal_mark", "pass",
                   "status", "cut_landmark")
        records = []
        for occurrence in self.full_route:
            kept = occurrence.ordinal not in set(self.plan.removed_ordinals)
            index = self._kept_index(occurrence.ordinal)
            landmarks = " · ".join(point.caption() for point in points_at(self.plan.cut_points, index)) \
                if kept and index is not None else ""
            records.append((
                index + 1 if kept else "", occurrence.ordinal, occurrence.measure.label,
                occurrence.measure.mark, occurrence.pass_no or "",
                "played" if kept else "cut", landmarks,
            ))
        self.save("cut-route.csv", csv_text(columns, records))
