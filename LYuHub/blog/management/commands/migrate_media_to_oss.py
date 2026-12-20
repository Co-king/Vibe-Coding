from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.core.files.storage import default_storage

from blog.models import Post, PostAttachment


class Command(BaseCommand):
    help = "Copy existing locally uploaded covers and attachments to configured OSS storage."

    def handle(self, *args, **options):
        if default_storage.__class__.__name__ != "AliyunOSSStorage":
            raise CommandError("OSS is not configured. Set ACCESSKEY, ACCESSSECRET, OSS_BUCKET_NAME, and OSS_ENDPOINT in .env first.")

        fields = [
            ("cover", Post.objects.exclude(cover_image="").values_list("cover_image", flat=True)),
            ("attachment", PostAttachment.objects.values_list("file", flat=True)),
        ]
        copied = 0
        for kind, names in fields:
            for name in names.iterator():
                source = Path(settings.BASE_DIR, "media", name)
                if default_storage.exists(name):
                    self.stdout.write(f"Already in OSS: {name}")
                    continue
                if not source.is_file():
                    raise CommandError(f"Local {kind} file is missing: {source}")
                with source.open("rb") as source_file:
                    saved_name = default_storage.save(name, File(source_file, name=source.name))
                if saved_name != name:
                    raise CommandError(f"OSS returned an unexpected key for {name}: {saved_name}")
                if not default_storage.exists(name):
                    raise CommandError(f"OSS upload could not be verified: {name}")
                copied += 1
                self.stdout.write(f"Copied to OSS: {name}")
        self.stdout.write(self.style.SUCCESS(f"Verified {copied} new OSS object(s). Local originals were kept."))
