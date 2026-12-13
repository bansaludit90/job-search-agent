import os
import tempfile

os.environ["JOBAGENT_HOME"] = tempfile.mkdtemp(prefix="jobagent-test-")
os.environ["JOBAGENT_KEY_FILE_FALLBACK"] = "1"
os.environ["JOBAGENT_LLM"] = "none"

import pytest  # noqa: E402

from app import db  # noqa: E402
from app.llm.base import NullLLM, set_llm  # noqa: E402


@pytest.fixture()
def s():
    db.init_engine("sqlite://")
    db.Base.metadata.drop_all(db.engine)
    db.Base.metadata.create_all(db.engine)
    set_llm(NullLLM())
    sess = db.SessionLocal()
    yield sess
    sess.rollback()
    sess.close()


class FakeLLM:
    name = "fake"

    def __init__(self, json_out=None, text_out=""):
        self.json_out, self.text_out = json_out, text_out

    def text(self, system, prompt, max_tokens=4000):
        return self.text_out

    def json(self, system, prompt, schema, max_tokens=4000):
        return self.json_out(prompt) if callable(self.json_out) else self.json_out
