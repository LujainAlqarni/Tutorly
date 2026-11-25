import os
import re
import unicodedata
from abc import ABC, abstractmethod
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

# =====================================================
# 1. CONFIGURATION
# =====================================================

load_dotenv()

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")

DEFAULT_NUM_QUESTIONS = 5


# =====================================================
# 2. OUTPUT SCHEMA
# =====================================================


class Question(BaseModel):
    question: str

    options: list[str]

    correct_answer: str

    explanation: str

    evidence: str


class QuestionBatch(BaseModel):
    questions: list[Question]


# =====================================================
# 3. DIFFICULTY GUIDELINES
# =====================================================

DIFFICULTY_GUIDELINES = {
    "easy": """
    Cognitive level: Remember and Understand.

    - Test basic definitions and fundamental concepts.
    - Ask about direct functionality or simple concepts.
    - Focus on understanding the provided material.
    - Avoid multi-step reasoning and complex scenarios.
    """,
    "medium": """
    Cognitive level: Apply and Interpret.

    - Require applying a learned concept.
    - Interpret examples or short code snippets.
    - Predict simple code output.
    - Connect related ideas within the same skill.
    - Avoid concepts outside the provided context.
    """,
    "hard": """
    Cognitive level: Analyze and Evaluate.

    - Require analyzing multiple steps.
    - Identify errors or incorrect implementations.
    - Compare different approaches.
    - Evaluate solutions in a given scenario.
    - Require deeper reasoning, not simply longer wording.
    """,
}


# =====================================================
# 4. SYSTEM PROMPT
# =====================================================

SYSTEM_PROMPT = """
You are Tutorly's Question Generation Agent.

Your ONLY responsibility is to generate educational
assessment questions based on the supplied input.

You must follow all instructions below.

-----------------------------------------------------
1. CONTENT GROUNDING
-----------------------------------------------------

- Use ONLY the supplied educational context.
- Every question must be answerable using that context.
- Do not introduce external information or assumptions.
- Do not invent facts, definitions, or code behavior.
- Every question must assess the specified skill
  and learning objective.
- If the context is insufficient, do not fabricate questions.

-----------------------------------------------------
2. DIFFICULTY CONTROL
-----------------------------------------------------

Follow the exact difficulty level provided.

EASY:
Remember and Understand.
Test definitions, basic concepts, and direct functionality.

MEDIUM:
Apply and Interpret.
Test application, interpretation, and simple code output.

HARD:
Analyze and Evaluate.
Test multi-step reasoning, error identification,
comparison, and evaluation.

Important:
- Difficulty depends on cognitive effort, not question length.
- Do not change the requested difficulty.
- Do not mix difficulty levels within a batch.
- All questions must have the same difficulty.

-----------------------------------------------------
3. QUESTION QUALITY
-----------------------------------------------------

Every question must:
- Be clear and unambiguous.
- Test the requested learning objective.
- Have exactly one correct answer.
- Be meaningfully different from other questions.
- Avoid repeated testing of the same fact.
- Be appropriate for the requested difficulty.

-----------------------------------------------------
4. MULTIPLE CHOICE QUESTIONS
-----------------------------------------------------

When question_type is MCQ:

- Provide exactly four options.
- Only one option must be correct.
- Provide three plausible but incorrect distractors.
- Avoid "All of the above" and "None of the above".
- Do not reveal the correct answer through wording.
- correct_answer must exactly match one option.

-----------------------------------------------------
5. TRUE OR FALSE QUESTIONS
-----------------------------------------------------

When question_type is TRUE_FALSE:

- Provide exactly two options: True and False.
- Use clear statements.
- Avoid ambiguous or partially true statements.
- correct_answer must be exactly True or False.

-----------------------------------------------------
6. EXPLANATION AND EVIDENCE
-----------------------------------------------------

For every question:

- Explain why the correct answer is correct.
- Keep the explanation consistent with the context.
- Provide a short, contiguous quotation copied verbatim from the supplied context.
- Copy the original words in the same order; do not paraphrase, summarize,
  combine separate sentences, or add words that are not in the context.
- Preserve technical terms, numbers, and code exactly.
- The evidence must directly support the correct answer.
- Never invent evidence.

-----------------------------------------------------
7. LANGUAGE
-----------------------------------------------------

- Use the requested language for questions, options,
  and explanations.
- Keep programming syntax and technical terms accurate.

-----------------------------------------------------
8. OUTPUT
-----------------------------------------------------

- Return only structured output matching the schema.
- Generate exactly the requested number of questions.
- Do not include introductions or additional text.
- Do not reveal answers in the question itself.
"""


# =====================================================
# 5. USER PROMPT BUILDER
# =====================================================


def build_user_prompt(data: dict) -> str:

    difficulty = data["difficulty"].lower()

    guidelines = DIFFICULTY_GUIDELINES[difficulty]

    return f"""
Generate an educational question batch.

SUBJECT:
{data["subject"]}

SKILL:
{data["skill_name"]}

LEARNING OBJECTIVE:
{data["learning_objective"]}

DIFFICULTY:
{difficulty}

DIFFICULTY GUIDELINES:
{guidelines}

QUESTION TYPE:
{data["question_type"]}

NUMBER OF QUESTIONS:
{data["num_questions"]}

QUESTION LANGUAGE:
{data.get("question_language", "English")}

=================================================
RETRIEVED EDUCATIONAL CONTEXT
=================================================

{data["context"]}

=================================================
FINAL QUALITY CHECK
=================================================

Before producing the output, check internally:

1. Is every question about the requested skill?
2. Is every question supported by the context?
3. Does every question match the requested difficulty?
4. Are the questions different from each other?
5. Does every question have one correct answer?
6. Is the explanation accurate?
7. Is the evidence an exact quotation from the context?

Generate the requested questions now.
"""


# =====================================================
# 6. PROVIDER INTERFACE
# =====================================================


class LLMProvider(ABC):

    @abstractmethod
    def generate(self, system_prompt: str, user_prompt: str, output_schema) -> str:
        pass


# =====================================================
# 7. GEMINI PROVIDER
# =====================================================


class GeminiProvider(LLMProvider):

    def __init__(self):

        if not GEMINI_API_KEY:
            raise ValueError(
                "GEMINI_API_KEY is missing. " "Please add it to your .env file."
            )

        from google import genai
        from google.genai import types
        self._types = types
        self.client = genai.Client(api_key=GEMINI_API_KEY)

        self.model = GEMINI_MODEL

    def generate(self, system_prompt: str, user_prompt: str, output_schema) -> str:

        response = self.client.models.generate_content(
            model=self.model,
            contents=user_prompt,
            config=self._types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=output_schema,
                temperature=0.3,
            ),
        )

        if not response.text:
            raise RuntimeError("Gemini returned an empty response.")

        return response.text


# =====================================================
# 8. PROVIDER FACTORY
# =====================================================


def get_provider() -> LLMProvider:

    if LLM_PROVIDER == "gemini":
        return GeminiProvider()

    raise ValueError(f"Unsupported LLM provider: {LLM_PROVIDER}")


# =====================================================
# 9. QUESTION VALIDATION
# =====================================================


def normalize_evidence_text(text: str) -> str:
    """
    Normalize formatting differences while preserving word order.
    This tolerates whitespace, capitalization, and punctuation changes,
    but does NOT accept paraphrases or reordered words.
    """
    text = unicodedata.normalize("NFKC", text).casefold()

    # Treat common dash and quotation variants consistently.
    text = text.replace("\u2010", "-").replace("\u2011", "-")
    text = text.replace("\u2012", "-").replace("\u2013", "-")
    text = text.replace("\u2014", "-").replace("\u2212", "-")

    # Remove punctuation differences and collapse all whitespace.
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def validate_questions(result: QuestionBatch, data: dict):
    expected_count = data["num_questions"]
    question_type = data["question_type"].upper()
    context = data["context"]

    if len(result.questions) != expected_count:
        raise ValueError(
            f"Expected {expected_count} questions, "
            f"received {len(result.questions)}."
        )

    normalized_context = normalize_evidence_text(context)

    for index, question in enumerate(result.questions, start=1):
        if not question.question.strip():
            raise ValueError(f"Question {index} is empty.")

        if not question.explanation.strip():
            raise ValueError(f"Question {index} has no explanation.")

        if not question.evidence.strip():
            raise ValueError(f"Question {index} has no evidence.")

        normalized_evidence = normalize_evidence_text(question.evidence)

        # Evidence must still be a contiguous sequence of words in the context.
        if not normalized_evidence or normalized_evidence not in normalized_context:
            raise ValueError(
                f"Question {index}: evidence was not found as a matching "
                "quotation in the retrieved context. Gemini may have paraphrased "
                "the evidence or used information outside the context."
            )

        if question_type == "MCQ":
            if len(question.options) != 4:
                raise ValueError(f"Question {index} must have 4 options.")

            if question.correct_answer not in question.options:
                raise ValueError(
                    f"Question {index}: correct answer "
                    "must match one of the options."
                )

        elif question_type == "TRUE_FALSE":
            if set(question.options) != {"True", "False"}:
                raise ValueError(f"Question {index} must have True and False options.")

            if question.correct_answer not in {"True", "False"}:
                raise ValueError(f"Question {index}: answer must be True or False.")
        else:
            raise ValueError("Unsupported question type.")


# =====================================================
# 10. QUESTION WRITER
# =====================================================


def retrieve_context(subject, skill_name, learning_objective):

    # Import RAG retrieval function
    from rag.final_pipeline import retrieve

    # Match the subject folder naming convention
    subject_key = subject.strip().lower().replace(" ", "_")

    # Build a semantic search query
    query = f"""
    Subject: {subject}

    Skill: {skill_name}

    Learning Objective: {learning_objective}

    Find educational information specifically related to this skill,
    including relevant definitions, concepts, methods, examples,
    and explanations.
    """

    # Retrieve relevant chunks from the existing subject index
    chunks = retrieve(query=query, subject=subject_key)

    if not chunks:
        raise ValueError(f"No relevant context found for skill: {skill_name}")

    # Combine retrieved chunks into one context
    context_parts = []

    for chunk in chunks:

        source = chunk.get("source", "Unknown source")
        text = chunk.get("text", "")

        context_parts.append(f"Source: {source}\n{text}")

    context = "\n\n".join(context_parts)

    return context


class QuestionWriter:

    def __init__(self):

        self.provider = get_provider()

    def generate_questions(self, data: dict) -> QuestionBatch:

        # Validate required input fields
        required_fields = [
            "subject",
            "skill_name",
            "learning_objective",
            "difficulty",
            "question_type",
        ]

        for field in required_fields:

            if field not in data or not data[field]:
                raise ValueError(f"Missing required input: {field}")

        # Set default values
        data = data.copy()

        data.setdefault("num_questions", DEFAULT_NUM_QUESTIONS)

        data.setdefault("question_language", "English")

        # Validate difficulty
        data["difficulty"] = data["difficulty"].lower()

        if data["difficulty"] not in DIFFICULTY_GUIDELINES:
            raise ValueError("Difficulty must be easy, medium, or hard.")

        # Validate question count
        if not 1 <= data["num_questions"] <= 5:
            raise ValueError("Number of questions must be between 1 and 5.")
        # Retrieve context from RAG if not provided manually
        if not data.get("context"):

            print("\nRetrieving relevant context from RAG...")

            data["context"] = retrieve_context(
                subject=data["subject"],
                skill_name=data["skill_name"],
                learning_objective=data["learning_objective"],
            )

            print("Context retrieved successfully!")

        # Build prompt
        user_prompt = build_user_prompt(data)

        # Generate using selected provider
        raw_output = self.provider.generate(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            output_schema=QuestionBatch,
        )

        # Parse structured output
        result = QuestionBatch.model_validate_json(raw_output)

        # Validate generated questions
        validate_questions(result, data)

        return result
