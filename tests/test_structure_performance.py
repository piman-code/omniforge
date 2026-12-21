"""Candidate semantics stay exact while each document body is parsed once."""
from pathlib import PurePosixPath
import random,unittest
from unittest.mock import patch
from omniforge import note_operations as notes


def legacy_pairs(docs,bodies,record,parent_guidance):
    for path,doc in docs.items():
        existing={notes.resolve_wiki(path,t,docs) for t in notes.wiki_targets(notes.structure_text(bodies[path],path,record,docs))}
        for target,other in docs.items():
            if target==path or target in existing:continue
            same=PurePosixPath(path).parent==PurePosixPath(target).parent
            headings=sorted(set(doc['headings'])&set(other['headings']))
            reciprocal=path in {notes.resolve_wiki(target,t,docs) for t in notes.wiki_targets(notes.structure_text(bodies[target],target,record,docs))}
            parent=parent_guidance and PurePosixPath(path).parent.parent==PurePosixPath(target).parent and PurePosixPath(path).parent!=PurePosixPath(target).parent and PurePosixPath(target).stem.casefold() in ('readme','index','안내','목차')
            if (same and (headings or reciprocal)) or parent:yield path,target,headings,reciprocal,parent

class StructurePerformanceTests(unittest.TestCase):
    def test_candidate_order_reason_and_evidence_equal_legacy(self):
        rng=random.Random(219)
        names=['README.md','안내.md','a/index.md','a/one.md','a/two.md','a/deep/leaf.md','b/one.md','b/other.md','b/deep/leaf.md','root.md']
        for common_root in (False,True):
            prefix='vault/' if common_root else ''
            docs={prefix+p:{'headings':rng.sample(['alpha','beta','gamma','delta'],rng.randrange(4))} for p in names}
            bodies={prefix+p:'Text [[one]] [[a/two#part|alias]] [[../index]]\n```\n[[root]]\n```\n'+('[[root]]' if i%3==0 else '') for i,p in enumerate(names)}
            record={'kind':'structure','analysis_prefix':'vault' if common_root else ''}
            for guidance in (False,True):
                with self.subTest(common_root=common_root,guidance=guidance):
                    self.assertEqual(list(notes.structure_pairs(docs,bodies,record,guidance)),list(legacy_pairs(docs,bodies,record,guidance)))
    def test_large_unrelated_folders_parse_once_per_document(self):
        docs={f'folder-{i}/note.md':{'headings':['Same heading']} for i in range(150)}
        bodies={p:('Synthetic body line.\n'*300) for p in docs};real=notes.wiki_targets
        with patch.object(notes,'wiki_targets',wraps=real) as parsed:
            self.assertEqual(list(notes.structure_pairs(docs,bodies,{'kind':'structure'},True)),[])
        self.assertEqual(parsed.call_count,len(docs))
    def test_dense_pairs_keep_original_order_for_candidate_limit(self):
        docs={f'{i}.md':{'headings':['shared']} for i in range(50)};bodies={p:'plain' for p in docs}
        self.assertEqual(list(notes.structure_pairs(docs,bodies,{'kind':'structure'})),list(legacy_pairs(docs,bodies,{'kind':'structure'},False)))
