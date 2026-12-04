"""Rotación de la clave maestra: identificador de clave, claves anteriores y rotación del archivo de clave."""
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import config

from odoo.addons.erpec_secrets import secret_store

KEY_A = 'a' * 48
KEY_B = 'b' * 48
KEY_C = 'c' * 48


@tagged('post_install', '-at_install')
class RotationCase(TransactionCase):
    def _env(self, current, previous=''):
        values = {'ERPEC_SECRET_KEY': current, 'ERPEC_SECRET_KEY_PREVIOUS': previous}
        return patch.dict(os.environ, {k: v for k, v in values.items()})

    def test_new_format_carries_the_key_id(self):
        with self._env(KEY_A):
            token = secret_store.encrypt(b'dato', 'ctx')
            kid = secret_store.current_key_id()
        self.assertTrue(token.startswith('v2:%s:' % kid))
        self.assertEqual(secret_store.token_key_id(token), kid)

    def test_legacy_v1_tokens_are_still_readable(self):
        with self._env(KEY_A):
            body = secret_store._fernet('ctx').encrypt(b'antiguo').decode('ascii')
            self.assertEqual(secret_store.decrypt('v1:' + body, 'ctx'), b'antiguo')
            self.assertEqual(secret_store.token_key_id('v1:' + body), 'v1')

    def test_previous_key_decrypts_during_rotation_and_new_encryptions_use_the_current_key(self):
        with self._env(KEY_A):
            old_token = secret_store.encrypt(b'dato', 'ctx')
            old_id = secret_store.current_key_id()
        with self._env(KEY_B, KEY_A):
            self.assertEqual(secret_store.decrypt(old_token, 'ctx'), b'dato')
            new_token = secret_store.encrypt(b'dato', 'ctx')
            self.assertNotEqual(secret_store.token_key_id(new_token), old_id)
            self.assertEqual(secret_store.token_key_id(new_token), secret_store.current_key_id())
            self.assertEqual(len(secret_store.known_keys()), 2)

    def test_missing_previous_key_gives_a_clear_error_naming_the_key_id(self):
        with self._env(KEY_A):
            token = secret_store.encrypt(b'dato', 'ctx')
            old_id = secret_store.current_key_id()
        with self._env(KEY_B):
            with self.assertRaisesRegex(secret_store.SecretError, old_id):
                secret_store.decrypt(token, 'ctx')

    def test_several_previous_keys_are_supported(self):
        with self._env(KEY_A):
            first = secret_store.encrypt(b'uno', 'ctx')
        with self._env(KEY_B, KEY_A):
            second = secret_store.encrypt(b'dos', 'ctx')
        with self._env(KEY_C, '%s,%s' % (KEY_B, KEY_A)):
            self.assertEqual(secret_store.decrypt(first, 'ctx'), b'uno')
            self.assertEqual(secret_store.decrypt(second, 'ctx'), b'dos')

    def test_key_file_rotation_keeps_the_old_key_only_for_decrypting(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('ERPEC_SECRET_KEY', None)
                os.environ.pop('ERPEC_SECRET_KEY_PREVIOUS', None)
                with patch.dict(config.options, {'data_dir': directory, 'erpec_secret_key': '', 'erpec_secret_key_previous': ''}):
                    token = secret_store.encrypt(b'dato', 'ctx')
                    old_id = secret_store.current_key_id()
                    new_id = secret_store.rotate_key_file()
                    self.assertNotEqual(new_id, old_id)
                    self.assertEqual(secret_store.current_key_id(), new_id)
                    self.assertEqual(secret_store.decrypt(token, 'ctx'), b'dato')
                    self.assertEqual(secret_store.token_key_id(secret_store.encrypt(b'x', 'ctx')), new_id)
                    self.assertTrue(os.path.exists(os.path.join(directory, secret_store.PREVIOUS_FILE)))

    def test_key_file_rotation_is_refused_when_the_key_comes_from_the_environment(self):
        with self._env(KEY_A):
            with self.assertRaisesRegex(secret_store.SecretError, 'ERPEC_SECRET_KEY_PREVIOUS'):
                secret_store.rotate_key_file()

    def test_short_keys_are_rejected(self):
        with self._env('corta'):
            with self.assertRaisesRegex(secret_store.SecretError, 'al menos'):
                secret_store.encrypt(b'x', 'ctx')

    @contextmanager
    def _key_directory(self):
        """Clave en archivo, en un directorio de datos desechable."""
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=False):
            os.environ.pop('ERPEC_SECRET_KEY', None)
            os.environ.pop('ERPEC_SECRET_KEY_PREVIOUS', None)
            with patch.dict(config.options, {'data_dir': directory, 'erpec_secret_key': '', 'erpec_secret_key_previous': ''}):
                yield Path(directory)

    def test_an_empty_or_truncated_key_file_is_never_used_as_a_key(self):
        with self._key_directory() as directory:
            for content in ('', 'corta'):
                (directory / secret_store.KEY_FILE).write_text(content, encoding='ascii')
                with self.assertRaisesRegex(secret_store.SecretError, 'al menos'):
                    secret_store.encrypt(b'dato', 'ctx')

    def test_a_key_created_by_another_process_is_kept(self):
        original = secret_store.generate_key
        with self._key_directory() as directory:
            path = directory / secret_store.KEY_FILE

            def losing_the_race():
                path.write_text(KEY_A, encoding='ascii')
                return original()

            with patch.object(secret_store, 'generate_key', losing_the_race):
                self.assertEqual(secret_store.current_key_id(), secret_store.key_id(KEY_A.encode()))
            self.assertEqual(path.read_text(encoding='ascii'), KEY_A)
            self.assertEqual([item.name for item in directory.iterdir()], [secret_store.KEY_FILE])

    def test_key_files_are_born_restricted(self):
        opened, real_open = {}, os.open

        def spy(path, flags, mode=0o777, **options):
            if flags & os.O_CREAT:
                opened[Path(path).name] = mode
            return real_open(path, flags, mode, **options)

        with self._key_directory() as directory:
            with patch.object(secret_store.os, 'open', spy):
                secret_store.current_key_id()
                secret_store.rotate_key_file()
            self.assertTrue(opened)
            self.assertEqual(set(opened.values()), {0o600}, opened)
            self.assertEqual(sorted(item.name for item in directory.iterdir()),
                             sorted([secret_store.KEY_FILE, secret_store.PREVIOUS_FILE]))
            if os.name == 'posix':
                for item in directory.iterdir():
                    self.assertEqual(stat.S_IMODE(item.stat().st_mode), 0o600, item.name)

    def test_the_assistant_explains_a_rotation_that_cannot_be_written(self):
        with self._key_directory():
            wizard = self.env['erpec.secret.rotation'].create({})
            before = secret_store.current_key_id()
            with patch.object(secret_store.os, 'replace', side_effect=OSError('disco lleno')), \
                    self.assertLogs('odoo.addons.erpec_secrets.models.rotation', 'ERROR') as logs:
                with self.assertRaisesRegex(ValidationError, 'no cambió'):
                    wizard.action_generate_and_reencrypt()
            self.assertIn('SECRET_ROTATION_WRITE', logs.output[0])
            self.assertEqual(secret_store.current_key_id(), before)

    def test_an_interrupted_rotation_leaves_the_current_key_whole(self):
        with self._key_directory() as directory:
            token = secret_store.encrypt(b'dato', 'ctx')
            before = (directory / secret_store.KEY_FILE).read_text(encoding='ascii')
            with patch.object(secret_store.os, 'replace', side_effect=OSError('disco lleno')):
                with self.assertRaisesRegex(OSError, 'disco lleno'):
                    secret_store.rotate_key_file()
            self.assertEqual((directory / secret_store.KEY_FILE).read_text(encoding='ascii'), before)
            self.assertFalse([item.name for item in directory.iterdir() if item.name.endswith('.tmp')])
            self.assertEqual(secret_store.decrypt(token, 'ctx'), b'dato')
