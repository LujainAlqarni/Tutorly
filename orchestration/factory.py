"""Default composition; curriculum creation remains a separate explicit action."""
from agents.openrouter_client import OpenRouterClient
from .adapters import OpenRouterWriter, OpenRouterVerifier, RAGRetriever
from .orchestrator import LearningOrchestrator
from .store import SQLiteStore


def build_orchestrator(*, database='data/sessions/tutorly.sqlite3', retriever=None, tutor=None):
    client = OpenRouterClient()
    return LearningOrchestrator(store=SQLiteStore(database), retriever=retriever if retriever is not None else RAGRetriever(),
        writer=OpenRouterWriter(client), verifier=OpenRouterVerifier(client), tutor=tutor)
