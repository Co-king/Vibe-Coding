import oss2
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class AliyunOSSStorage(Storage):
    def __init__(self):
        access_key = settings.ALIYUN_ACCESS_KEY_ID
        secret_key = settings.ALIYUN_ACCESS_KEY_SECRET
        bucket_name = settings.ALIYUN_OSS_BUCKET_NAME
        endpoint = settings.ALIYUN_OSS_ENDPOINT.strip().strip("'\"‘’“”")
        if not all((access_key, secret_key, bucket_name, endpoint)):
            raise ImproperlyConfigured("OSS requires access keys, OSS_BUCKET_NAME, and OSS_ENDPOINT.")
        if not endpoint.startswith(("http://", "https://")):
            endpoint = f"https://{endpoint}"
        auth = oss2.Auth(access_key, secret_key)
        self.bucket = oss2.Bucket(auth, endpoint, bucket_name)

    def _open(self, name, mode="rb"):
        if mode != "rb":
            raise ValueError("OSS files can only be opened in binary read mode.")
        return File(self.bucket.get_object(name), name=name)

    def _save(self, name, content):
        key = name.replace("\\", "/").lstrip("/")
        content.seek(0)
        is_html_page = key.startswith("works/pages/") and key.lower().endswith((".html", ".htm"))
        self.bucket.put_object(
            key,
            content.file,
            headers={
                "Content-Type": "text/html; charset=utf-8" if is_html_page else "application/octet-stream",
                "Content-Disposition": "inline" if is_html_page else "attachment",
            },
        )
        return key

    def delete(self, name):
        self.bucket.delete_object(name)

    def exists(self, name):
        try:
            self.bucket.head_object(name)
            return True
        except oss2.exceptions.NoSuchKey:
            return False
        except oss2.exceptions.ServerError as error:
            if error.status == 404:
                return False
            raise

    def size(self, name):
        return self.bucket.head_object(name).content_length

    def url(self, name):
        return self.bucket.sign_url(
            "GET",
            name,
            3600,
            params={"response-content-disposition": "attachment"},
        )

