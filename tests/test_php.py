from crapper.languages.php import functions_in_source
from crapper.discover import language_of, is_test_file
from crapper.coverage import parse_clover, load_bundle
from crapper.analyze import analyze_files
from crapper.runners import run_coverage


def test_drupal_hook_and_namespaced_method():
    source = r"""<?php
function demo_hook($x) { if ($x && true) { return 1; } return 0; }
namespace Drupal\demo;
trait Helper {
    public function pick($x) {
      return match ($x) { 1, 2 => 1, default => $x?->value ?? 0 };
    }
}
interface Contract { public function abstractMethod(); }
"""
    hook, method = functions_in_source(source, "demo.module")
    assert (hook.name, hook.namespace, hook.complexity) == ("demo_hook", "demo", 3)
    assert (method.name, method.namespace, method.complexity) == ("pick", r"Drupal\demo\Helper", 5)
    assert method.start_line == 5
    assert source.encode()[method.start_byte:method.end_byte].startswith(b"public function")
    assert language_of("demo.install") == "php"
    assert language_of("demo.theme") == "php"
    assert is_test_file("ExampleTest.php")


def test_clover_excludes_method_metadata_and_joins_by_path(tmp_path):
    file = tmp_path / "demo.module"
    file.write_text("<?php\nfunction f($x) {\n if ($x) return 1;\n return 0;\n}\n")
    report = tmp_path / "coverage/clover.xml"
    report.parent.mkdir()
    report.write_text(f"""<coverage><project><file name="{file}">
      <line num="2" type="method" count="1"/>
      <line num="3" type="stmt" count="3"/>
      <line num="4" type="stmt" count="0"/>
    </file></project></coverage>""")
    assert parse_clover(report.read_text())[str(file)] == {3: (1, 1), 4: (0, 1)}
    entry, = analyze_files([file], tmp_path, load_bundle(tmp_path))
    assert (entry.complexity, entry.coverage, entry.crap) == (2, 50.0, 2.5)


def test_phpunit_runner_uses_existing_binary_and_removes_failed_report(tmp_path, monkeypatch):
    file = tmp_path / "f.php"
    file.touch()
    (tmp_path / "composer.json").write_text("{}")
    binary = tmp_path / "vendor/bin/phpunit"
    binary.parent.mkdir(parents=True)
    binary.touch()
    calls = []

    def fake_run(command, cwd):
        from pathlib import Path
        calls.append((command, cwd))
        Path(command[-1]).write_text("<coverage/>")
        return 1

    monkeypatch.setattr("crapper.runners.run_shell", fake_run)
    run_coverage(tmp_path, [file], None)
    destination = tmp_path / "target/coverage/php/clover.xml"
    assert calls == [([str(binary), "--coverage-clover", str(destination)], tmp_path)]
    assert not destination.exists()
