"""Render allowlisted learner models; no private answer key enters a quiz."""
import html
import re


def label(value):
    return re.sub(r'([\\`*_\[\]#|])', r'\\\1', html.escape(str(value), quote=False)).replace('\n',' ')


def content(value):
    """Escape raw HTML while keeping programming code spans/fences unchanged."""
    parts=re.split(r'(```[\s\S]*?```|`[^`\n]*`)',str(value))
    return ''.join(part if i%2 else html.escape(part,quote=False) for i,part in enumerate(parts))


def quiz_markdown(batch, *, skill_name=None):
    lines = [f'## Quiz: {label(skill_name or batch.skill_id)}', f'**Difficulty:** {batch.difficulty}',
             '']
    for index, question in enumerate(batch.questions, 1):
        lines += [f'### {index}. {content(question.prompt)}', '']
        lines += [f'- **{letter}.** {content(option)}' for letter, option in question.options.items()]
        lines += ['']
    return '\n'.join(lines)+ '\nReply with five letters such as `A, B, C, D, A`, or numbered answers such as `1:A, 2:B, 3:C, 4:D, 5:A`.'


def result_markdown(result, batch, *, next_skill_name=None):
    questions = {q.question_id:q for q in batch.questions}
    lines = [f'## Quiz results', f'**Score: {result.correct}/{result.total} ({result.accuracy:.0%})**', '']
    for index, feedback in enumerate(result.feedback, 1):
        question = questions[feedback.question_id]
        lines += [f'### {index}. {"Correct" if feedback.is_correct else "Needs practice"}',
                  f'Your answer: **{feedback.selected_option}** — {content(question.options[feedback.selected_option])}',
                  f'Correct answer: **{feedback.correct_option}** — {content(question.options[feedback.correct_option])}',
                  '', content(feedback.explanation), '']
    if result.tutor_feedback:
        lines += ['### Tutor feedback', result.tutor_feedback, '']
    lines += [f'**Next:** {label(next_skill_name or result.next_skill_id)} · {result.next_difficulty}.']
    return '\n'.join(lines)


def parse_answers(value, batch):
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, (list,tuple)):
        parts = list(value)
    elif isinstance(value, str):
        text = value.strip()
        numbered = re.fullmatch(r'(?:[1-5]\s*[:.)=-]?\s*[A-Da-d][\s,;]*){5}', text)
        if numbered:
            pairs = re.findall(r'([1-5])\s*[:.)=-]?\s*([A-Da-d])', text)
            if len({n for n,_ in pairs}) != 5:
                raise ValueError('Each question number must appear exactly once')
            parts = [dict(pairs)[str(i)] for i in range(1,6)]
        else:
            parts = re.split(r'[\s,;]+', text)
    else:
        raise ValueError('Supply five option letters or a question-ID answer dictionary')
    if len(parts)!=5 or any(not isinstance(p,str) or not re.fullmatch('[A-Da-d]',p.strip()) for p in parts):
        raise ValueError('Supply exactly five A-D answers, without duplicate question numbers')
    return {q.question_id:p.strip().upper() for q,p in zip(batch.questions,parts)}
