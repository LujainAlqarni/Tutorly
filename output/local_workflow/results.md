## Quiz results
**Score: 3/5 (60%)**

### 1. Correct
Your answer: **D** — Whether `value` is in `container`
Correct answer: **D** — Whether `value` is in `container`

`in` is a membership test that checks whether a value is in a container.

### 2. Needs practice
Your answer: **A** — Whether `value` is in `container`
Correct answer: **C** — Whether `value` is not in `container`

`not in` is a membership test that checks whether a value is not in a container.

### 3. Correct
Your answer: **B** — `and`
Correct answer: **B** — `and`

The two comparisons are combined using the Boolean operator `and`.

### 4. Needs practice
Your answer: **A** — Both comparisons check whether `item` is contained in a collection.
Correct answer: **B** — `item in items` checks membership, and `item is selected` checks whether they are the same object.

`in` tests whether a value belongs to a container, while `is` compares whether two names refer to the same object.

### 5. Correct
Your answer: **A** — `(A and (not B)) or C`
Correct answer: **A** — `(A and (not B)) or C`

The stated precedence makes `not` apply to `B` first, then combines that result with `A` using `and`, and finally combines the result with `C` using `or`.

### Tutor feedback
You answered 3 of 5 correctly on boolean_conditions_skill (easy). This skill stays at easy. Next: del_statement_skill at easy.
These operators are easy to mix up at first. Keep practicing, and their different jobs will become clearer.
Q1. Correct. `in` is a membership test that checks whether a value is in a container.
Q2. Not quite: you chose A, the answer is C. You chose the option about being in the container, but `not in` checks the opposite: whether the value is absent from the container. The correct option describes that absence check.
   Tip: When you see `not`, remember it reverses the membership test.
Q3. Correct. The two comparisons are combined using the Boolean operator `and`.
Q4. Not quite: you chose A, the answer is B. You chose that both comparisons test membership, but they check different things. `item in items` checks whether `item` belongs to `items`; `item is selected` checks whether both names refer to the same object.
   Tip: Keep `in` for membership and `is` for object identity.
Q5. Correct. The stated precedence makes `not` apply to `B` first, then combines that result with `A` using `and`, and finally combines the result with `C` using `or`.

**Next:** Delete list elements and variables with del · easy.