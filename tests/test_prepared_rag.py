"""Exercise real RAG path selection with injected native/model seams, no downloads."""
import ast
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import shutil


SOURCE=ast.parse((Path(__file__).resolve().parents[1]/'rag/final_pipeline.py').read_text())


def function(name,namespace):
    node=next(n for n in SOURCE.body if isinstance(n,ast.FunctionDef) and n.name==name)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<real rag function>','exec'),namespace)
    return namespace[name]


class PreparedRAGTests(unittest.TestCase):
    def test_snapshot_load_uses_recorded_embedding_model_without_sources(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);(root/'index_store.json').write_text('{}')
            model=object()
            factory=Mock(return_value=model)
            load=Mock(return_value='saved-index')
            setup=Mock(side_effect=AssertionError('Do not use current model for old vectors'))
            env=dict(get_subject_store=lambda subject,store_dir:Path(store_dir),
                read_manifest=lambda subject,store_dir:{'_index_profile':{'embedding_model':'old-model'},'_index_config':'old'},
                _config_signature=lambda:'new',EMBEDDING_MODEL='new-model',_SNAPSHOT_MODELS={},
                HuggingFaceEmbedding=factory,setup_model=setup,
                FaissVectorStore=Mock(),StorageContext=Mock(),load_index_from_storage=load)
            self.assertEqual(function('load_index',env)('python',store_dir=root),'saved-index')
            factory.assert_called_once_with(model_name='old-model',device='cpu')
            self.assertIs(load.call_args.kwargs['embed_model'],model)
            setup.assert_not_called()

    def test_dense_and_sparse_retrieval_use_same_pinned_directory(self):
        node=SimpleNamespace(node_id='one',metadata={'source':'book','subject':'python'},get_content=lambda:'Variables store data.')
        load=Mock(return_value='pinned')
        sparse=Mock(return_value=([{'id':'one'}],SimpleNamespace(get_scores=lambda query:[1])))
        env=dict(TOP_K=1,SUBJECTS=[],load_index=load,HYBRID_SEARCH_ENABLED=True,
            DENSE_CANDIDATES=1,BM25_CANDIDATES=1,_dense_results=Mock(return_value=[]),
            _load_bm25_store=sparse,_tokenize=lambda text:text.split(),
            _rrf_merge=lambda *args:[{'node':node,'rrf_score':1}],RERANKING_ENABLED=False)
        results=function('retrieve',env)('variables','python',store_dir='/saved/snapshot/index')
        self.assertEqual(results[0]['source'],'book')
        load.assert_called_once_with('python',store_dir='/saved/snapshot/index')
        sparse.assert_called_once_with('python','/saved/snapshot/index')

    def test_build_with_frozen_documents_never_downloads_or_deletes_legacy_index(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);old=root/'legacy';old.mkdir();(old/'keep').write_text('retained')
            target=root/'new'
            index=Mock()
            index.storage_context.persist.side_effect=lambda persist_dir:(Path(persist_dir)/'index_store.json').write_text('{}')
            download=Mock(side_effect=AssertionError('Frozen sources must not be reloaded'))
            sparse=Mock();manifest=Mock()
            env=dict(SUBJECTS=['python'],setup_model=Mock(),EMBEDDING_MODEL='fixture',get_documents=download,
                create_manifest=lambda docs:{'book':{'hash':'hash'}},read_manifest=lambda *args:{},
                get_subject_store=lambda subject,path:Path(path),_config_signature=lambda:'cfg',shutil=shutil,
                convert_to_llama_documents=lambda docs,subject:docs,_make_stable_nodes=lambda docs:docs,
                _build_faiss_index=Mock(return_value=index),_build_bm25_store=sparse,save_manifest=manifest,
                CHUNK_SIZE=400,CHUNK_OVERLAP=60)
            docs=[{'text':'Frozen source','source':'book','source_id':'book'}]
            function('build_index',env)('python',documents=docs,store_dir=target,force_rebuild=True)
            download.assert_not_called()
            self.assertEqual((old/'keep').read_text(),'retained')
            sparse.assert_called_once_with(docs,'python',target)
            self.assertEqual(manifest.call_args.args[2],target)


if __name__=='__main__':unittest.main()
