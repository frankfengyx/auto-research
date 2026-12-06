"""Identity registry tests use real locks/files; only host identity discovery is substituted."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from autoresearch import gpu_identity as identities


class GpuIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.registry = self.root / 'registry'
        self.project = self.root / 'project'
        self.project.mkdir()
        original_fstat = os.fstat
        def root_owned(fd):
            fields = list(original_fstat(fd))
            fields[4] = 0  # Keep real file type, mode, link count, size, etc.
            return os.stat_result(fields)
        for patcher in (patch.dict(os.environ, {'AUTORESEARCH_SANDBOX_IDENTITY_DIR': str(self.registry)}),
                        patch.object(os, 'geteuid', return_value=0),
                        patch.object(os, 'fstat', side_effect=root_owned),
                        patch.object(identities, '_system_ids', return_value=set()),
                        patch.object(identities, '_process_ids', return_value=set()),
                        patch.object(identities, '_mapped_id_ranges', return_value=[(0, 65536)])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_stable_identity_and_distinct_projects(self):
        first = identities.gpu_identity(self.project)
        second_project = self.root / 'second'
        second_project.mkdir()
        second = identities.gpu_identity(second_project)
        self.assertNotEqual(first, second)
        self.assertEqual(identities.gpu_identity(self.project), first)
        self.assertGreaterEqual(first[0], identities.FIRST_ID)
        self.assertEqual(first[0], first[1])
        saved = json.loads((self.registry / 'identities.json').read_text())
        self.assertEqual(len(saved['projects']), 2)
        self.assertEqual((self.registry.stat().st_mode & 0o777), 0o700)
        self.assertEqual(((self.registry / 'identities.json').stat().st_mode & 0o777), 0o600)

    def test_existing_users_groups_and_processes_are_not_reused(self):
        with patch.object(identities, '_system_ids', return_value={10000, 10002}), \
             patch.object(identities, '_process_ids', return_value={10001, 10003}):
            self.assertEqual(identities.gpu_identity(self.project), (10004, 10004))

    def test_only_namespace_mapped_identities_can_be_allocated(self):
        with patch.object(identities, '_mapped_id_ranges', return_value=[(10005, 10007)]):
            self.assertEqual(identities.gpu_identity(self.project), (10005, 10005))
        with patch.object(identities, '_mapped_id_ranges', return_value=[(0, 100)]):
            with self.assertRaisesRegex(identities.IdentityError, 'outside.*namespace'):
                identities.gpu_identity(self.project)

    def test_no_valid_namespace_identity_is_an_explicit_error(self):
        with patch.object(identities, '_mapped_id_ranges', return_value=[(0, 100)]):
            with self.assertRaisesRegex(identities.IdentityError, 'namespace mapping'):
                identities.gpu_identity(self.project)
        self.assertFalse((self.registry / 'identities.json').exists())

    def test_running_project_reuses_its_saved_identity(self):
        value = identities.gpu_identity(self.project)
        with patch.object(identities, '_process_ids', return_value={value[0]}):
            self.assertEqual(identities.gpu_identity(self.project), value)

    def test_new_system_account_collision_is_rejected(self):
        value = identities.gpu_identity(self.project)
        with patch.object(identities, '_system_ids', return_value={value[0]}):
            with self.assertRaisesRegex(identities.IdentityError, 'conflicts'):
                identities.gpu_identity(self.project)

    def test_duplicate_mapping_and_corruption_are_preserved_and_rejected(self):
        identities.gpu_identity(self.project)
        path = self.registry / 'identities.json'
        for document in ('{bad json', json.dumps({'version': 1, 'projects': {
                '/a': {'uid': 10000, 'gid': 10000}, '/b': {'uid': 10000, 'gid': 10000}}})):
            with self.subTest(document=document):
                path.write_text(document)
                with self.assertRaises(identities.IdentityError):
                    identities.gpu_identity(self.project)
                self.assertEqual(path.read_text(), document)

    def test_parallel_allocations_are_unique_and_stable(self):
        projects = [self.root / f'parallel-{index}' for index in range(12)]
        for project in projects:
            project.mkdir()
        with ThreadPoolExecutor(max_workers=6) as pool:
            allocated = list(pool.map(identities.gpu_identity, projects * 2))
        self.assertEqual(allocated[:12], allocated[12:])
        self.assertEqual(len(set(allocated)), 12)
        self.assertEqual(len(json.loads((self.registry / 'identities.json').read_text())['projects']), 12)
        self.assertEqual(list(self.registry.glob('*.tmp')), [])

    def test_world_accessible_registry_is_refused_without_chmod(self):
        self.registry.mkdir(mode=0o755)
        with self.assertRaisesRegex(identities.IdentityError, '0700'):
            identities.gpu_identity(self.project)
        self.assertEqual(self.registry.stat().st_mode & 0o777, 0o755)

    def test_symlink_registry_file_is_rejected(self):
        identities.gpu_identity(self.project)
        registry_file = self.registry / 'identities.json'
        outside = self.root / 'outside'
        outside.write_text('do not modify')
        registry_file.unlink()
        registry_file.symlink_to(outside)
        with self.assertRaises(identities.IdentityError):
            identities.gpu_identity(self.project)
        self.assertEqual(outside.read_text(), 'do not modify')

    def test_root_launcher_is_required(self):
        with patch.object(os, 'geteuid', return_value=999):
            with self.assertRaisesRegex(identities.IdentityError, 'root-managed launcher'):
                identities.gpu_identity(self.project)
        self.assertFalse(self.registry.exists())

    def test_failed_atomic_publish_preserves_prior_mapping(self):
        identities.gpu_identity(self.project)
        before = (self.registry / 'identities.json').read_bytes()
        second = self.root / 'second'; second.mkdir()
        with patch.object(os, 'replace', side_effect=OSError(5, 'test publication failure')):
            with self.assertRaises(identities.IdentityError):
                identities.gpu_identity(second)
        self.assertEqual((self.registry / 'identities.json').read_bytes(), before)
        self.assertEqual(list(self.registry.glob('*.tmp')), [])


class NamespaceMappingTests(unittest.TestCase):
    def test_intersection_uses_namespace_visible_ids(self):
        with patch.object(Path, 'read_text', side_effect=[
                '0 100000 65536\n70000 200000 5000\n', '0 200000 32768\n72000 900000 10000\n']):
            self.assertEqual(identities._mapped_id_ranges(), [(0, 32768), (72000, 75000)])

    def test_empty_or_malformed_mapping_is_rejected(self):
        for content in ('', '0 100000\n', '0 100000 0\n', '-1 0 1\n'):
            with self.subTest(content=content), patch.object(Path, 'read_text', return_value=content):
                with self.assertRaises(identities.IdentityError):
                    identities._mapped_id_ranges()
