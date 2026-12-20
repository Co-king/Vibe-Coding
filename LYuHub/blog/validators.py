from django.core.exceptions import ValidationError


def validate_upload_size(upload):
    if upload.size > 20 * 1024 * 1024:
        raise ValidationError("单个上传文件不能超过 20 MB。")
