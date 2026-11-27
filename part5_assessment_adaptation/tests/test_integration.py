"""Integration tests for Part 5. Test names start with the scenario number from the brief.

Run from part5_assessment_adaptation/:  python -m unittest discover -s tests -v
"""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from part5_assessment_adaptation.assessment import (Attempt, Difficulty, Question, StudentState, choose_next_skill,
                        complete_batch, decide_difficulty, grade_question, performance_summary,
                        skill_accuracy)
from part5_assessment_adaptation.integration import (get_progress, plan_next_batch, prepare_batch, question_from_pipeline,
                         skill_map_from_curriculum, state_from_dict, state_to_dict, submit_batch)
from part5_assessment_adaptation.tutor_handoff import build_tutor_payload
from part5_assessment_adaptation.tests.fixtures import CURRICULUM, answers_for, curriculum, decision, skill, verified_batch, writer_question
from part5_assessment_adaptation.tests import teammate_contracts as tc


def mcq(qid="q", skill_id="s", level=Difficulty.EASY):
    return Question(qid, skill_id, level, "2 + 2 = ?", {"A": "4", "B": "3", "C": "5", "D": "22"},
                    "A", verified=True)


def attempts(pattern, skill_id="s"):
    return [Attempt(str(i), skill_id, Difficulty.MEDIUM, "A" if m == "C" else "B", "A", m == "C")
            for i, m in enumerate(pattern)]


def level_after(pattern, current=Difficulty.MEDIUM):
    return decide_difficulty("s", current, attempts(pattern)).next_difficulty


class T01to03Grading(unittest.TestCase):
    def test_01_correct_answer_graded_true(self):
        attempt = grade_question(mcq(), "A")
        self.assertIs(attempt.correct, True)
        self.assertEqual((attempt.selected_option, attempt.correct_option), ("A", "A"))

    def test_01_lowercase_and_spaces_are_normalized(self):
        self.assertTrue(grade_question(mcq(), "  a ").correct)

    def test_02_incorrect_answer_graded_false(self):
        self.assertIs(grade_question(mcq(), "C").correct, False)

    def test_03_invalid_selections_rejected(self):
        for bad in ["E", "", " ", "AB", "1", None, 1, ["A"], {"A": 1}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                grade_question(mcq(), bad)

    def test_03_invalid_selection_in_batch_changes_nothing(self):
        state = {"attempts": [], "difficulty_by_skill": {}}
        batch = verified_batch()
        answers = answers_for(batch, "CCCCC")
        answers["q2"] = "Z"
        with self.assertRaises(ValueError):
            submit_batch(state, CURRICULUM, batch, answers)
        self.assertEqual(state, {"attempts": [], "difficulty_by_skill": {}})


class T04Verification(unittest.TestCase):
    def test_04_question_without_verified_flag_rejected(self):
        with self.assertRaises(ValueError):
            Question("x", "s", Difficulty.EASY, "?", {"A": "a", "B": "b", "C": "c", "D": "d"}, "A")

    def test_04_answer_key_alone_is_not_verification(self):
        # A Question Writer item already has correct_answer, but no Verifier approval.
        with self.assertRaises(ValueError):
            question_from_pipeline(writer_question("q1"), None, skill_id="loops", difficulty="easy")

    def test_04_rejected_or_error_status_rejected(self):
        for status in ["rejected", "error", "APPROVED", ""]:
            with self.subTest(status=status), self.assertRaises(ValueError):
                question_from_pipeline(writer_question("q1"), decision("q1", status),
                                       skill_id="loops", difficulty="easy")

    def test_04_decision_for_another_question_rejected(self):
        with self.assertRaises(ValueError):
            question_from_pipeline(writer_question("q1"), decision("q2"), skill_id="loops", difficulty="easy")

    def test_04_unapproved_question_inside_batch_rejected(self):
        batch = verified_batch()
        batch["verifications"][3]["status"] = "rejected"
        with self.assertRaises(ValueError):
            submit_batch(None, CURRICULUM, batch, answers_for(batch, "CCCCC"))
        with self.assertRaises(ValueError):
            prepare_batch(None, CURRICULUM, batch)


class T05to06BatchSize(unittest.TestCase):
    def test_05_exactly_five_questions_graded(self):
        out = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "CCCCC"))
        self.assertEqual(out["result"]["total"], 5)
        self.assertEqual(len(out["state"]["attempts"]), 5)

    def test_06_four_or_six_questions_rejected(self):
        for size in (4, 6):
            batch = verified_batch()
            batch["questions"] = [writer_question(f"q{i}", i) for i in range(size)]
            batch["verifications"] = [decision(f"q{i}") for i in range(size)]
            with self.subTest(size=size), self.assertRaises(ValueError):
                submit_batch(None, CURRICULUM, batch, {f"q{i}": "A" for i in range(size)})

    def test_06_missing_or_extra_answers_rejected(self):
        batch = verified_batch()
        short = answers_for(batch, "CCCCC")
        del short["q4"]
        extra = dict(answers_for(batch, "CCCCC"), other="A")
        for answers in (short, extra, [], None):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                submit_batch(None, CURRICULUM, batch, answers)

    def test_06_core_rejects_short_batches(self):
        with self.assertRaises(ValueError):
            decide_difficulty("s", Difficulty.EASY, attempts("CCCC"))
        with self.assertRaises(ValueError):
            complete_batch(StudentState(), [mcq(str(i)) for i in range(4)], ["A"] * 4)

    def test_06_duplicate_question_ids_rejected(self):
        batch = verified_batch()
        batch["questions"][4]["question_id"] = "q0"
        with self.assertRaises(ValueError):
            submit_batch(None, CURRICULUM, batch, {"q0": "A", "q1": "A", "q2": "A", "q3": "A"})

    def test_06_mixed_skill_batch_rejected(self):
        questions = [mcq(str(i), "s") for i in range(4)] + [mcq("4", "other")]
        with self.assertRaises(ValueError):
            complete_batch(StudentState(), questions, ["A"] * 5)


class T07to10DifficultyRules(unittest.TestCase):
    def test_07_increase_needs_80_percent_and_two_correct_at_end(self):
        for pattern in ["CCCCC", "WCCCC", "CWCCC", "CCWCC"]:
            with self.subTest(pattern=pattern):
                self.assertEqual(level_after(pattern), Difficulty.HARD)

    def test_07_80_percent_without_ending_streak_holds(self):
        for pattern in ["CCCCW", "CCCWC"]:
            with self.subTest(pattern=pattern):
                self.assertEqual(level_after(pattern), Difficulty.MEDIUM)

    def test_08_decrease_rules(self):
        cases = {"WWWWW": "accuracy 0%", "CWWWW": "accuracy 20%", "CWCWW": "40% rule",
                 "CCWWW": "60% + last three wrong", "WCCWW": "60% + two wrong at end"}
        for pattern, why in cases.items():
            with self.subTest(pattern=pattern, why=why):
                self.assertEqual(level_after(pattern), Difficulty.EASY)

    def test_09_maintain(self):
        for pattern in ["CWCWC", "WWCCC", "CWWCC", "CCWWC", "WCCCW"]:
            with self.subTest(pattern=pattern):
                self.assertEqual(level_after(pattern), Difficulty.MEDIUM)

    def test_10_boundaries_never_pass_easy_or_hard(self):
        self.assertEqual(level_after("CCCCC", Difficulty.HARD), Difficulty.HARD)
        self.assertEqual(level_after("WWWWW", Difficulty.EASY), Difficulty.EASY)

    def test_10_moves_one_level_at_most_in_every_case(self):
        import itertools
        order = [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD]
        for current in order:
            for marks in itertools.product("CW", repeat=5):
                nxt = level_after("".join(marks), current)
                self.assertLessEqual(abs(order.index(nxt) - order.index(current)), 1)


class T11to13Tracking(unittest.TestCase):
    def test_11_recent_performance_is_last_three_answers(self):
        d = decide_difficulty("s", Difficulty.MEDIUM, attempts("CCWCW"))
        self.assertEqual(d.recent_three_correct, [False, True, False])

    def test_12_streaks_count_from_the_end(self):
        d = decide_difficulty("s", Difficulty.MEDIUM, attempts("WWCCC"))
        self.assertEqual((d.ending_correct_streak, d.ending_incorrect_streak), (3, 0))
        d = decide_difficulty("s", Difficulty.MEDIUM, attempts("CCCWW"))
        self.assertEqual((d.ending_correct_streak, d.ending_incorrect_streak), (0, 2))

    def test_12_progress_streak_continues_across_batches(self):
        out = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "CCCWW"))
        b2 = verified_batch(difficulty="easy", prefix="r")
        out = submit_batch(out["state"], CURRICULUM, b2, answers_for(b2, "WWCCC"))
        stats = out["progress"]["skills"]["variables"]
        self.assertEqual(stats["current_correct_streak"], 3)
        self.assertEqual(stats["last_three_results"], [True, True, True])
        self.assertEqual(stats["last_batch_results"], [False, False, True, True, True])

    def test_13_accuracy_tracked_separately_per_skill(self):
        state = StudentState()
        complete_batch(state, [mcq(f"a{i}", "a") for i in range(5)], list("AAAAB"))
        complete_batch(state, [mcq(f"b{i}", "b") for i in range(5)], list("ABBBB"))
        stats = skill_accuracy(state)
        self.assertEqual((stats["a"]["accuracy"], stats["b"]["accuracy"]), (0.8, 0.2))
        summary = performance_summary(state)
        self.assertEqual((summary["total_correct"], summary["total_incorrect"]), (5, 5))
        self.assertEqual(summary["skills"]["b"]["incorrect"], 4)
        self.assertEqual(summary["skills"]["a"]["current_difficulty"], "easy")

    def test_13_empty_history(self):
        self.assertEqual(get_progress(None),
                         {"total_answered": 0, "total_correct": 0, "total_incorrect": 0, "skills": {}})


class T14to15SkillSelection(unittest.TestCase):
    def test_14_unattempted_prerequisite_comes_first(self):
        self.assertEqual(choose_next_skill(StudentState(), ["advanced", "base"], {"advanced": ["base"]}), "base")

    def test_14_curriculum_prerequisite_problems_rejected(self):
        bad = {
            "unknown": [skill("a", ["ghost"])],
            "cycle": [skill("a", ["b"]), skill("b", ["a"])],
            "self": [skill("a", ["a"])],
            "duplicate id": [skill("a"), skill("a")],
            "repeated prerequisite": [skill("a"), skill("b", ["a", "a"])],
        }
        for name, skills in bad.items():
            data = curriculum(topics=[{"id": "t", "name": "T", "sources": [], "skills": skills}])
            with self.subTest(name), self.assertRaises(ValueError):
                skill_map_from_curriculum(data)
        for broken in ({"topics": ["not a topic"]}, {"topics": [{"id": "t"}]}, {"topics": []}, {}):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                skill_map_from_curriculum(broken)

    def test_14_core_check_also_catches_unknown_prerequisite(self):
        with self.assertRaises(ValueError):
            choose_next_skill(StudentState(), ["a"], {"a": ["ghost"]})

    def test_15_first_exposure_in_curriculum_order_then_lowest_accuracy(self):
        state = None
        seen = []
        for _ in range(3):
            plan = plan_next_batch(state, CURRICULUM)
            seen.append((plan["skill_id"], plan["reason"]))
            batch = verified_batch(plan["skill_id"], plan["difficulty"], prefix=plan["skill_id"])
            pattern = {"variables": "CCCCC", "lists": "CWCWW", "loops": "CCCWC"}[plan["skill_id"]]
            state = submit_batch(state, CURRICULUM, batch, answers_for(batch, pattern))["state"]
        self.assertEqual(seen, [("variables", "first_exposure"), ("lists", "first_exposure"),
                                ("loops", "first_exposure")])
        plan = plan_next_batch(state, CURRICULUM)
        self.assertEqual((plan["skill_id"], plan["reason"], plan["difficulty"]),
                         ("lists", "lowest_observed_accuracy", "easy"))

    def test_15_tie_goes_to_earlier_skill(self):
        state = StudentState()
        complete_batch(state, [mcq(f"x{i}", "x") for i in range(5)], list("ABABA"))
        complete_batch(state, [mcq(f"y{i}", "y") for i in range(5)], list("ABABA"))
        self.assertEqual(choose_next_skill(state, ["y", "x"]), "y")


class T16Persistence(unittest.TestCase):
    def test_16_save_restore_round_trip_through_json_file(self):
        out = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "CCCCC"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "student.json"
            path.write_text(json.dumps(out["state"]))
            restored = json.loads(path.read_text())
        self.assertEqual(state_to_dict(state_from_dict(restored)), out["state"])
        self.assertEqual(plan_next_batch(restored, CURRICULUM)["skill_id"], "lists")

    def test_16_restart_gives_same_result_as_no_restart(self):
        b1, b2 = verified_batch(), verified_batch(difficulty="medium", prefix="r")
        live = submit_batch(None, CURRICULUM, b1, answers_for(b1, "CCCCC"))["state"]
        reloaded = json.loads(json.dumps(live))
        a = submit_batch(live, CURRICULUM, b2, answers_for(b2, "CWCWW"))
        b = submit_batch(reloaded, CURRICULUM, b2, answers_for(b2, "CWCWW"))
        self.assertEqual(a["state"], b["state"])
        self.assertEqual(a["result"], b["result"])

    def test_16_orchestrator_progress_shape_is_accepted(self):
        # feature/curriculum-validation stores progress without schema_version
        legacy = {"attempts": [{"question_id": "q", "skill_id": "s", "difficulty": "easy",
                                "selected_option": "A", "correct_option": "A", "correct": True}],
                  "difficulty_by_skill": {"s": "medium"}}
        self.assertEqual(state_from_dict(legacy).difficulty_by_skill["s"], Difficulty.MEDIUM)

    def test_16_corrupted_state_rejected(self):
        good = {"question_id": "q", "skill_id": "s", "difficulty": "easy",
                "selected_option": "A", "correct_option": "A", "correct": True}
        corrupt = [
            {"attempts": [dict(good, correct=False)]},           # flag disagrees with letters
            {"attempts": [dict(good, difficulty="expert")]},
            {"attempts": [dict(good, selected_option="E")]},
            {"attempts": [dict(good, correct="yes")]},
            {"attempts": [{k: v for k, v in good.items() if k != "skill_id"}]},
            {"attempts": [dict(good, extra=1)]},
            {"difficulty_by_skill": {"s": "impossible"}},
            {"schema_version": 99},
            {"attempts": "not a list"},
            "not a dict",
        ]
        for data in corrupt:
            with self.subTest(data=data), self.assertRaises(ValueError):
                state_from_dict(data)

    def test_16_students_do_not_share_state(self):
        first = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "CCCCC"))
        second = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "WWWWW"))
        self.assertEqual(first["result"]["accuracy"], 1.0)
        self.assertEqual(second["result"]["accuracy"], 0.0)
        self.assertIsNot(StudentState().attempts, StudentState().attempts)

    def test_16_inputs_are_never_mutated(self):
        state = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "CCCCC"))["state"]
        batch, answers = verified_batch(difficulty="medium", prefix="r"), None
        answers = answers_for(batch, "CCCCC")
        before = deepcopy((state, CURRICULUM, batch, answers))
        submit_batch(state, CURRICULUM, batch, answers)
        prepare_batch(state, CURRICULUM, batch)
        plan_next_batch(state, CURRICULUM)
        self.assertEqual(before, (state, CURRICULUM, batch, answers))


class T17QuestionGenerationAndValidation(unittest.TestCase):
    def test_17_fixtures_match_teammates_contracts(self):
        tc.QuestionBatch.model_validate({"questions": [
            {k: v for k, v in writer_question("q").items() if k not in ("question_id", "sources")}]})
        tc.VerificationResult.model_validate({"decisions": verified_batch()["verifications"]})

    def test_17_options_mapped_to_letters_in_writer_order(self):
        item = dict(writer_question("q1"), options=["loop", "each", "for", "repeat"])
        q = question_from_pipeline(item, decision("q1"), skill_id="loops", difficulty="Medium")
        self.assertEqual(q.options, {"A": "loop", "B": "each", "C": "for", "D": "repeat"})
        self.assertEqual((q.correct_option, q.difficulty, q.verified), ("C", Difficulty.MEDIUM, True))
        self.assertEqual(q.source_url, "data/sources/python/files/python_basics.txt")

    def test_17_duplicate_or_equivalent_options_rejected(self):
        for options in (["0.5", "1/2", "2", "3"], ["Paris", " paris ", "Rome", "Oslo"],
                        ["a  b", "a b", "c", "d"], ["2", "2.0", "3", "4"]):
            item = dict(writer_question("q1"), options=options, correct_answer=options[2])
            with self.subTest(options=options), self.assertRaises(ValueError):
                question_from_pipeline(item, decision("q1"), skill_id="loops", difficulty="easy")

    def test_17_bad_writer_output_rejected(self):
        bad = [dict(writer_question("q1"), correct_answer="while"),
               dict(writer_question("q1"), options=["for", "loop", "each"]),
               dict(writer_question("q1"), options=["for", "", "each", "x"]),
               dict(writer_question("q1"), question=" "),
               {k: v for k, v in writer_question("q1").items() if k != "question_id"}]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(ValueError):
                question_from_pipeline(item, decision("q1"), skill_id="loops", difficulty="easy")

    def test_17_prepare_batch_hides_answer_keys(self):
        view = prepare_batch(None, CURRICULUM, verified_batch())
        text = json.dumps(view)
        for secret in ("correct_answer", "explanation", "evidence", "verifications"):
            self.assertNotIn(secret, text)
        self.assertEqual(view["questions"][0]["options"]["A"], "for")

    def test_17_batch_at_wrong_difficulty_rejected_before_student_sees_it(self):
        with self.assertRaises(ValueError):
            prepare_batch(None, CURRICULUM, verified_batch(difficulty="hard"))


class T18Curriculum(unittest.TestCase):
    def test_18_fixture_matches_curriculum_contract(self):
        tc.Curriculum.model_validate(CURRICULUM)

    def test_18_order_and_prerequisites_from_curriculum(self):
        order, prerequisites = skill_map_from_curriculum(CURRICULUM)
        self.assertEqual(order, ["variables", "lists", "loops"])
        self.assertEqual(prerequisites["loops"], ["lists"])

    def test_18_prerequisite_listed_later_is_moved_first(self):
        data = curriculum(topics=[{"id": "t", "name": "T", "sources": [SOURCE_STUB],
                                   "skills": [skill("loops", ["lists"]), skill("lists")]}])
        self.assertEqual(skill_map_from_curriculum(data)[0], ["lists", "loops"])

    def test_18_pydantic_model_input_accepted(self):
        model = tc.Curriculum.model_validate(CURRICULUM)
        self.assertEqual(skill_map_from_curriculum(model)[0], ["variables", "lists", "loops"])

    def test_18_skill_not_in_curriculum_rejected(self):
        with self.assertRaises(ValueError):
            submit_batch(None, CURRICULUM, verified_batch("ghost"), answers_for(verified_batch(), "CCCCC"))


SOURCE_STUB = {"source": "x", "locator": None}


class T19TutorHandoff(unittest.TestCase):
    def setUp(self):
        self.out = submit_batch(None, CURRICULUM, verified_batch(), answers_for(verified_batch(), "CWCCW"))

    def test_19_payload_has_everything_part6_needs(self):
        p = self.out["tutor_payload"]
        q = p["questions"][1]
        self.assertEqual((q["selected_option"], q["selected_answer"]), ("B", "loop"))
        self.assertEqual((q["correct_option"], q["correct_answer"], q["is_correct"]), ("A", "for", False))
        self.assertEqual(q["question"], "Q1: Which keyword starts a for loop in Python?")
        self.assertTrue(q["explanation"] and q["evidence"])
        self.assertEqual((p["skill_id"], p["difficulty"]), ("variables", "easy"))
        self.assertEqual(p["performance"]["correct"], 3)
        self.assertEqual(p["skill_history"]["total"], 5)

    def test_19_payload_matches_part5_result(self):
        p, r = self.out["tutor_payload"], self.out["result"]
        self.assertEqual([q["is_correct"] for q in p["questions"]], [a["is_correct"] for a in r["answers"]])
        self.assertEqual(p["performance"]["updated_skill_difficulty"], r["updated_skill_difficulty"])

    def test_19_changing_the_payload_cannot_change_grades(self):
        p = self.out["tutor_payload"]
        p["questions"][1]["is_correct"] = True
        p["performance"]["accuracy"] = 1.0
        self.assertEqual(self.out["result"]["accuracy"], 0.6)
        self.assertFalse(self.out["state"]["attempts"][1]["correct"])

    def test_19_orchestrator_shaped_payload(self):
        batch = tc.StoredBatch.model_validate({
            "batch_id": "b1", "skill_id": "loops", "objective_id": "loops_obj1", "difficulty": "easy",
            "context": [], "questions": [dict(writer_question(f"q{i}", i), sources=[]) for i in range(5)]})
        result = tc.SubmissionResult.model_validate({
            "batch_id": "b1", "skill_id": "loops", "updated_skill_difficulty": "easy", "correct": 4,
            "total": 5, "accuracy": 0.8, "next_difficulty": "easy", "next_skill_id": "loops",
            "feedback": [{"question_id": f"q{i}", "selected_option": "B" if i == 2 else "A",
                          "correct_option": "A", "is_correct": i != 2, "explanation": "e"} for i in range(5)]})
        p = build_tutor_payload(batch.model_dump(mode="json"), result.model_dump(mode="json"))
        self.assertEqual(p["questions"][2]["selected_answer"], "loop")
        self.assertEqual(p["objective_id"], "loops_obj1")
        broken = result.model_dump(mode="json")
        broken["batch_id"] = "other"
        with self.assertRaises(ValueError):
            build_tutor_payload(batch.model_dump(mode="json"), broken)


class T20ServiceEndToEnd(unittest.TestCase):
    """Backend (Parts 7/8) does not exist yet: this runs the backend-facing functions
    through a whole session, saving state to JSON between every step."""

    def test_20_full_session_with_restart_between_batches(self):
        state, log = None, []
        script = ["CCCCC", "CCCCC", "WWWWW", "CWCCC", "CCWCC", "CCCCC"]
        for n, pattern in enumerate(script):
            plan = plan_next_batch(state, CURRICULUM)
            batch = verified_batch(plan["skill_id"], plan["difficulty"], prefix=f"b{n}_")
            view = prepare_batch(state, CURRICULUM, batch)
            self.assertEqual(len(view["questions"]), 5)
            out = submit_batch(state, CURRICULUM, batch, answers_for(batch, pattern))
            state = json.loads(json.dumps(out["state"]))      # backend saves + reloads
            log.append((plan["skill_id"], plan["difficulty"], out["result"]["updated_skill_difficulty"]))
        self.assertEqual(log, [
            ("variables", "easy", "medium"),  # first exposure, 100% -> up
            ("lists", "easy", "medium"),      # first exposure, 100% -> up
            ("loops", "easy", "easy"),        # first exposure (after its prerequisite), 0% but Easy is the floor
            ("loops", "easy", "medium"),      # weakest (0%) revisited; 80% + 3 correct at end -> up
            ("loops", "medium", "hard"),      # still weakest (40%); 80% + 2 correct at end -> up
            ("loops", "hard", "hard"),        # still weakest (53%); 100% but Hard is the ceiling
        ])
        progress = get_progress(state)
        self.assertEqual(progress["total_answered"], 30)
        self.assertEqual(progress["skills"]["loops"]["accuracy"], 13 / 20)


if __name__ == "__main__":
    unittest.main()
