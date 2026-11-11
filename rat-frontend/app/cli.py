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
