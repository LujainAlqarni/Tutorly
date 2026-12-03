"""Tutorly Streamlit frontend.

Run with:  streamlit run app.py

A thin client over ``LearningWorkflow``: it streams the workflow's typed events,
renders Markdown replies, and shows live agent/tool progress. Subjects can be
prepared from the sidebar or with ``python -m orchestration.prepare <subject>``.
Learners sign in with a name and password (salted PBKDF2 hashes in SQLite);
learners created before passwords set one on their first sign-in.
"""
import html
import os
import re
from uuid import uuid4

import streamlit as st

from orchestration.factory import build_workflow

DATABASE = os.environ.get("TUTORLY_DB", "data/tutorly.db")
LETTERS = ("A", "B", "C", "D")
STAGE_LABELS = {
    "preparing_subject": "Starting your session",
    "preparing_verified_quiz": "Preparing a verified quiz",
    "grading_and_tutoring": "Grading your answers",
    "loading_progress": "Loading progress",
}
AVATARS = {"assistant": ":material/school:", "user": ":material/person:"}

st.set_page_config(page_title="Tutorly", page_icon=":material/school:", layout="centered")

# ---------------------------------------------------------------- look
# Palette: mint background, white surfaces, sage primary, deep forest text.
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

:root {
  --bg: #F4FAF5; --surface: #FFFFFF; --mint: #E4F3E8; --mint-2: #D3EBDA;
  --primary: #3E9466; --primary-deep: #2C7650; --ink: #1D3A2A; --muted: #667F70;
  --line: #DDEDE1; --shadow: 0 1px 2px rgba(29,58,42,.04), 0 8px 24px -12px rgba(29,58,42,.12);
}
/* Text elements only: icons are ligature fonts and must keep their own font-family. */
.stApp, .stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5,
.stApp button p, .stApp input, .stApp textarea, .stApp summary p, .stApp [data-testid="stCaptionContainer"],
.stApp [data-testid="stMarkdownContainer"], .stApp [data-baseweb="select"] div {
  font-family: 'Plus Jakarta Sans', ui-sans-serif, system-ui, sans-serif !important;
}
.stApp { background: var(--bg); }
.block-container { padding-top: 3rem; padding-bottom: 6rem; max-width: 800px; }
header[data-testid="stHeader"] { background: transparent; }
h1, h2, h3, h4 { color: var(--ink); letter-spacing: -0.02em; }
p, li { color: #2A4636; }

/* Sidebar */
[data-testid="stSidebar"] { background: linear-gradient(180deg, #EAF6ED 0%, #F1F9F3 100%); border-right: 1px solid var(--line); }
[data-testid="stSidebar"] .block-container, [data-testid="stSidebarContent"] { padding-top: 1.2rem; }
.side-label { font-size: .72rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: var(--muted); margin: 1.4rem 0 .5rem; }

/* Brand */
.brand { display: flex; align-items: center; gap: .65rem; margin-bottom: .6rem; }
.brand-mark { width: 38px; height: 38px; border-radius: 12px; display: grid; place-items: center;
  background: linear-gradient(140deg, #5DB585, #2C7650); color: #fff; font-weight: 800; font-size: 1.15rem;
  box-shadow: 0 6px 16px -6px rgba(44,118,80,.6); }
.brand-mark.lg { width: 64px; height: 64px; border-radius: 20px; font-size: 1.9rem; margin: 0 auto 1.2rem; }
.brand-name { font-weight: 800; font-size: 1.2rem; color: var(--ink); letter-spacing: -0.02em; }

.user-chip { display: flex; align-items: center; gap: .6rem; background: var(--surface); border: 1px solid var(--line);
  border-radius: 14px; padding: .55rem .7rem; margin: .4rem 0 .5rem; }
.user-chip .avatar { width: 30px; height: 30px; border-radius: 50%; background: var(--mint-2); color: var(--primary-deep);
  display: grid; place-items: center; font-weight: 700; font-size: .9rem; }
.user-chip .who { font-weight: 600; color: var(--ink); font-size: .92rem; line-height: 1.1; }
.user-chip .sub { color: var(--muted); font-size: .74rem; }

/* Hero / cards */
.hero { background: radial-gradient(120% 140% at 100% 0%, #D6EFDE 0%, #EAF6ED 45%, #FFFFFF 100%);
  border: 1px solid var(--line); border-radius: 24px; padding: 1.8rem 2rem; box-shadow: var(--shadow); margin-bottom: 1.4rem; }
.eyebrow { font-size: .74rem; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: var(--primary); }
.hero h1 { font-size: 2.1rem; font-weight: 800; margin: .25rem 0 .35rem; padding: 0; }
.hero p { color: var(--muted); margin: 0; font-size: 1rem; }
.stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: .75rem; margin-top: 1.4rem; }
.stat { background: rgba(255,255,255,.85); border: 1px solid var(--line); border-radius: 16px; padding: .8rem 1rem; }
.stat .v { font-size: 1.55rem; font-weight: 800; color: var(--ink); line-height: 1.1; }
.stat .k { font-size: .78rem; color: var(--muted); margin-top: .15rem; }

.steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: .9rem; margin: .4rem 0 1rem; }
.step { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: 1.1rem 1.1rem 1.2rem; box-shadow: var(--shadow); }
.step .n { width: 30px; height: 30px; border-radius: 10px; background: var(--mint); color: var(--primary-deep);
  display: grid; place-items: center; font-weight: 800; font-size: .9rem; margin-bottom: .7rem; }
.step .t { font-weight: 700; color: var(--ink); margin-bottom: .25rem; }
.step .d { color: var(--muted); font-size: .88rem; line-height: 1.45; }

.note { background: var(--mint); border: 1px solid var(--mint-2); color: var(--primary-deep); border-radius: 14px;
  padding: .75rem .9rem; font-size: .88rem; line-height: 1.45; }
.note.soft { background: var(--surface); border-color: var(--line); color: var(--muted); }

.skill { margin: .2rem 0 .9rem; }
.skill .row { display: flex; justify-content: space-between; font-size: .9rem; margin-bottom: .35rem; }
.skill .name { font-weight: 600; color: var(--ink); }
.skill .frac { color: var(--muted); }
.bar { height: 8px; background: var(--mint); border-radius: 999px; overflow: hidden; }
.bar > span { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #7CC79C, #3E9466); }

/* Skill map */
.sm-summary { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: .7rem .8rem; margin-bottom: .6rem; }
.sm-summary .big { font-weight: 800; color: var(--ink); font-size: 1.05rem; }
.sm-summary .small { color: var(--muted); font-size: .76rem; margin: .1rem 0 .45rem; }
.sm-next { background: var(--mint); border: 1px solid var(--mint-2); border-radius: 12px; padding: .5rem .7rem;
  margin-bottom: .7rem; font-size: .8rem; color: var(--primary-deep); line-height: 1.35; }
.sm-next b { display: block; font-size: .68rem; letter-spacing: .08em; text-transform: uppercase; margin-bottom: .1rem; }
.sm-topic { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: .5rem .6rem; margin-bottom: .45rem; }
.sm-topic-head { display: flex; justify-content: space-between; gap: .5rem; font-weight: 700; font-size: .8rem;
  color: var(--ink); margin-bottom: .25rem; line-height: 1.3; }
.sm-count { color: var(--muted); font-weight: 600; font-size: .72rem; white-space: nowrap; }
.sm-skill { display: flex; align-items: center; gap: .45rem; font-size: .76rem; color: #3A5546; padding: .18rem .3rem;
  border-radius: 8px; line-height: 1.3; }
.sm-skill.focus { background: var(--mint); color: var(--primary-deep); font-weight: 700; }
.sm-name { flex: 1; }
.sm-acc { color: var(--muted); font-size: .7rem; font-weight: 600; white-space: nowrap; }
.sm-skill.focus .sm-acc { color: var(--primary); }
.dot { width: 8px; height: 8px; border-radius: 50%; flex: none; display: inline-block; }
.dot.strong { background: #2F8A57; } .dot.mid { background: #9CCB6A; }
.dot.weak { background: #E39B6B; } .dot.new { background: transparent; border: 1.5px solid #B9CDBF; }
.sm-legend { display: flex; flex-wrap: wrap; gap: .35rem .8rem; font-size: .72rem; color: var(--muted); margin: .1rem 0 .6rem; }
.sm-legend > span { display: inline-flex; align-items: center; gap: .3rem; }
.sm-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .5rem; }
.sm-grid .sm-topic { margin: 0; }

.signin-head { text-align: center; margin: 2.5rem 0 1.6rem; }
.signin-head h1 { font-size: 2.3rem; font-weight: 800; line-height: 1.15; margin: 0 0 .6rem; padding: 0; }
.signin-head p { color: var(--muted); font-size: 1.05rem; margin: 0 auto; max-width: 460px; }
.pills { display: flex; justify-content: center; flex-wrap: wrap; gap: .5rem; margin-top: 1.4rem; }
.pill { background: var(--surface); border: 1px solid var(--line); color: var(--muted); border-radius: 999px;
  padding: .35rem .8rem; font-size: .8rem; font-weight: 500; }

.quiz-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: .2rem; }
.quiz-head .title { font-weight: 800; font-size: 1.2rem; color: var(--ink); }
.badge { background: var(--mint); color: var(--primary-deep); border-radius: 999px; padding: .2rem .65rem;
  font-size: .75rem; font-weight: 700; text-transform: capitalize; }
.qnum { font-size: .75rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--primary); margin-top: 1rem; }

/* Streamlit widgets */
[data-testid="stForm"], [data-testid="stVerticalBlockBorderWrapper"] {
  background: var(--surface); border: 1px solid var(--line) !important; border-radius: 22px; box-shadow: var(--shadow); }
[data-testid="stForm"] { padding: 1.4rem 1.5rem; }
.stButton button, .stFormSubmitButton button { border-radius: 999px; font-weight: 600; padding: .5rem 1.2rem;
  border: 1px solid var(--line); transition: all .15s ease; }
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"] {
  background: linear-gradient(135deg, #4BA574, #2F7D55); border: none; box-shadow: 0 6px 16px -8px rgba(44,118,80,.7); }
.stButton button[kind="primary"] *, .stFormSubmitButton button[kind="primaryFormSubmit"] * { color: #FFFFFF !important; }
.stButton button:hover { border-color: var(--primary); }
.stButton button[kind="primary"]:hover { filter: brightness(1.05); }
[data-testid="stSidebar"] .stButton button[kind="secondary"] { background: var(--surface); justify-content: flex-start; }
[data-testid="stSidebar"] .stButton button[kind="secondary"] > div { justify-content: flex-start; width: 100%; }
[data-testid="stSidebar"] .stButton button:disabled { background: var(--mint); border-color: var(--mint-2); opacity: 1; }
[data-testid="stSidebar"] .stButton button:disabled * { color: var(--primary-deep) !important; font-weight: 700; }
[data-testid="stTextInput"] input { border-radius: 14px; padding: .7rem .9rem; }

[data-testid="stRadioGroup"] { gap: .45rem; display: flex; flex-direction: column; margin-top: .35rem; }
[data-testid="stRadioGroup"] > div { width: 100%; }
[data-testid="stRadioOption"] {
  background: #FAFDFB; border: 1px solid var(--line); border-radius: 14px; padding: .65rem .9rem; width: 100%;
  margin: 0; transition: all .12s ease; cursor: pointer; }
[data-testid="stRadioOption"]:hover { border-color: #A9D5B9; background: #F3FAF5; }
[data-testid="stRadioOption"]:has(input:checked) {
  border-color: var(--primary); background: var(--mint); box-shadow: 0 0 0 3px rgba(62,148,102,.12); }
[data-testid="stRadioOption"]:has(input:checked) p { font-weight: 600; color: var(--primary-deep); }

[data-testid="stChatMessage"] { background: var(--surface); border: 1px solid var(--line); border-radius: 20px;
  padding: 1rem 1.2rem; margin-bottom: .75rem; box-shadow: var(--shadow); }
[data-testid="stChatMessage"]:has(.from-user) { background: #E9F5EC; border-color: #D3EBDA; box-shadow: none;
  margin-left: auto; max-width: 85%; }
[data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] { background: linear-gradient(140deg, #5DB585, #2C7650);
  color: #fff; border: none; border-radius: 10px; }
[data-testid="stChatMessage"]:has(.from-user) [data-testid^="stChatMessageAvatar"] { background: #FFFFFF; color: var(--primary-deep); }
[data-testid="stChatMessage"] [data-testid^="stChatMessageAvatar"] * { color: inherit !important; }
[data-testid="stChatMessage"] h1, [data-testid="stChatMessage"] h2 { font-size: 1.3rem; font-weight: 800; margin: .1rem 0 .4rem; padding: 0; }
[data-testid="stChatMessage"] h3 { font-size: 1rem; font-weight: 700; margin: 1rem 0 .3rem; padding: 0; color: var(--primary-deep); }
[data-testid="stChatMessage"] h4 { font-size: .95rem; margin: .8rem 0 .3rem; padding: 0; }
[data-testid="stChatMessage"] p { margin-bottom: .45rem; line-height: 1.6; }
[data-testid="stChatMessage"] code { background: var(--mint); color: var(--primary-deep); border-radius: 6px; }
.from-user, .from-assistant { display: none; }
[data-testid="stBottom"] > div, [data-testid="stBottomBlockContainer"] { background: var(--bg); }
[data-testid="stChatInput"] { border-radius: 18px; border: 1px solid var(--line); background: var(--surface); box-shadow: var(--shadow); }
[data-testid="stExpander"] details { border-radius: 16px; border: 1px solid var(--line); background: var(--surface); }
[data-testid="stStatusWidget"], [data-testid="stExpander"] summary { font-weight: 600; }
hr { border-color: var(--line) !important; }
</style>
""", unsafe_allow_html=True)


def esc(value):
    return html.escape(str(value), quote=True)


def html_block(markup):
    st.markdown(markup, unsafe_allow_html=True)


def soft_breaks(text):
    """Keep single line breaks from the backend's Markdown (outside code fences) instead of joining lines."""
    parts = re.split(r"(```[\s\S]*?```)", text or "")
    return "".join(p if i % 2 else re.sub(r"(?<!\n)\n(?!\n)", "  \n", p) for i, p in enumerate(parts))


# The backend's quiz Markdown ends with typing instructions; answers are chosen in the form here instead.
TYPED_ANSWER_HINT = re.compile(r"\n*Reply with five letters such as[^\n]*", re.IGNORECASE)


def for_display(text):
    return soft_breaks(TYPED_ANSWER_HINT.sub("", text or ""))


def message(role, text):
    """One chat bubble; the hidden marker lets CSS style learner and tutor bubbles differently."""
    with st.chat_message(role, avatar=AVATARS[role]):
        html_block(f'<span class="from-{role}"></span>')
        st.markdown(for_display(text))


# ---------------------------------------------------------------- backend
@st.cache_resource(show_spinner="Loading Tutorly…")
def get_workflow():
    return build_workflow(database=DATABASE)


def subject_options(workflow):
    """(subject, is_prepared) pairs; only prepared subjects can start sessions."""
    preparer = workflow.preparer
    return [(s, (preparer.artifacts / s / "active.json").exists()) for s in preparer.available_subjects()]


def pretty(subject):
    return {"ml_1": "ML 1"}.get(subject, subject.replace("_", " ").title())


def skill_name(workflow, session_id, skill_id):
    try:
        return workflow._skill_name(session_id, skill_id)
    except Exception:
        return skill_id


def list_sessions(workflow, student_id):
    sessions = []
    for conv in workflow.repository.history.list_conversations(student_id, limit=50):
        sid = conv.get("orchestration_session_id")
        if not sid:
            continue
        try:
            view = workflow.orchestrator.get_session(sid)
        except Exception:
            continue
        sessions.append({"session_id": sid, "subject": view.subject, "updated": conv.get("updated_at", "") or "",
                         "quizzes": view.completed_batches})
    return sessions


# ---------------------------------------------------------------- skill map
SKILL_STATES = {  # key: (label, css class)
    "strong": ("Strong", "strong"), "mid": ("Getting there", "mid"),
    "weak": ("Needs practice", "weak"), "new": ("Not started", "new"),
}


def skill_state(stats):
    if not stats or not stats.get("total"):
        return "new"
    acc = stats.get("accuracy", 0.0)
    return "strong" if acc >= 0.8 else "mid" if acc >= 0.5 else "weak"


def focus_skill(view, record):
    """The skill being quizzed now, or the one the adaptation engine recommended after the last quiz."""
    if view.pending_batch:
        return view.pending_batch.skill_id
    completed = list(record.completed.values())
    return completed[-1].result.next_skill_id if completed else None


def plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def topic_html(topic, perf, focus, focus_label="Next"):
    practiced = sum(1 for s in topic.skills if perf.get(s.id, {}).get("total"))
    rows = []
    for skill in topic.skills:
        stats = perf.get(skill.id)
        state = skill_state(stats)
        label, cls = SKILL_STATES[state]
        detail = f"{stats['accuracy']:.0%}" if state != "new" else ""
        rows.append(f'<div class="sm-skill{" focus" if skill.id == focus else ""}" title="{label}">'
                    f'<span class="dot {cls}"></span><span class="sm-name">{esc(skill.name)}</span>'
                    f'<span class="sm-acc">{focus_label if skill.id == focus else detail}</span></div>')
    return (f'<div class="sm-topic"><div class="sm-topic-head"><span>{esc(topic.name)}</span>'
            f'<span class="sm-count">{practiced}/{len(topic.skills)}</span></div>{"".join(rows)}</div>')


def visible_topics(topics, perf, focus, around=4):
    """Topics worth showing in the sidebar: practiced ones, the focus topic, and the next few after it."""
    marks = [i for i, t in enumerate(topics)
             if any(s.id == focus or perf.get(s.id, {}).get("total") for s in t.skills)]
    if not marks:
        return list(range(min(around + 1, len(topics))))
    focus_idx = next((i for i, t in enumerate(topics) if any(s.id == focus for s in t.skills)), marks[-1])
    keep = set(marks[-6:]) | set(range(focus_idx, min(focus_idx + around + 1, len(topics))))
    return sorted(keep)


def matching_topics(topics, query, limit=None):
    q = query.strip().casefold()
    hits = [i for i, t in enumerate(topics)
            if q in t.name.casefold() or any(q in s.name.casefold() for s in t.skills)]
    return hits[:limit] if limit else hits


def skill_map_summary(topics, perf):
    skills = [s for t in topics for s in t.skills]
    practiced = sum(1 for s in skills if perf.get(s.id, {}).get("total"))
    strong = sum(1 for s in skills if skill_state(perf.get(s.id)) == "strong")
    return len(skills), practiced, strong


LEGEND = ('<div class="sm-legend">' + "".join(
    f'<span><span class="dot {cls}"></span>{label}</span>' for label, cls in SKILL_STATES.values()) + "</div>")


@st.dialog("Full skill map", width="large")
def full_skill_map(topics, perf, focus, focus_label="Next"):
    html_block(LEGEND)
    query = st.text_input("Search topics and skills", placeholder="e.g. dictionaries, recursion, files")
    indices = matching_topics(topics, query) if query.strip() else list(range(len(topics)))
    if not indices:
        st.caption("No topics match that search.")
        return
    per_page = 12
    pages = (len(indices) + per_page - 1) // per_page
    page = st.number_input(f"Page (of {pages})", 1, pages, 1) if pages > 1 else 1
    start = (page - 1) * per_page
    chunk = indices[start: start + per_page]
    st.caption(f"Showing {start + 1}–{start + len(chunk)} of {len(indices)} topics")
    html_block('<div class="sm-grid">' + "".join(topic_html(topics[i], perf, focus, focus_label) for i in chunk)
               + "</div>")


def run_stream(events, *, on_complete=None, show_text=True):
    """Consume a workflow stream: live progress in a status box, Markdown deltas below it.

    show_text=False keeps only the progress box (used for quizzes, which reappear as a clickable form).
    """
    st.session_state.last_error = None
    status_box = st.status("Working…", expanded=False)
    steps = {}
    text_slot = st.empty()
    buffer = ""
    reply = None
    try:
        for event in events:
            if event.type == "status":
                status_box.update(label=STAGE_LABELS.get(event.stage, "Working…") + "…")
            elif event.type == "progress":
                step = event.progress
                icon = {"started": ":material/progress_activity:", "succeeded": ":material/check_circle:",
                        "failed": ":material/error:", "cancelled": ":material/block:"}[step.status]
                attempt = f" · attempt {step.attempt}" if step.attempt and step.attempt > 1 else ""
                took = f" · {step.duration_ms / 1000:.1f}s" if step.duration_ms is not None else ""
                steps[step.step_id] = f"{icon} {step.label}{attempt}{took}"
                if step.status == "started":
                    status_box.update(label=step.label + "…")
                status_box.markdown("\n\n".join(steps.values()))
            elif event.type == "delta":
                buffer += event.text or ""
                if show_text:
                    text_slot.markdown(for_display(buffer) + " ▌")
            elif event.type == "complete":
                reply = event.reply
                if show_text:
                    text_slot.markdown(for_display(reply.markdown))
                status_box.update(label="Quiz ready" if not show_text else "Done", state="complete")
            elif event.type == "error":
                status_box.update(label="Something went wrong", state="error")
                st.session_state.last_error = f"{event.text} (`{event.error_code}`)"
                text_slot.empty()
    finally:
        events.close()
    if reply is not None and on_complete:
        on_complete(reply)
    return reply


# ---------------------------------------------------------------- state
ss = st.session_state
ss.setdefault("student_id", None)
ss.setdefault("student_name", "")
ss.setdefault("session_id", None)
ss.setdefault("last_error", None)
ss.setdefault("pending_action", None)  # queued action run after the page re-renders

try:
    workflow = get_workflow()
except Exception as exc:  # missing API key, bad DB path, etc.
    st.error(f"Tutorly could not start: {exc}")
    st.info("Check your `.env` (OpenRouter key) and dependencies, then reload.")
    st.stop()


# ---------------------------------------------------------------- sign-in
if ss.student_id is None:
    html_block("""
      <div class="signin-head">
        <div class="brand-mark lg">T</div>
        <h1>Learn with a tutor<br>that adapts to you</h1>
        <p>Short verified quizzes, honest feedback, and a tutor you can ask anything, grounded in real course material.</p>
      </div>""")
    left, mid, right = st.columns([1, 3, 1])
    with mid:
        sign_in_tab, sign_up_tab = st.tabs(["Sign in", "Create account"])
        attempt = None
        with sign_in_tab:
            with st.form("signin", border=True):
                name = st.text_input("Name", placeholder="Your name", key="signin-name")
                password = st.text_input("Password", type="password", key="signin-password")
                if st.form_submit_button("Sign in", type="primary", use_container_width=True):
                    attempt = (workflow.sign_in, name, password)
                st.caption("Already used Tutorly before passwords? Sign in with your name and choose a password; "
                           "your sessions and progress are kept.")
        with sign_up_tab:
            with st.form("signup", border=True):
                new_name = st.text_input("Name", placeholder="Your name", key="signup-name")
                new_password = st.text_input("Password", type="password", key="signup-password",
                                             help="At least 8 characters.")
                confirm = st.text_input("Confirm password", type="password", key="signup-confirm")
                if st.form_submit_button("Create account", type="primary", use_container_width=True):
                    attempt = (workflow.sign_up, new_name, new_password) if new_password == confirm else "mismatch"
        if attempt == "mismatch":
            st.error("The passwords don't match.")
        elif attempt:
            action, entered_name, entered_password = attempt
            try:
                ss.student_id, claimed = action(entered_name, entered_password)
                ss.student_name = entered_name.strip()
                ss.auth_notice = "Password set. You'll need it to sign in from now on." if claimed else None
                st.rerun()
            except ValueError as exc:  # AuthError subclasses ValueError and carries a learner-safe message
                st.error(str(exc))
    html_block("""<div class="pills"><span class="pill">Verified questions</span>
      <span class="pill">Adaptive difficulty</span><span class="pill">Source-grounded tutor</span></div>""")
    st.stop()


# ---------------------------------------------------------------- current session (loaded before the sidebar)
session = None
if ss.session_id:
    try:
        cid = workflow.repository.conversation(ss.student_id, ss.session_id)  # ownership check first
        view = workflow.orchestrator.get_session(ss.session_id)
        _, record = workflow.orchestrator._read(ss.session_id)
        session = (view, cid, record)
    except Exception:
        ss.session_id = None
        ss.last_error = "That session couldn't be opened."


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    initial = esc(ss.student_name[:1].upper() or "?")
    html_block(f"""
      <div class="brand"><div class="brand-mark">T</div><div class="brand-name">Tutorly</div></div>
      <div class="user-chip"><div class="avatar">{initial}</div>
        <div><div class="who">{esc(ss.student_name)}</div><div class="sub">Learner</div></div></div>""")
    if ss.get("auth_notice"):
        st.success(ss.auth_notice)
        ss.auth_notice = None
    if st.button("Sign out", type="tertiary", icon=":material/logout:"):
        for key in ("student_id", "session_id", "pending_action", "last_error", "auth_notice"):
            ss[key] = None
        st.rerun()

    if session:
        view, _, record = session
        topics, perf = record.curriculum.topics, view.performance
        focus = focus_skill(view, record)
        n_skills, practiced, strong = skill_map_summary(topics, perf)
        focus_name = next((s.name for t in topics for s in t.skills if s.id == focus), None)
        next_html = (f'<div class="sm-next"><b>{"Quizzing now" if view.pending_batch else "Up next"}</b>{esc(focus_name)}</div>'
                     if focus_name else '<div class="sm-next"><b>Up next</b>Chosen when you take your first quiz</div>')
        focus_label = "Now" if view.pending_batch else "Next"
        html_block(f"""<div class="side-label">Skill map</div>
          <div class="sm-summary"><div class="big">{practiced:,} of {plural(n_skills, "skill")} practiced</div>
            <div class="small">{strong:,} strong · {plural(len(topics), "topic")}</div>
            <div class="bar"><span style="width:{100 * practiced / max(n_skills, 1):.1f}%"></span></div></div>
          {next_html}{LEGEND}""")
        query = st.text_input("Find a topic or skill", placeholder="Find a topic or skill",
                              label_visibility="collapsed", key="skill-search")
        shown = matching_topics(topics, query, limit=15) if query.strip() else visible_topics(topics, perf, focus)
        if shown:
            html_block("".join(topic_html(topics[i], perf, focus, focus_label) for i in shown))
        else:
            st.caption("No topics match that search.")
        if st.button("Full skill map", icon=":material/account_tree:", use_container_width=True):
            full_skill_map(topics, perf, focus, focus_label)

    @st.fragment(run_every="3s")
    def subject_controls():
        from orchestration.preparation_jobs import preparation_status, start_preparation
        html_block('<div class="side-label">New session</div>')
        options = subject_options(workflow)
        prepared = [s for s, ok in options if ok]
        unprepared = [s for s, ok in options if not ok]
        previous = ss.get("prepared_subjects")
        ss.prepared_subjects = prepared
        if previous is not None and previous != prepared:
            st.rerun()
        if prepared:
            subject = st.selectbox("Subject", prepared, format_func=pretty, label_visibility="collapsed")
            if st.button("Start learning", type="primary", use_container_width=True, icon=":material/arrow_forward:"):
                ss.session_id = None
                ss.pending_action = ("start", subject)
                st.rerun()
        else:
            st.info("Prepare a subject below to start learning.")
        if unprepared:
            with st.expander("Prepare subjects", expanded=True):
                st.caption("Preparation uses your configured model and can take time. You can leave this page while it runs.")
                labels = {"sources": "Reading course sources", "inventory": "Identifying source concepts",
                          "outline": "Organizing the skill map", "mapping": "Connecting skills to sources",
                          "evidence": "Checking supporting evidence", "objectives": "Refining learning objectives",
                          "index": "Building the search index", "publication": "Saving the prepared course",
                          "curriculum": "Building the curriculum", "review": "Reviewing the skill map",
                          "repair": "Improving the skill map", "quality": "Completing quality checks"}
                errors = ss.setdefault("preparation_errors", {})
                for subject in unprepared:
                    st.markdown(f"**{pretty(subject)}**")
                    try:
                        info = preparation_status(workflow.preparer, subject)
                    except Exception:
                        st.error("Preparation status could not be loaded. Try refreshing the page.")
                        continue
                    state = info.get("state")
                    running = state in ("queued", "preparing")
                    if running:
                        errors.pop(subject, None)
                        phase = info.get("phase")
                        stage = (info.get("curriculum_stage") or phase) if phase == "curriculum" else phase
                        st.caption("Starting preparation…" if state == "queued" else labels.get(stage, "Preparing subject…"))
                        done, total = info.get("completed_batches"), info.get("total_batches")
                        if phase == "curriculum" and total:
                            st.progress(min(max(done or 0, 0) / total, 1.0))
                            st.caption(f"{done or 0} of {total} in this stage")
                    elif state == "failed":
                        st.warning("Preparation paused or failed. Continue to reuse completed checkpoints.")
                        st.caption(f"Status: {info.get('error_code', 'PREPARATION_FAILED')}")
                    label = "Preparing…" if running else "Continue preparation" if state == "failed" else "Prepare subject"
                    if st.button(label, key="prepare-" + subject, disabled=running, use_container_width=True,
                                 icon=":material/build:"):
                        try:
                            start_preparation(workflow.preparer, subject)
                            errors.pop(subject, None)
                            st.rerun()
                        except ValueError as error:
                            errors[subject] = str(error)
                        except Exception:
                            errors[subject] = "Preparation could not start. Please try again."
                    if subject in errors:
                        st.error(errors[subject])
                st.caption("Progress updates automatically. After an app restart, continue any interrupted preparation here.")
    subject_controls()

    sessions = list_sessions(workflow, ss.student_id)
    if sessions:
        html_block('<div class="side-label">Your sessions</div>')
        for item in sessions:
            current = item["session_id"] == ss.session_id
            quizzes = f"{item['quizzes']} quiz{'zes' if item['quizzes'] != 1 else ''}"
            if st.button(f"{pretty(item['subject'])} · {quizzes}", key="s-" + item["session_id"],
                         use_container_width=True, disabled=current,
                         icon=":material/radio_button_checked:" if current else ":material/menu_book:",
                         help=f"Last active {item['updated'][:16].replace('T', ' ')}"):
                ss.session_id = item["session_id"]
                ss.pending_action = None
                st.rerun()


# ---------------------------------------------------------------- home (no session yet)
if ss.session_id is None:
    html_block(f"""
      <div class="hero"><div class="eyebrow">Welcome back</div>
        <h1>Hi, {esc(ss.student_name)}</h1>
        <p>Pick a subject in the sidebar to start a session, or reopen one you've already begun.</p></div>""")
    action = ss.pending_action
    if action and action[0] == "start":
        ss.pending_action = None

        def _started(reply):
            ss.session_id = reply.session_id

        run_stream(workflow.stream_start(ss.student_id, action[1]), on_complete=_started)
        if ss.session_id:
            st.rerun()
    if ss.last_error:
        st.error(ss.last_error)
    html_block("""
      <div class="steps">
        <div class="step"><div class="n">1</div><div class="t">Take a quiz</div>
          <div class="d">Five questions built from curated sources and checked by a verifier.</div></div>
        <div class="step"><div class="n">2</div><div class="t">See what clicked</div>
          <div class="d">Your score, the right answers, and why, with tutor feedback.</div></div>
        <div class="step"><div class="n">3</div><div class="t">Ask and adapt</div>
          <div class="d">Ask follow-ups. The next quiz adjusts to how you did.</div></div>
      </div>""")
    st.stop()


# ---------------------------------------------------------------- active session
sid = ss.session_id
view, cid, record = session
pending = view.pending_batch
perf = view.performance
correct = sum(s.get("correct", 0) for s in perf.values())
total = sum(s.get("total", 0) for s in perf.values())
accuracy = f"{correct / total:.0%}" if total else "–"

html_block(f"""
  <div class="hero"><div class="eyebrow">Learning session</div>
    <h1>{esc(pretty(view.subject))}</h1>
    <p>{"A quiz is waiting for you below." if pending else "Take a quiz or ask the tutor anything about this subject."}</p>
    <div class="stats">
      <div class="stat"><div class="v">{view.completed_batches}</div><div class="k">Quizzes completed</div></div>
      <div class="stat"><div class="v">{total}</div><div class="k">Questions answered</div></div>
      <div class="stat"><div class="v">{accuracy}</div><div class="k">Overall accuracy</div></div>
    </div></div>""")

# Transcript. The pending quiz is shown as an interactive form below, not as text.
hidden = {f"quiz:{pending.batch_id}:a", f"quiz:{pending.batch_id}:u"} if pending else set()
for msg in workflow.repository.history.list_messages(ss.student_id, cid, limit=500):
    if msg["role"] not in ("user", "assistant") or msg.get("client_message_id") in hidden:
        continue
    message(msg["role"], msg["content"])

# Queued action (runs after the transcript so it streams in place at the bottom)
action = ss.pending_action
if action:
    ss.pending_action = None
    kind = action[0]
    if kind == "chat":
        message("user", action[1])
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        html_block('<span class="from-assistant"></span>')
        if kind == "quiz":
            chosen = action[1] if len(action) > 1 else None
            events = workflow.stream_quiz(ss.student_id, sid, skill_id=chosen)
        elif kind == "submit":
            events = workflow.stream_submit(ss.student_id, sid, action[1], action[2])
        else:
            events = workflow.stream_chat(ss.student_id, sid, action[1], request_id=action[2])
        reply = run_stream(events, show_text=kind != "quiz")
    if reply is not None:
        st.rerun()

if ss.last_error:
    st.error(ss.last_error)

# Pending quiz form
if pending:
    with st.form(f"quiz-{pending.batch_id}", border=True):
        html_block(f"""<div class="quiz-head"><span class="title">Quiz · {esc(skill_name(workflow, sid, pending.skill_id))}</span>
          <span class="badge">{esc(pending.difficulty)}</span></div>""")
        st.caption("Choose one answer for each question, then submit.")
        choices = {}
        for i, q in enumerate(pending.questions, 1):
            html_block(f'<div class="qnum">Question {i} of {len(pending.questions)}</div>')
            st.markdown(q.prompt)
            letters = [k for k in LETTERS if k in q.options] or list(q.options)
            choices[q.question_id] = st.radio(
                f"Question {i}", letters, index=None, key=f"{pending.batch_id}-{q.question_id}",
                format_func=lambda k, o=q.options: f"{k}.  {o[k]}", label_visibility="collapsed", width="stretch")
        st.write("")
        if st.form_submit_button("Submit answers", type="primary", use_container_width=True):
            missing = [i for i, v in enumerate(choices.values(), 1) if v is None]
            if missing:
                st.warning("Please answer question" + ("s " if len(missing) > 1 else " ")
                           + ", ".join(map(str, missing)) + ".")
            else:
                ss.pending_action = ("submit", pending.batch_id, dict(choices))
                st.rerun()
    html_block('<div class="note soft">Tutor chat unlocks after you submit, so the answers stay a surprise.</div>')
else:
    st.write("")
    # Learners can follow the adaptive recommendation or pick any skill to practice.
    skill_options = [None] + [s.id for t in record.curriculum.topics for s in t.skills]
    skill_labels = {s.id: f"{t.name} · {s.name}" + (f"  ({perf[s.id]['accuracy']:.0%})" if perf.get(s.id, {}).get("total") else "")
                    for t in record.curriculum.topics for s in t.skills}
    pick_col, button_col = st.columns([3, 1], vertical_alignment="bottom")
    with pick_col:
        chosen_skill = st.selectbox(
            "Practice", skill_options, key=f"practice-skill-{sid}",
            format_func=lambda k: "Recommended for you (adaptive)" if k is None else skill_labels[k],
            help="Pick any skill to practice, or let Tutorly choose the next one for you.")
    with button_col:
        label = ("Take a quiz" if view.completed_batches == 0 else "Next quiz") if chosen_skill is None else "Practice skill"
        if st.button(label, type="primary", icon=":material/quiz:", use_container_width=True):
            ss.pending_action = ("quiz", chosen_skill)
            st.rerun()

QUIZ_REQUEST = re.compile(
    r"\b(quiz me|test me|(give|start|take|try|do|want|run|have)\b.{0,40}\b(quiz|practice|test|round|questions)"
    r"|another (quiz|round|practice|set)|practice (round|questions?|quiz|test|session)"
    r"|more (practice|questions)|next quiz)\b")


def wants_quiz(text):
    """Requests for practice open the real, clickable quiz instead of a text quiz written by the tutor."""
    command = text.strip().casefold()
    if command in ("quiz", "next", "next quiz", "practice"):
        return True
    # Questions *about* a quiz ("why was question 3 wrong?") stay with the tutor.
    if re.search(r"\b(why|explain|what does|how come)\b|\bquestion \d", command):
        return False
    return bool(QUIZ_REQUEST.search(command))


prompt = st.chat_input("Finish the quiz to chat with the tutor" if pending else "Ask the tutor a question…",
                       disabled=bool(pending))
if prompt and prompt.strip():
    ss.pending_action = ("quiz",) if wants_quiz(prompt) else ("chat", prompt.strip(), str(uuid4()))
    st.rerun()
