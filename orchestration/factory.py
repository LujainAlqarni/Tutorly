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
        writer=OpenRouterWriter(client), verifier=OpenRouterVerifier(client), tutor=tutor, shuffle_options=True)


def build_workflow(*, database=None, retriever=None, preparer=None, chat_tutor=None, tutor=_DEFAULT_TUTOR, artifact_dir=None,
                   context_policy=None, token_counter=None, memory_extractor=None, curriculum_policy=None):
    """Complete local interface: no HTTP routes or frontend required."""
    from database.workflow import WorkflowRepository
    from agents.conversation_tutor import ConversationTutor
    from .workflow import LearningWorkflow
    from .context import ContextManager, PromptBudget
    from database.context_memory import ContextRepository
    from agents.memory_extractor import MemoryExtractor
    core=build_orchestrator(database=database,retriever=retriever,tutor=tutor)
    if preparer is None:
        from .preparation import SubjectPreparer
        from agents.curriculum_agent import CurriculumAgent
        preparer=SubjectPreparer(curriculum_agent=CurriculumAgent(core.writer.client),artifact_dir=artifact_dir,
                                curriculum_policy=curriculum_policy)
    if retriever is None:
        core.retriever=RAGRetriever(preparer=preparer)
    return LearningWorkflow(orchestrator=core,repository=WorkflowRepository(core.store.path),
        preparer=preparer,chat_tutor=chat_tutor if chat_tutor is not None else ConversationTutor(core.writer.client),
        context_manager=ContextManager(ContextRepository(core.store.path),budget=PromptBudget(context_policy,token_counter)),
        memory_extractor=memory_extractor if memory_extractor is not None else MemoryExtractor(core.writer.client))
