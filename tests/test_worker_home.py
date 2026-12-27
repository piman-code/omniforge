"""조립된 앱에서 project_scope에 들어가는 파이썬 작업 프로세스는 데이터 폴더를 계정 홈과 대조한다.
그런 작업 프로세스를 HOME을 바꿔 띄우면 PORTABLE_DATA_ROOT_INVALID로 실패한다(2026-12-27 스캔 PDF).
개발 폴더는 그 대조를 하지 않아 실제 변환 검사로는 드러나지 않으므로, 띄우는 쪽 소스를 읽어 막는다."""
import ast
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / 'src' / 'omniforge'


def scoped_workers():
    return {path.name for path in SRC.glob('*.py') if 'project_scope(' in path.read_text()}


def home_in(node, tree, function):
    """Does this env expression carry a HOME key? Follows a dict, a local name and a function of the module."""
    if isinstance(node, ast.Dict):
        return any(isinstance(key, ast.Constant) and key.value == 'HOME' for key in node.keys) or \
            any(key is None and home_in(value, tree, function) for key, value in zip(node.keys, node.values))
    if isinstance(node, ast.Name):
        return any(home_in(step.value, tree, function) for step in ast.walk(function) if isinstance(step, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == node.id for target in step.targets))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return any(home_in(inner, tree, made) for made in tree.body
                   if isinstance(made, ast.FunctionDef) and made.name == node.func.id
                   for inner in ast.walk(made) if isinstance(inner, ast.Dict))
    return False


def launches_with_home(path):
    """(line, env source) of each run_process([sys.executable, ...]) in this module whose env carries HOME."""
    return [row for row in python_launches(path) if row[2]]


def python_launches(path):
    """(line, env source, carries HOME) of each run_process call that starts this Python: the command is a list
    beginning with sys.executable, written in the call or assigned to a name in the same function."""
    text = path.read_text(); tree = ast.parse(text); found = []
    def python(node, function):
        if isinstance(node, ast.List):
            return bool(node.elts) and ast.unparse(node.elts[0]) == 'sys.executable'
        if isinstance(node, ast.Name):
            return any(python(step.value, function) for step in ast.walk(function) if isinstance(step, ast.Assign)
                       and any(isinstance(target, ast.Name) and target.id == node.id for target in step.targets))
        return False
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for call in ast.walk(function):
            if not (isinstance(call, ast.Call) and getattr(call.func, 'id', getattr(call.func, 'attr', None)) == 'run_process'
                    and call.args and python(call.args[0], function)):
                continue
            for keyword in call.keywords:
                if keyword.arg == 'env':
                    found.append((call.lineno, ast.unparse(keyword.value), home_in(keyword.value, tree, function)))
    return sorted(set(found))


class WorkerHome(unittest.TestCase):
    def test_workers_that_enter_project_scope_are_started_with_the_account_home(self):
        workers = scoped_workers()
        self.assertIn('pdf_scan_ocr_worker.py', workers)
        self.assertIn('pdf_ocr_worker.py', workers)
        named = [path for path in sorted(SRC.glob('*.py'))
                 if set(re.findall(r"with_name\('([a-z_]+\.py)'\)", path.read_text())) & workers]
        # 제 파일을 작업 프로세스로 다시 띄우는 모듈(pdf_chunks 등)
        launchers = sorted(set(named) | {path for path in SRC.glob('*.py') if path.name in workers and python_launches(path)})
        self.assertIn('pdf_scan_ocr.py', [path.name for path in launchers])
        # 띄우는 자리를 하나도 못 찾은 모듈이 있으면 이 검사가 그 모듈을 못 보고 있다는 뜻이다.
        self.assertEqual([path.name for path in named if path.name not in workers and not python_launches(path)], [])
        for name in ('native_inspection.py', 'source_image.py', 'pdf_ocr.py', 'pdf_chunks.py'):
            self.assertIn(name, [path.name for path in launchers])
        self.assertEqual({path.name: launches_with_home(path) for path in launchers if launches_with_home(path)}, {})

    def test_the_check_sees_a_home_given_three_ways(self):
        for body in ("env={'PATH': '/usr/bin', 'HOME': str(work)}", 'env=made', 'env=_environment(work)'):
            source = ("import sys\ndef _environment(work):\n    value = {'HOME': str(work)}\n    return value\n"
                      "def start(work):\n    made = {'HOME': str(work)}\n"
                      "    run_process([sys.executable, '-I', str(work)], cwd=work, %s)\n" % body)
            path = Path(self.enterContext(__import__('tempfile').TemporaryDirectory())) / 'launcher.py'
            path.write_text(source)
            self.assertEqual(len(launches_with_home(path)), 1, body)
        path.write_text("import sys\ndef start(work):\n    command = [sys.executable, '-I']\n"
                        "    run_process(command, cwd=work, env={'HOME': str(work)})\n")
        self.assertEqual(len(launches_with_home(path)), 1)
        path.write_text("import sys\ndef start(work):\n    run_process([sys.executable], cwd=work, env={'PATH': '/usr/bin'})\n"
                        "    run_process(['/usr/bin/tesseract'], cwd=work, env={'HOME': str(work)})\n")
        self.assertEqual(launches_with_home(path), [])


if __name__ == '__main__':
    unittest.main()
