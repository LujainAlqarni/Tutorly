"""Exercise the actual Streamlit entrypoint without a model call or learner writes."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from streamlit.testing.v1 import AppTest
from orchestration.preparation import SubjectPreparer

with tempfile.TemporaryDirectory() as directory:
    os.environ['TUTORLY_DB'] = os.environ['TUTORLY_DB_PATH'] = directory + '/smoke.db'
    app = AppTest.from_file('/app/app.py', default_timeout=60).run()
    if app.exception:
        raise SystemExit('Streamlit startup failed: ' + '; '.join(e.message for e in app.exception))
    if not app.text_input or not app.button:
        raise SystemExit('Streamlit entrypoint did not render the sign-in form')
    course = SubjectPreparer().load('python_1')
    assert course.curriculum.subject == 'python_1'
    print('PASS: Streamlit startup, sign-in form, and bundled Python 1 integrity')
