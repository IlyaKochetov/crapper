import pytest
from crapper.languages.sql import functions_in_source
from crapper.analyze import analyze_files
from crapper.coverage import CoverageBundle
from crapper.discover import language_of


def test_plpgsql_routine_and_trigger_control_flow():
    source = """-- комментарий
CREATE OR REPLACE FUNCTION operational.refresh(x int) RETURNS int
LANGUAGE plpgsql AS $func$
BEGIN
 IF x > 0 AND x < 5 THEN RETURN 1;
 ELSIF x = 0 THEN RETURN 2;
 ELSE RETURN 3; END IF;
EXCEPTION WHEN others THEN RETURN 0;
END;
$func$;
CREATE FUNCTION trigger_test() RETURNS trigger LANGUAGE plpgsql
AS $$ BEGIN RETURN NEW; END $$;"""
    routine, trigger = functions_in_source(source, "refresh.psql")
    assert (routine.namespace, routine.name, routine.complexity) == ("operational", "refresh", 5)
    assert routine.start_line == 2
    assert source.encode()[routine.start_byte:routine.end_byte].startswith(b"CREATE")
    assert trigger.name == "trigger_test"
    assert trigger.complexity == 1
    assert language_of("refresh.psql") == "sql"


def test_views_and_queries_and_sql_functions():
    source = """CREATE VIEW public.v AS
    WITH c AS (SELECT 1 AS id)
    SELECT CASE WHEN c.id = 1 THEN 1 ELSE 0 END
    FROM c JOIN t ON c.id = t.id;
    CREATE MATERIALIZED VIEW m AS SELECT * FROM v;
    SELECT * FROM (SELECT * FROM v) AS nested;
    CREATE FUNCTION f() RETURNS integer LANGUAGE SQL AS $$ SELECT 1 $$;"""
    entries = functions_in_source(source, "views.sql")
    assert [(e.name, e.complexity) for e in entries] == [("v", 4), ("m", 1), ("SELECT#3", 2), ("f", 1)]


def test_sql_never_invents_coverage(tmp_path):
    path = tmp_path / "query.sql"
    path.write_text("SELECT 1;")
    entry, = analyze_files([path], tmp_path, CoverageBundle())
    assert entry.coverage is None and entry.crap is None


def test_bad_statement_does_not_hide_following_statement():
    with pytest.warns(UserWarning):
        entries = functions_in_source("SELECT FROMM x y z; SELECT 1;", "queries.sql")
    assert entries[-1].name == "SELECT#2"


def test_procedures_and_inline_sql_function():
    source = """CREATE PROCEDURE p() LANGUAGE plpgsql AS $$ BEGIN
      FOR i IN 1..10 LOOP CONTINUE WHEN i = 3; END LOOP;
      CASE WHEN true THEN NULL; WHEN false THEN NULL; END CASE;
      WHILE true LOOP EXIT; END LOOP;
      END $$;
      CREATE FUNCTION f(x int) RETURNS integer LANGUAGE SQL RETURN x + 1;"""
    procedure, function = functions_in_source(source, "functions.pgsql")
    assert (procedure.name, procedure.complexity) == ("p", 6)
    assert (function.name, function.complexity) == ("f", 1)


def test_cli_mixed_php_sql(tmp_path, capsys):
    from crapper.cli import run

    (tmp_path / "demo.module").write_text("<?php function hook() { return 1; }")
    (tmp_path / "schema.sql").write_text("CREATE VIEW v AS SELECT 1;")
    assert run(["--root", str(tmp_path), "--use-existing-coverage"]) == 0
    data = (tmp_path / ".metrics/crap.edn").read_text()
    assert ':name "hook", :namespace "demo", :complexity 1, :coverage 0.0, :crap 2.0' in data
    assert ':name "v", :namespace "public", :complexity 1, :coverage nil, :crap nil' in data
    assert "declarative structural complexity" in capsys.readouterr().out
