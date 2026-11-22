from rag.config import SUBJECTS
from rag.final_pipeline import build_index


def main():

    print("\n" + "=" * 60)
    print("TUTORLY - AUTOMATIC RAG INDEXING")
    print("=" * 60)

    if not SUBJECTS:
        print("\nNo subject folders found in data/sources.")
        print("Please add a subject folder and try again.")
        return

    print("\nDiscovered subjects:")

    for subject in SUBJECTS:
        print(f"- {subject}")

    successful_subjects = []
    failed_subjects = []

    print("\nStarting index update for all subjects...")

    for subject in SUBJECTS:

        print("\n" + "-" * 60)
        print(f"Processing subject: {subject}")
        print("-" * 60)

        try:
            build_index(subject)

            successful_subjects.append(subject)

            print(f"\nSUCCESS: {subject} index is ready.")

        except Exception as error:

            failed_subjects.append((subject, str(error)))

            print(f"\nERROR: Could not process {subject}.")
            print("Reason:", error)

    # Final summary
    print("\n" + "=" * 60)
    print("RAG INDEXING SUMMARY")
    print("=" * 60)

    print(f"\nSuccessful subjects: {len(successful_subjects)}")

    for subject in successful_subjects:
        print(f"- {subject}")

    print(f"\nFailed subjects: {len(failed_subjects)}")

    for subject, error in failed_subjects:
        print(f"- {subject}: {error}")

    print("\nRAG indexing process completed.")


if __name__ == "__main__":
    main()
