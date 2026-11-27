"""Default composition; curriculum creation remains a separate explicit action."""
from agents.openrouter_client import OpenRouterClient
from database.history import HistoryRepository
from .tracing import ExecutionHistory
from .adapters import OpenRouterWriter, OpenRouterVerifier, RAGRetriever
from .orchestrator import LearningOrchestrator
from database.connection import DB_PATH
from database.shared_store import SharedDatabaseStore


_DEFAULT_TUTOR = object()


def build_orchestrator(*, database=None, retriever=None, tutor=_DEFAULT_TUTOR):
    path = database or DB_PATH
    store = SharedDatabaseStore(path)
    client = OpenRouterClient()
    history = ExecutionHistory(HistoryRepository(path), model=client.model)
    client.usage_observer = history.record_usage
    if tutor is _DEFAULT_TUTOR:
        from agents.tutor_agent import TutorAgent
        tutor = TutorAgent(provider=client)
    return LearningOrchestrator(store=store, history=history, retriever=retriever if retriever is not None else RAGRetriever(),
        writer=OpenRouterWriter(client), verifier=OpenRouterVerifier(client), tutor=tutor)
