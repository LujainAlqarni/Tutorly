from agents.question_writer import QuestionWriter, retrieve_context

test_input = {
    "subject": "python",
    "skill_name": "lists and tuples",
    "learning_objective": (
        "Understand the basics of lists and tuples in Python, "
        "including their properties, usage, and differences."
    ),
    "difficulty": "easy",
    "question_type": "MCQ",
    "num_questions": 5,
    "question_language": "English",
}


def main():
    print("\n" + "=" * 60)
    print("STEP 1: RETRIEVING CONTENT FROM RAG")
    print("=" * 60)
    context = retrieve_context(
        subject=test_input["subject"],
        skill_name=test_input["skill_name"],
        learning_objective=test_input["learning_objective"],
    )
    test_input["context"] = context
    print("\nRetrieved Context:\n")
    print(context)

    print("\n" + "=" * 60)
    print("STEP 2: GENERATING QUESTIONS")
    print("=" * 60)
    writer = QuestionWriter()

    # Reuse the context retrieved in STEP 1.
    # This avoids performing the same RAG retrieval a second time.

    try:
        result = writer.generate_questions(test_input)

        print("\n" + "=" * 60)
        print("GENERATED QUESTIONS")
        print("=" * 60)

        for index, question in enumerate(result.questions, start=1):
            print(f"\nQuestion {index}")
            print(question.question)

            for option in question.options:
                print("-", option)

            print("\nCorrect Answer:", question.correct_answer)
            print("Explanation:", question.explanation)
            print("Evidence:", question.evidence)
            print("-" * 60)

    except ValueError as error:
        print("\n" + "=" * 60)
        print("QUESTION VALIDATION WARNING")
        print("=" * 60)
        print("Some generated questions failed validation.")
        print("Reason:", error)
        print("\nPlease review the retrieved context or regenerate.")

    except Exception as error:
        print("\nUNEXPECTED ERROR")
        print("Reason:", error)


if __name__ == "__main__":
    main()
