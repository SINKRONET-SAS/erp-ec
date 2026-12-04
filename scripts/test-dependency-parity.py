"""Pruebas del verificador de paridad de dependencias."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('dependency_parity', ROOT / 'scripts' / 'check-dependency-parity.py')
parity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(parity)

WINDOWS = 'Alfa==1.0\nbeta_dos==2.0\nsolo-win==3.0\n'
LINUX = '# comentario\nalfa==1.0\nbeta.dos==2.0\nsolo-linux==4.0\n'


def compare(windows=WINDOWS, linux=LINUX):
    return parity.compare(windows, linux, {'solo-win': 'prueba'}, {'solo-linux': 'prueba'})


class DependencyParity(unittest.TestCase):
    def test_equal_versions_and_declared_platform_packages_pass(self):
        self.assertEqual(compare(), [])

    def test_a_different_version_is_reported(self):
        self.assertEqual(compare(windows=WINDOWS.replace('Alfa==1.0', 'Alfa==0.9')), ['alfa: versión distinta (windows 0.9, linux 1.0)'])

    def test_an_undeclared_single_platform_package_is_reported(self):
        self.assertEqual(compare(linux=LINUX + 'extra==1.0\n'), ['extra: solo está en linux y no es una excepción de plataforma'])

    def test_a_stale_exception_is_reported(self):
        self.assertEqual(compare(windows=WINDOWS.replace('solo-win==3.0\n', '')), ['solo-win: la excepción de windows ya no aplica'])

    def test_unpinned_and_repeated_lines_are_reported(self):
        problems = compare(windows=WINDOWS + 'gamma>=1\nalfa==1.0\n')
        self.assertEqual([item.split(' ', 1)[1] for item in problems], ['sin versión exacta: gamma>=1', 'paquete repetido: alfa'])

    def test_the_repository_files_have_parity(self):
        self.assertEqual(parity.compare(parity.WINDOWS.read_text(encoding='utf-8'), parity.LINUX.read_text(encoding='utf-8')), [])


if __name__ == '__main__':
    unittest.main()
