from django.db import migrations


def create_default_categories(apps, schema_editor):
    Category = apps.get_model("blog", "Category")
    defaults = [
        ("趣味前端", "fun", 1),
        ("开发随笔", "notes", 2),
        ("个人收藏", "favorites", 3),
    ]
    for name, slug, order in defaults:
        Category.objects.using(schema_editor.connection.alias).get_or_create(
            slug=slug,
            defaults={"name": name, "order": order},
        )


class Migration(migrations.Migration):
    dependencies = [("blog", "0001_initial")]

    operations = [migrations.RunPython(create_default_categories, migrations.RunPython.noop)]
