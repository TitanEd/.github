"""Changes of the models that no migration makes, migrations that clash, and what Django itself finds wrong."""

import inspect
import logging

import django
from checks_common import SERVICE, give, our_apps, relative


def _place(app, model_name):
    """The line of the model, or the app's models."""
    try:
        model = app.get_model(model_name)
        return relative(inspect.getsourcefile(model)), inspect.getsourcelines(model)[1]
    except (LookupError, OSError, TypeError):
        return relative(f"{app.path}/models.py"), 1


def _missing_migrations(apps):
    from django.apps import apps as all_apps
    from django.db import connection
    from django.db.migrations.autodetector import MigrationAutodetector
    from django.db.migrations.loader import MigrationLoader
    from django.db.migrations.questioner import NonInteractiveMigrationQuestioner
    from django.db.migrations.state import ProjectState

    # One of the platform's migrations looks at this table while it is being loaded.
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE IF NOT EXISTS course_overviews_courseoverview (id varchar(255) PRIMARY KEY)")
    loader = MigrationLoader(None, ignore_no_migrations=True)
    clashes = {label: names for label, names in loader.detect_conflicts().items() if label in apps}
    for label, names in clashes.items():
        yield {
            "file": relative(apps[label].path) + f"/migrations/{max(names)}.py",
            "line": 1,
            "rule": "migrations-clash",
            "message": f"Two migrations of '{label}' come after the same one: {', '.join(sorted(names))}.",
            "fix": f"Give yours the next number: delete it, then run ./manage.py {SERVICE} makemigrations {label}",
        }
    if clashes:
        return
    changes = MigrationAutodetector(
        loader.project_state(),
        ProjectState.from_apps(all_apps),
        NonInteractiveMigrationQuestioner(specified_apps=set(apps), dry_run=True),
    ).changes(graph=loader.graph, trim_to_apps=set(apps), convert_apps=set(apps))
    for label, migrations in changes.items():
        for operation in (one for migration in migrations for one in migration.operations):
            file, line = _place(apps[label], getattr(operation, "model_name", "") or getattr(operation, "name", ""))
            yield {
                "file": file,
                "line": line,
                "rule": "change-without-migration",
                "message": f"No migration does this: {operation.describe()}.",
                "fix": f"Run ./manage.py {SERVICE} makemigrations {label}",
            }


def _django_checks(apps):
    from django.core import checks

    for found in checks.run_checks(app_configs=list(apps.values())):
        if found.level < checks.ERROR:
            continue
        file, line = _source(found.obj)
        about = f"{found.obj}: " if found.obj is not None and not inspect.isclass(found.obj) else ""
        yield {
            "file": file or "setup.py",
            "line": line,
            "rule": found.id or "django-check",
            "message": f"{about}{found.msg}",
            "fix": found.hint or "",
        }


def _source(thing):
    """Where the class of something Django complains about is written, when it is ours."""
    owner = getattr(thing, "model", None) or thing
    try:
        source = owner if inspect.isclass(owner) else type(owner)
        return relative(inspect.getsourcefile(source)), inspect.getsourcelines(source)[1]
    except (OSError, TypeError):
        return None, 1


def main():
    logging.disable(logging.CRITICAL)
    django.setup()
    apps = {app.label: app for app in our_apps().values()}
    # Without an app of ours in this service Django would look at everybody's.
    give({"problems": [*_missing_migrations(apps), *_django_checks(apps)] if apps else [], "apps": sorted(apps)})


if __name__ == "__main__":
    main()
