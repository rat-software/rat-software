"""
Command line helpers for the RAT database schema.

    flask --app app schema-check          # report tables/columns missing in the database
    flask --app app schema-check --fix    # create missing tables and add missing columns

Use this once on databases that were created or updated before the
migrations were versioned (see README, "Database migrations"). Afterwards
`flask db upgrade` keeps the schema current.
"""
import click
from sqlalchemy import inspect, text

from . import app, db
from . import models  # noqa: F401  (registers all tables in db.metadata)


def _missing(insp):
    existing = set(insp.get_table_names())
    tables, columns = [], []
    for name, table in sorted(db.metadata.tables.items()):
        if name not in existing:
            tables.append(table)
            continue
        present = {c["name"] for c in insp.get_columns(name)}
        columns += [(table, c) for c in table.columns if c.name not in present]
    return tables, columns


def _default_sql(column, dialect):
    """SQL DEFAULT for a column, taken from server_default or a scalar Python default."""
    if column.server_default is not None:
        arg = column.server_default.arg
        return arg.compile(dialect=dialect) if hasattr(arg, "compile") else f"'{arg}'"
    default = getattr(column.default, "arg", None)
    if isinstance(default, bool):
        return "true" if default else "false"
    if isinstance(default, (int, float)):
        return str(default)
    if isinstance(default, str):
        return "'" + default.replace("'", "''") + "'"
    return None


@app.cli.command("delete-study")
@click.argument("study_id", type=int)
@click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
def delete_study_command(study_id, yes):
    """Delete a study completely (data, participants, sources, files)."""
    from .models import Study
    from .utils.study_deletion import delete_study_completely
    study = db.session.get(Study, study_id)
    if study is None:
        raise click.ClickException(f"No study with id {study_id}.")
    if not yes:
        click.confirm(f"Delete study {study_id} '{study.name}' and all its data permanently?", abort=True)
    db.session.close()
    stats = delete_study_completely(app, db, study_id)
    for key, value in stats.items():
        click.echo(f"{key:22} {value}")


@app.cli.command("schema-check")
@click.option("--fix", is_flag=True, help="Create missing tables and add missing columns.")
def schema_check(fix):
    """Compare the database with app/models.py."""
    engine = db.engine
    dialect = engine.dialect
    tables, columns = _missing(inspect(engine))

    if not tables and not columns:
        click.echo("The database matches app/models.py.")
        return

    for t in tables:
        click.echo(f"missing table:  {t.name}")
    for t, c in columns:
        click.echo(f"missing column: {t.name}.{c.name} ({c.type.compile(dialect=dialect)})")

    if not fix:
        click.echo("\nRun again with --fix to add them.")
        return

    with engine.begin() as conn:
        for t in tables:
            t.create(bind=conn, checkfirst=True)  # includes the table's indexes
            click.echo(f"created table {t.name}")
        for t, c in columns:
            col_type = c.type.compile(dialect=dialect)
            default = _default_sql(c, dialect)
            sql = f'ALTER TABLE "{t.name}" ADD COLUMN IF NOT EXISTS "{c.name}" {col_type}'
            if default is not None:
                sql += f" DEFAULT {default}"
            if not c.nullable and default is not None:
                sql += " NOT NULL"
            elif not c.nullable:
                click.echo(f"note: {t.name}.{c.name} is added as NULL-able (no default to fill existing rows)")
            conn.execute(text(sql))
            click.echo(f"added column {t.name}.{c.name}")
    click.echo("Done. Next: flask --app app db upgrade")


@app.cli.command("reclassify")
@click.argument("study_id", type=int)
@click.option("--classifier", "classifier_name", default=None,
              help="Only this classifier (name, e.g. seo_score); default: all classifiers of the study.")
@click.option("--older-than", "older_than", default=None,
              help="Only results computed with an older score version than this (e.g. 2); NULL counts as 1.")
@click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
def reclassify_command(study_id, classifier_name, older_than, yes):
    """
    Remove classifier results (and their indicators) of a study so the classifiers compute them
    again, e.g. with corrected scoring rules (SEO / GEO score version 2):

        flask --app app reclassify 12 --classifier seo_score --older-than 2
    """
    from .models import Classifier, ClassifierIndicator, ClassifierResult, Study
    if db.session.get(Study, study_id) is None:
        raise click.ClickException(f"Study {study_id} not found.")
    from .views.analysis_func import classifier_rows_of_study
    # rows with their own study column and rows that only point to a result of the study
    results = db.session.query(ClassifierResult).filter(
        ClassifierResult.id.in_(classifier_rows_of_study(ClassifierResult, study_id)))
    indicators = db.session.query(ClassifierIndicator).filter(
        ClassifierIndicator.id.in_(classifier_rows_of_study(ClassifierIndicator, study_id)))
    if classifier_name:
        clf = db.session.query(Classifier).filter(Classifier.name == classifier_name).first()
        if clf is None:
            raise click.ClickException(f"Classifier '{classifier_name}' not found.")
        results = results.filter(ClassifierResult.classifier_id == clf.id)
        indicators = indicators.filter(ClassifierIndicator.classifier_id == clf.id)
    if older_than:
        old = results.filter(db.func.coalesce(ClassifierResult.version, '1') < str(older_than))
        targets = [(r.classifier_id, r.result_id, r.result_ai_id, r.result_chatbot_id, r.result_ai_source_id,
                    r.result_image_id) for r in old]
        results = old
    count = results.count()
    if count == 0:
        click.echo("Nothing to recompute.")
        return
    if not yes:
        click.confirm(f"Remove {count} classifier result(s) of study {study_id} so they are computed again?", abort=True)
    if older_than:
        for clf_id, r, rai, rc, ras, ri in targets:
            ind = db.session.query(ClassifierIndicator).filter(ClassifierIndicator.classifier_id == clf_id)
            for column, value in ((ClassifierIndicator.result_id, r), (ClassifierIndicator.result_ai_id, rai),
                                  (ClassifierIndicator.result_chatbot_id, rc),
                                  (ClassifierIndicator.result_ai_source_id, ras),
                                  (ClassifierIndicator.result_image_id, ri)):
                if value is not None:
                    ind.filter(column == value).delete(synchronize_session=False)
    else:
        indicators.delete(synchronize_session=False)
    results.delete(synchronize_session=False)
    db.session.commit()
    click.echo(f"Removed {count} classifier result(s); the classifiers will compute them again.")
