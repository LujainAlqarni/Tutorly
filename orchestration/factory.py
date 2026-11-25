"""Default composition; curriculum creation remains a separate explicit action."""
from agents.openrouter_client import OpenRouterClient
from .adapters import OpenRouterWriter, OpenRouterVerifier, RAGRetriever
from .orchestrator import LearningOrchestrator
from database.connection import DB_PATH
from database.shared_store import SharedDatabaseStore


def build_orchestrator(*, database=None, retriever=None, tutor=None):
    client = OpenRouterClient()
    return LearningOrchestrator(store=SharedDatabaseStore(database or DB_PATH), retriever=retriever if retriever is not None else RAGRetriever(),
        writer=OpenRouterWriter(client), verifier=OpenRouterVerifier(client), tutor=tutor)
