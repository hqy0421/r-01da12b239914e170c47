import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from scoreedition import edition, model, outputs
from scoreedition.playback import performed
from scoreedition.playback.cuts import (
    Cut, CutPoint, format_cuts, parse_cuts, plan_cuts, points_at,
)
from scoreedition.playback.guide import prepare_guide

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "reed-study.score.json"


class CutPlanning(unittest.TestCase):
    def setUp(self):
        self.project = model.load_project(SAMPLE)
        self.score = self.project.current.score

    def labels(self, plan):
        return [item.measure.label for item in plan.kept]

    def test_full_route_reference(self):
        self.assertEqual(self.labels(plan_cuts(self.score, ())),
                         ["1", "2", "3", "1", "2", "4", "5", "6", "5", "6", "7", "8"])

    def test_cutting_first_ending_keeps_shared_body_and_second_ending(self):
        plan = plan_cuts(self.score, [Cut("A", "3", "3", 1)])
        self.assertEqual(self.labels(plan),
                         ["1", "2", "1", "2", "4", "5", "6", "5", "6", "7", "8"])
        self.assertEqual(plan.removed_ordinals, (3,))
        kinds = [point.kind for point in plan.cut_points]
        self.assertEqual(kinds, ["jump", "rejoin"])
        self.assertTrue(all(point.cut.name == "A" for point in plan.cut_points))

    def test_cutting_second_ending_alone_is_rejected(self):
        # The second ending is the only path to the junction; removing it strands the repeat.
        with self.assertRaisesRegex(ValueError, "exiting ending"):
            plan_cuts(self.score, [Cut("B", "4", "4", 2)])

    def test_cutting_both_endings_collapses_repeat_into_forward_jump(self):
        plan = plan_cuts(self.score, [Cut("M", "3", "4")])
        self.assertEqual(self.labels(plan),
                         ["1", "2", "1", "2", "5", "6", "5", "6", "7", "8"])

    def test_straight_repeat_first_pass_can_be_cut(self):
        plan = plan_cuts(self.score, [Cut("C", "5", "6", 1)])
        self.assertEqual(self.labels(plan),
                         ["1", "2", "3", "1", "2", "4", "5", "6", "7", "8"])

    def test_tail_cut_shortens_piece_without_rejoin(self):
        plan = plan_cuts(self.score, [Cut("D", "7", "8")])
        self.assertEqual(self.labels(plan), ["1", "2", "3", "1", "2", "4", "5", "6", "5", "6"])

    def test_forward_cut_to_a_rejoin_bar(self):
        plan = plan_cuts(self.score, [Cut("G", "7", "7")])
        self.assertEqual(self.labels(plan)[-2:], ["6", "8"])
        captions = [point.caption() for point in plan.cut_points]
        self.assertTrue(any("rejoin at bar 8" in text for text in captions))

    def test_cut_across_rehearsal_marks_records_both_landmarks(self):
        plan = plan_cuts(self.score, [Cut("L", "6", "7")])
        # Mark C sits on bar 5/6 region and D on bar 7; the rejoin caption must name a surviving mark.
        self.assertTrue(any(point.kind == "jump" for point in plan.cut_points))
        self.assertTrue(any(point.kind == "rejoin" for point in plan.cut_points))
        self.assertEqual(self.labels(plan),
                         ["1", "2", "3", "1", "2", "4", "5", "5", "8"])

    def test_cannot_remove_every_bar_or_start_before_first(self):
        with self.assertRaisesRegex(ValueError, "every bar"):
            plan_cuts(self.score, [Cut("K", "1", "8")])
        with self.assertRaisesRegex(ValueError, "begin before the first bar"):
            plan_cuts(self.score, [Cut("P", "1", "1")])

    def test_unknown_label_and_no_match_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown bar"):
            plan_cuts(self.score, [Cut("X", "99", "99")])
        with self.assertRaisesRegex(ValueError, "matches no performed bars"):
            plan_cuts(self.score, [Cut("X", "3", "3", 2)])

    def test_overlapping_cuts_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            plan_cuts(self.score, [Cut("a", "3", "3", 1), Cut("b", "3", "3", 1)])

    def test_cut_points_index_into_kept_route(self):
        plan = plan_cuts(self.score, [Cut("A", "3", "3", 1)])
        for point in plan.cut_points:
            self.assertLess(point.index, len(plan.kept))
        jumps = points_at(plan.cut_points, 1, "jump")
        self.assertEqual(len(jumps), 1)
        self.assertEqual(jumps[0].to_mark, "A")

    def test_parse_and_format_round_trip(self):
        text = "3:3:1=First ending, 5:6:1"
        cuts = parse_cuts(text)
        self.assertEqual(cuts[0], Cut("First ending", "3", "3", 1))
        self.assertEqual(cuts[1].name, "Cut 2")
        self.assertEqual(format_cuts(cuts), "3:3:1=First ending, 5:6:1=Cut 2")

    def test_parse_rejects_bad_spec(self):
        for bad in ("3", "3:3:x", "::"):
            with self.assertRaises(ValueError):
                parse_cuts(bad)


class CutProjectionAndPersistence(unittest.TestCase):
    def setUp(self):
        self.project = model.load_project(SAMPLE)

    def test_cut_part_shortens_occurrences_and_lines_together(self):
        part = edition.project_part(self.project, self.project.current.id, "Flute",
                                    0, True, [Cut("A", "3", "3", 1)])
        self.assertEqual(len(part.occurrences), len(part.lines))
        self.assertEqual([o.measure.label for o in part.occurrences],
                         ["1", "2", "1", "2", "4", "5", "6", "5", "6", "7", "8"])
        self.assertTrue(part.cut_points)

    def test_cut_requires_performed_order(self):
        with self.assertRaisesRegex(ValueError, "performed order"):
            edition.project_part(self.project, self.project.current.id, "Flute", 0, False,
                                 [Cut("A", "3", "3", 1)])

    def test_publish_and_reload_preserve_cut_immutably(self):
        cut = [Cut("Desk cut", "3", "3", 1)]
        published = edition.publish(self.project, self.project.current.id, "Flute cut",
                                    "Flute", 0, True, cut)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.score.json"
            model.save_project(published, path)
            reloaded = model.load_project(path)
        self.assertEqual(reloaded, published)
        release = reloaded.releases[-1]
        self.assertEqual(release.cuts, tuple(cut))
        part = edition.released_part(reloaded, release)
        self.assertEqual(len(part.lines), 11)

    def test_released_cut_survives_later_working_revision(self):
        cut = [Cut("Desk cut", "3", "3", 1)]
        published = edition.publish(self.project, self.project.current.id, "Flute cut",
                                    "Flute", 0, True, cut)
        # A later correction to the working score must not alter the signed cut edition.
        from dataclasses import replace
        score = published.current.score
        corrected_bar = replace(score.measures[0], mark="AA")
        advanced = model.edit_measure(published, corrected_bar, "Renumber rehearsal mark A.")
        release = advanced.releases[-1]
        signed = edition.released_part(advanced, release)
        self.assertEqual(signed.revision.id, self.project.current.id)
        self.assertEqual(len(signed.lines), 11)
        self.assertEqual(signed.occurrences[0].measure.mark, "A")

    def test_distinct_cut_editions_open_separately(self):
        one = edition.publish(self.project, self.project.current.id, "Cut one", "Flute",
                              0, True, [Cut("a", "3", "3", 1)])
        two = edition.publish(one, one.current.id, "Cut two", "Flute",
                              0, True, [Cut("b", "7", "8")])
        self.assertEqual(len(two.releases), 3)
        first = edition.released_part(two, two.releases[-2])
        second = edition.released_part(two, two.releases[-1])
        self.assertEqual(len(first.lines), 11)
        self.assertEqual(len(second.lines), 10)


class CutOutputsAndPlayback(unittest.TestCase):
    def setUp(self):
        self.project = model.load_project(SAMPLE)
        self.part = edition.project_part(self.project, self.project.current.id, "Flute",
                                         0, True, [Cut("A", "3", "3", 1)])

    def test_musicxml_carries_cut_landmarks_and_field(self):
        xml = ET.fromstring(outputs.musicxml(self.part))
        self.assertEqual(len(xml.findall("./part/measure")), 11)
        words = [node.text for node in xml.findall(".//direction/direction-type/words")]
        self.assertTrue(any("Cut A" in text for text in words))
        field = xml.findall('.//miscellaneous-field[@name="performance-cuts"]')
        self.assertTrue(field and "3" in field[0].text)

    def test_print_html_shows_cut_captions_and_header(self):
        html = outputs.print_html(self.part)
        self.assertEqual(html.count("<svg "), 11)
        self.assertIn("Cut A", html)
        self.assertIn("cuts:", html)

    def test_playback_guide_and_cues_follow_cut_route(self):
        full = edition.project_part(self.project, self.project.current.id, "Flute", 0, True)
        cut_guide = prepare_guide(self.part, tempo=120, count_in=False)
        full_guide = prepare_guide(full, tempo=120, count_in=False)
        self.assertEqual(len(cut_guide.ticks), 11)
        self.assertEqual(len(full_guide.ticks), 12)
        self.assertLess(cut_guide.duration, full_guide.duration)
        self.assertEqual([tick.label for tick in cut_guide.ticks],
                         [o.measure.label for o in self.part.occurrences])


if __name__ == "__main__":
    unittest.main()
