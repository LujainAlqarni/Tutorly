## Quiz results
**Score: 3/5 (60%)**

### 1. Correct
Your answer: **D** — not, and, or
Correct answer: **D** — not, and, or

Among these Boolean operators, not has the highest priority, and or has the lowest, leaving and between them.

### 2. Needs practice
Your answer: **B** — A and (not B or C)
Correct answer: **A** — (A and (not B)) or C

The expression groups with not applied to B first, then and, and finally or.

### 3. Correct
Your answer: **C** — No, because the false value of `B` determines the result
Correct answer: **C** — No, because the false value of `B` determines the result

The result of an `and` expression is determined once `B` is false, so short-circuit evaluation stops before `C`.

### 4. Needs practice
Your answer: **A** — The comparison `y < z` only
Correct answer: **B** — The comparisons `x < y` and `y < z`

Comparison operators have higher priority than the Boolean operators, including `and`.

### 5. Correct
Your answer: **A** — 'Trondheim'
Correct answer: **A** — 'Trondheim'

The expression returns `'Trondheim'`, the last evaluated argument in the chain; the supplied example shows this result.

### Tutor feedback
You answered 3 of 5 correctly on skill_conditions_and_comparisons_db03ed67e099 (easy). This skill stays at easy. Next: skill_dictionary_construction_and_operations_201d4e0d6aa7 at easy.
Keep practicing how operator priority determines grouping—you’re building a useful habit.
Q1. Correct. Among these Boolean operators, not has the highest priority, and or has the lowest, leaving and between them.
Q2. Not quite: you chose B, the answer is A. Your grouping puts `or C` inside the parentheses, so it applies only after `A` is true. In the original expression, `not B` is evaluated first, then `A and not B`, and then the result is combined with `C` using `or`: `(A and (not B)) or C`.
   Tip: Use operator priority to add parentheses: `not` first, then `and`, then `or`.
Q3. Correct. The result of an `and` expression is determined once `B` is false, so short-circuit evaluation stops before `C`.
Q4. Not quite: you chose A, the answer is B. The comparison `y < z` is not the only operation with higher priority. Both comparisons, `x < y` and `y < z`, are evaluated before the Boolean operator `and`.
   Tip: When you see comparisons joined by `and`, group each comparison first.
Q5. Correct. The expression returns `'Trondheim'`, the last evaluated argument in the chain; the supplied example shows this result.

**Next:** Dictionary construction and operations · easy.