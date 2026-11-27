import unittest
from part5_assessment_adaptation.assessment import (Difficulty, Attempt, Question, StudentState, grade_question,
                        decide_difficulty, complete_batch, skill_accuracy, choose_next_skill)

def attempts(values, skill="s"):
    return [Attempt(str(i), skill, Difficulty.MEDIUM, "A" if x else "B", "A", x)
            for i,x in enumerate(values)]

def questions(level=Difficulty.EASY, skill="s"):
    return [Question(str(i), skill, level, "What is AI?", {"A":"one", "B":"two", "C":"three", "D":"four"},
                     "A", "approved1", "AI is an area of computer science.", verified=True)
            for i in range(5)]

class TestAssessment(unittest.TestCase):
    def test_increase(self):
        self.assertEqual(decide_difficulty("s",Difficulty.MEDIUM,attempts([False,True,True,True,True])).next_difficulty,Difficulty.HARD)
    def test_not_increase_without_trailing_streak(self):
        self.assertEqual(decide_difficulty("s",Difficulty.MEDIUM,attempts([True,True,True,True,False])).next_difficulty,Difficulty.MEDIUM)
    def test_decrease(self):
        self.assertEqual(decide_difficulty("s",Difficulty.MEDIUM,attempts([True,True,False,False,False])).next_difficulty,Difficulty.EASY)
    def test_decrease_low_accuracy(self):
        self.assertEqual(decide_difficulty("s",Difficulty.MEDIUM,attempts([False,True,False,True,False])).next_difficulty,Difficulty.EASY)
    def test_hold(self):
        self.assertEqual(decide_difficulty("s",Difficulty.MEDIUM,attempts([True,False,True,False,True])).next_difficulty,Difficulty.MEDIUM)
    def test_boundaries(self):
        self.assertEqual(decide_difficulty("s",Difficulty.HARD,attempts([True]*5)).next_difficulty,Difficulty.HARD)
        self.assertEqual(decide_difficulty("s",Difficulty.EASY,attempts([False]*5)).next_difficulty,Difficulty.EASY)
    def test_batch(self):
        s=StudentState(); dec=complete_batch(s,questions(),["a","A","A","A","A"])
        self.assertEqual(dec.next_difficulty,Difficulty.MEDIUM)
        self.assertEqual(skill_accuracy(s)["s"]["accuracy"],1.0)
        self.assertEqual(len(s.attempts),5)
    def test_invalid_length(self):
        with self.assertRaises(ValueError):
            decide_difficulty("s",Difficulty.EASY,attempts([True]*4))
    def test_unverified_rejected(self):
        with self.assertRaises(ValueError):
            Question("x","s",Difficulty.EASY,"question",{"A":"a","B":"b","C":"c","D":"d"},"A")
    def test_skill_selection(self):
        s=StudentState()
        complete_batch(s,questions(skill="base"),["B"]*5)
        self.assertEqual(choose_next_skill(s,["base","advanced"],{"advanced":["base"]}),"advanced")

if __name__ == "__main__": unittest.main()
