import pytest

from subtle import llm


@pytest.fixture(autouse=True)
def local_language_model():
    """Each test starts as llm does on import: the local model chosen, no API. A
    Controller sets what its settings choose (by default none yet) for all that follow."""
    llm.use(None)
    yield
    llm.use(None)
