"""The privileged receiver must never extract arbitrary archive paths or links."""
import importlib.util
import io
from pathlib import Path
import tarfile
import unittest

spec = importlib.util.spec_from_file_location('receive_deploy', Path(__file__).resolve().parents[1] / 'ops/production/receive_deploy.py')
receiver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receiver)


def bundle(extra=None, omit=None):
    entries = {'compose.yaml': b'name: tutorly', 'registry-token': b'ephemeral-test-token',
               'registry-user': b'ci-user', 'image-digest': b'sha256:' + b'a' * 64}
    if omit:
        entries.pop(omit)
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w:gz') as archive:
        for name, data in entries.items():
            info = tarfile.TarInfo(name); info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        if extra:
            info, data = extra
            archive.addfile(info, io.BytesIO(data))
    stream.seek(0)
    return stream


class DeploymentBundleTests(unittest.TestCase):
    def test_valid_bundle_keeps_token_in_memory(self):
        files, digest = receiver.read_bundle(bundle())
        self.assertEqual(digest, 'sha256:' + 'a' * 64)
        self.assertEqual(files['registry-token'], b'ephemeral-test-token')

    def test_archive_cannot_write_outside_release_or_replace_files(self):
        for name in ('../outside', '/etc/passwd', 'compose.yaml'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                receiver.read_bundle(bundle((tarfile.TarInfo(name), b'')))

    def test_links_and_oversized_members_are_rejected(self):
        for kind, size in ((tarfile.SYMTYPE, 0), (tarfile.REGTYPE, 262145)):
            info = tarfile.TarInfo('compose.yaml'); info.type = kind; info.size = size
            # Omit the original so the regular-file/type/size check is exercised.
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                receiver.read_bundle(bundle((info, b'x' * size), omit='compose.yaml'))

    def test_missing_members_are_rejected(self):
        with self.assertRaises(ValueError):
            receiver.read_bundle(bundle(omit='registry-token'))

    def test_invalid_commit_is_rejected_before_accessing_server_state(self):
        for sha in ('main', '../other', 'a' * 39, 'a' * 40 + ';id'):
            with self.subTest(sha=sha), self.assertRaises(ValueError):
                receiver.deploy(sha, io.BytesIO())


class ReleaseSwitchTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from unittest.mock import patch, Mock
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / 'releases').mkdir()
        self.previous = self.root / 'releases' / 'previous'
        self.previous.mkdir()
        (self.root / 'current').symlink_to(self.previous)
        (self.root / 'hostname').write_text('tutorly.example.test')
        self.sha = 'b' * 40
        for target, value in [('ROOT', self.root), ('command', Mock()),
                              ('compose', Mock())]:
            patcher = patch.object(receiver, target, value)
            patcher.start(); self.addCleanup(patcher.stop)
        patcher = patch.object(receiver.os, 'getuid', return_value=0)
        patcher.start(); self.addCleanup(patcher.stop)
        patcher = patch.object(receiver.subprocess, 'check_output', return_value=self.sha + '\n')
        patcher.start(); self.addCleanup(patcher.stop)

    def test_preflight_failure_leaves_live_release_untouched(self):
        def fail_preflight(release, *args, **kwargs):
            if args[0] == 'run':
                raise RuntimeError('bad application startup')
        receiver.compose.side_effect = fail_preflight
        with self.assertRaises(RuntimeError):
            receiver.deploy(self.sha, bundle())
        self.assertEqual((self.root / 'current').resolve(), self.previous)
        self.assertFalse(any(call.args[1] == 'up' for call in receiver.compose.call_args_list))

    def test_failed_switch_rolls_back_to_previous_containers(self):
        def fail_new_release(release, *args, **kwargs):
            if release != self.previous and args[0] == 'up':
                raise RuntimeError('new container unhealthy')
        receiver.compose.side_effect = fail_new_release
        with self.assertRaises(RuntimeError):
            receiver.deploy(self.sha, bundle())
        self.assertEqual((self.root / 'current').resolve(), self.previous)
        self.assertTrue(any(call.args[:2] == (self.previous, 'up') for call in receiver.compose.call_args_list))

    def test_success_records_digest_and_preserves_previous_release(self):
        receiver.deploy(self.sha, bundle())
        current = (self.root / 'current').resolve()
        self.assertNotEqual(current, self.previous)
        self.assertEqual((self.root / 'previous').resolve(), self.previous)
        self.assertEqual((current / 'revision').read_text().strip(), self.sha)
        self.assertIn('@sha256:' + 'a' * 64, (current / 'release.env').read_text())
        self.assertFalse(any('token' in p.name for p in current.iterdir()))
