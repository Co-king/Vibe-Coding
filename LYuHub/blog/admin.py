import re
import uuid

from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.urls import path, reverse
from django.utils.html import escape
from PIL import Image as PILImage

from .models import Category, Favorite, Post, PostAttachment, PostImage, SocialLink, Work


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "order")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("order", "id")


class PostAttachmentInline(admin.TabularInline):
    model = PostAttachment
    extra = 1


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = ("title", "slug", "category_label", "summary", "cover_image", "body", "is_published")
        exclude = ("category",)
        help_texts = {
            "category_label": "多个类别请使用中文分号“；”分隔。",
            "body": "使用上方工具栏编辑正文，可直接插入图片。",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        body_field = self.fields["body"]
        body_field.widget.attrs["data-upload-url"] = reverse("admin:blog_post_upload_image")


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    form = PostForm
    list_display = ("title", "category_label", "is_published", "published_at", "cover_image")
    list_filter = ("is_published",)
    search_fields = ("title", "summary", "body")
    prepopulated_fields = {"slug": ("title",)}
    inlines = [PostAttachmentInline]

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "upload-image/",
                self.admin_site.admin_view(self.upload_image),
                name="blog_post_upload_image",
            ),
        ]
        return custom_urls + urls

    def upload_image(self, request):
        if not request.user.has_perm("blog.add_post") and not request.user.has_perm("blog.change_post"):
            raise PermissionDenied
        uploaded = request.FILES.get("image")
        if uploaded is None:
            return JsonResponse({"error": "请选择要上传的图片。"}, status=400)
        image = PostImage(post=None, key=uuid.uuid4().hex, image=uploaded)
        try:
            image.full_clean(exclude=["post"])
            uploaded.seek(0)
            with PILImage.open(uploaded) as image_file:
                image_file.verify()
            uploaded.seek(0)
            image.save()
        except (ValidationError, OSError, ValueError) as error:
            return JsonResponse({"error": str(error) or "图片文件无效。"}, status=400)
        return JsonResponse({"url": image.get_absolute_url(), "id": image.pk})

    def save_model(self, request, obj, form, change):
        obj.category, _ = Category.objects.get_or_create(
            slug="notes",
            defaults={"name": "开发随笔", "order": 2},
        )
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        post = form.instance
        image_ids = [int(value) for value in re.findall(r"/uploads/post-images/(\d+)/", post.body)]
        if image_ids:
            PostImage.objects.filter(pk__in=image_ids, post__isnull=True).update(post=post)

    class Media:
        css = {"all": ("vendor/quill/quill.snow.css", "blog/css/admin-richtext.css")}
        js = ("vendor/quill/quill.js", "blog/js/admin-richtext.js")


@admin.register(Work)
class WorkAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "is_published", "order", "created_at")
    list_filter = ("is_published",)
    search_fields = ("title", "summary", "slug")
    prepopulated_fields = {"slug": ("title",)}
    ordering = ("order", "-created_at")


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    class FavoriteForm(forms.ModelForm):
        class Meta:
            model = Favorite
            fields = "__all__"
            help_texts = {"category": "多个类别请使用中文分号“；”分隔。"}

    form = FavoriteForm
    list_display = ("title", "category", "url", "is_published", "order")
    list_filter = ("is_published", "category")
    search_fields = ("title", "category", "url")


@admin.register(SocialLink)
class SocialLinkAdmin(admin.ModelAdmin):
    list_display = ("platform", "url")
    readonly_fields = ("platform",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
