from django.core.validators import FileExtensionValidator, URLValidator
from django.db import models
from django.urls import reverse

from .validators import validate_upload_size

IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "gif")


def split_category_labels(value):
    return [label.strip() for label in value.split("；") if label.strip()]


class Category(models.Model):
    name = models.CharField("名称", max_length=80)
    slug = models.SlugField("网址标识", max_length=80, unique=True)
    description = models.CharField("描述", max_length=240, blank=True)
    order = models.PositiveSmallIntegerField("排序", default=0)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "分类"
        verbose_name_plural = "分类"

    def __str__(self):
        return self.name


class Post(models.Model):
    category = models.ForeignKey(Category, verbose_name="分类", on_delete=models.PROTECT, related_name="posts")
    category_label = models.CharField("类别", max_length=80, blank=True)
    title = models.CharField("标题", max_length=200)
    slug = models.SlugField("网址标识", max_length=220, unique=True)
    summary = models.CharField("摘要", max_length=300, blank=True)
    cover_image = models.ImageField("封面图片", upload_to="posts/covers/", blank=True, validators=[validate_upload_size])
    body = models.TextField("正文", blank=True)
    published_at = models.DateTimeField("发布时间", auto_now_add=True)
    is_published = models.BooleanField("已发布", default=False)

    class Meta:
        ordering = ["-published_at", "-id"]
        verbose_name = "开发随笔"
        verbose_name_plural = "开发随笔"

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("post-detail", kwargs={"slug": self.slug})

    def get_cover_url(self):
        if not self.cover_image:
            return ""
        return reverse("cover-image", kwargs={"path": self.cover_image.name})

    @property
    def category_labels(self):
        return split_category_labels(self.category_label)


class PostImage(models.Model):
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name="body_images",
        verbose_name="文章",
        null=True,
        blank=True,
    )
    key = models.SlugField("插图标识", max_length=60, help_text="例如 screenshot")
    image = models.ImageField(
        "图片",
        upload_to="posts/body-images/",
        validators=[FileExtensionValidator(IMAGE_EXTENSIONS), validate_upload_size],
    )
    alt_text = models.CharField("图片说明", max_length=200, blank=True)

    class Meta:
        verbose_name = "正文插图"
        verbose_name_plural = "正文插图"
        constraints = [models.UniqueConstraint(fields=["post", "key"], name="unique_post_image_key")]

    def get_absolute_url(self):
        return reverse("post-body-image", kwargs={"pk": self.pk})


class PostAttachment(models.Model):
    post = models.ForeignKey(Post, verbose_name="文章", on_delete=models.CASCADE, related_name="attachments")
    title = models.CharField("显示名称", max_length=160)
    file = models.FileField(
        "文件",
        upload_to="posts/files/",
        validators=[
            FileExtensionValidator(allowed_extensions=["html", "htm", "pdf", "zip", "txt", "md", "json", "csv"]),
            validate_upload_size,
        ],
    )
    uploaded_at = models.DateTimeField("上传时间", auto_now_add=True)

    class Meta:
        ordering = ["uploaded_at", "id"]
        verbose_name = "文章附件"
        verbose_name_plural = "文章附件"

    def __str__(self):
        return self.title

    @property
    def is_html(self):
        return self.file.name.lower().endswith((".html", ".htm"))

    def get_absolute_url(self):
        return reverse("attachment", kwargs={"pk": self.pk})


class Work(models.Model):
    title = models.CharField("作品名称", max_length=160)
    slug = models.SlugField("网址标识", max_length=180, unique=True)
    summary = models.CharField("作品简介", max_length=300, blank=True)
    cover_image = models.ImageField(
        "封面图片",
        upload_to="works/covers/",
        validators=[validate_upload_size],
    )
    html_file = models.FileField(
        "HTML 页面",
        upload_to="works/pages/",
        validators=[FileExtensionValidator(allowed_extensions=["html", "htm"]), validate_upload_size],
    )
    is_published = models.BooleanField("已发布", default=False)
    order = models.PositiveSmallIntegerField("排序", default=0)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        ordering = ["order", "-created_at", "id"]
        verbose_name = "趣味前端"
        verbose_name_plural = "趣味前端"

    def __str__(self):
        return self.title

    def get_cover_url(self):
        if not self.cover_image:
            return ""
        return reverse("work-cover", kwargs={"path": self.cover_image.name})

    def get_launch_url(self):
        if not self.html_file:
            return ""
        return reverse("work-open", kwargs={"slug": self.slug})


class Favorite(models.Model):
    title = models.CharField("网站名称", max_length=160)
    category = models.CharField("类别", max_length=80)
    url = models.URLField("网站网址", max_length=500, validators=[URLValidator(schemes=["http", "https"])])
    cover_image = models.ImageField(
        "封面图片",
        upload_to="favorites/covers/",
        blank=True,
        validators=[FileExtensionValidator(IMAGE_EXTENSIONS), validate_upload_size],
    )
    is_published = models.BooleanField("已发布", default=False)
    order = models.PositiveSmallIntegerField("排序", default=0)

    class Meta:
        ordering = ["order", "-id"]
        verbose_name = "个人收藏"
        verbose_name_plural = "个人收藏"

    def __str__(self):
        return self.title

    def get_cover_url(self):
        if self.cover_image:
            return reverse("favorite-cover", kwargs={"pk": self.pk})
        return ""

    @property
    def category_labels(self):
        return split_category_labels(self.category)


class SocialLink(models.Model):
    class Platform(models.TextChoices):
        BILIBILI = "bili", "哔哩哔哩"
        DOUYIN = "douyin", "抖音"
        WEIBO = "weibo", "微博"

    platform = models.CharField("平台", max_length=10, choices=Platform.choices, unique=True)
    url = models.URLField(
        "跳转网址",
        max_length=500,
        blank=True,
        validators=[URLValidator(schemes=["http", "https"])],
    )

    class Meta:
        ordering = ["platform"]
        verbose_name = "关于我"
        verbose_name_plural = "关于我"

    def __str__(self):
        return self.get_platform_display()
