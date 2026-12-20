from io import BytesIO
import re
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from .models import Category, Favorite, Post, PostAttachment, PostImage, SocialLink, Work


class BlogUploadTests(TestCase):
    def setUp(self):
        self.media_dir = TemporaryDirectory()
        self.storage_override = override_settings(
            STORAGES={
                "default": {"BACKEND": "django.core.files.storage.FileSystemStorage", "OPTIONS": {"location": self.media_dir.name}},
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            }
        )
        self.storage_override.enable()
        self.addCleanup(self.storage_override.disable)
        self.addCleanup(self.media_dir.cleanup)

        self.category = Category.objects.get(slug="fun")
        self.post = Post.objects.create(
            category=self.category,
            title="示例文章",
            slug="sample-post",
            is_published=True,
        )

    def test_post_detail_displays_uploaded_cover(self):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")
        self.post.cover_image.save("cover.png", SimpleUploadedFile("cover.png", image_buffer.getvalue()), save=True)

        response = self.client.get(self.post.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/uploads/covers/posts/covers/cover")
        cover_response = self.client.get(self.post.get_cover_url())
        self.assertEqual(cover_response.status_code, 200)
        self.assertEqual(cover_response["Content-Type"], "image/png")
        b"".join(cover_response.streaming_content)

    def test_html_attachment_opens_with_sandbox_policy(self):
        attachment = PostAttachment.objects.create(
            post=self.post,
            title="互动演示",
            file=SimpleUploadedFile("demo.html", b"<script>alert(1)</script>", content_type="text/html"),
        )

        response = self.client.get(attachment.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertIn("sandbox", response["Content-Security-Policy"])
        self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
        self.assertIn(b"<script>", b"".join(response.streaming_content))

    def test_admin_post_form_includes_cover_and_attachment_uploads(self):
        admin_user = get_user_model().objects.create_superuser("upload-admin", "admin@example.com", "strong-password-123")
        self.client.force_login(admin_user)

        response = self.client.get("/admin/blog/post/add/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "封面图片")
        self.assertContains(response, "文章附件")
        self.assertContains(response, "quill.js")
        self.assertContains(response, "quill.snow.css")
        self.assertContains(response, "类别")
        self.assertNotContains(response, "分类:")
        content = response.content.decode()
        field_positions = [content.index(f'for="id_{field}"') for field in ("title", "slug", "category_label")]
        self.assertEqual(field_positions, sorted(field_positions))
        self.assertNotContains(response, "此类别会显示在首页的开发随笔卡片上。")

    def test_note_category_label_appears_on_homepage(self):
        self.post.category = Category.objects.get(slug="notes")
        self.post.category_label = "技术分享；建站记录"
        self.post.save()

        response = self.client.get("/")

        self.assertContains(response, "技术分享")
        self.assertContains(response, "建站记录")
        self.assertContains(response, 'class="content-meta post-category-label">技术分享</span>')
        self.assertContains(response, 'class="content-meta post-category-label">建站记录</span>')

    def test_home_content_sections_have_three_cards(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.count(b'class="content-item empty-card"'), 9)
        self.assertEqual(response.content.count("暂无内容".encode()), 9)

    def test_published_work_card_opens_html_in_new_tab(self):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")
        work = Work.objects.create(
            title="互动作品",
            slug="interactive-work",
            summary="可交互的演示",
            cover_image=SimpleUploadedFile("cover.png", image_buffer.getvalue(), content_type="image/png"),
            html_file=SimpleUploadedFile("index.html", b"<h1>Demo</h1><script>window.demoLoaded=true</script>", content_type="text/html"),
            is_published=True,
        )

        home_response = self.client.get("/")
        self.assertContains(home_response, 'target="_blank" rel="noopener noreferrer"')
        self.assertContains(home_response, "互动作品")
        self.assertContains(home_response, work.get_launch_url())
        content_cards = re.findall(rb'class="content-item(?:\s[^\"]*)?"', home_response.content)
        self.assertEqual(len(content_cards), 9)
        self.assertEqual(home_response.content.count(b'class="content-item empty-card"'), 8)

        open_response = self.client.get(work.get_launch_url())
        self.assertEqual(open_response.status_code, 200)
        self.assertIn("sandbox", open_response["Content-Security-Policy"])
        self.assertIn("allow-scripts", open_response["Content-Security-Policy"])
        self.assertNotIn("allow-same-origin", open_response["Content-Security-Policy"])
        self.assertEqual(open_response["Content-Disposition"].split(";")[0], "inline")
        self.assertIn(b"<script>", b"".join(open_response.streaming_content))

    def test_work_admin_has_html_and_cover_fields(self):
        admin_user = get_user_model().objects.create_superuser("work-admin", "work@example.com", "strong-password-123")
        self.client.force_login(admin_user)

        response = self.client.get("/admin/blog/work/add/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "作品名称")
        self.assertContains(response, "作品简介")
        self.assertContains(response, "封面图片")
        self.assertContains(response, "HTML 页面")

    def test_work_page_is_streamed_inline_from_storage(self):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")
        work = Work.objects.create(
            title="OSS 作品",
            slug="oss-work",
            cover_image=SimpleUploadedFile("cover.png", image_buffer.getvalue(), content_type="image/png"),
            html_file=SimpleUploadedFile("index.html", b"<h1>Demo</h1>", content_type="text/html"),
            is_published=True,
        )
        response = self.client.get(work.get_launch_url())

        self.assertEqual(response.status_code, 200)
        self.assertIn("allow-scripts", response["Content-Security-Policy"])
        self.assertEqual(response["Content-Disposition"].split(";")[0], "inline")
        self.assertIn(b"<h1>Demo</h1>", b"".join(response.streaming_content))

    def test_post_body_renders_uploaded_rich_text_image(self):
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")
        image = PostImage.objects.create(
            post=self.post,
            key="chart",
            alt_text="示例图表",
            image=SimpleUploadedFile("chart.png", image_buffer.getvalue(), content_type="image/png"),
        )
        self.post.body = f'<p>图片前</p><p><img src="{image.get_absolute_url()}" alt="示例图表"></p><p>图片后</p>'
        self.post.save()

        response = self.client.get(self.post.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'<img src="{image.get_absolute_url()}" alt="示例图表"')
        self.assertContains(response, "图片前")
        self.assertContains(response, "图片后")

    def test_admin_uploads_rich_text_image(self):
        admin_user = get_user_model().objects.create_superuser("image-admin", "image@example.com", "strong-password-123")
        self.client.force_login(admin_user)
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")

        response = self.client.post(
            "/admin/blog/post/upload-image/",
            {"image": SimpleUploadedFile("inline.png", image_buffer.getvalue(), content_type="image/png")},
        )

        self.assertEqual(response.status_code, 200)
        image = PostImage.objects.get(pk=response.json()["id"])
        self.assertIsNone(image.post_id)
        self.assertEqual(response.json()["url"], image.get_absolute_url())

    def test_post_body_renders_rich_html(self):
        self.post.body = "<h1>开发记录</h1><p>这是 <strong>重点</strong>。</p><ul><li>第一项</li></ul>"
        self.post.save()

        response = self.client.get(self.post.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>开发记录</h1>", html=True)
        self.assertContains(response, "<strong>重点</strong>", html=True)
        self.assertContains(response, "<li>第一项</li>", html=True)

    def test_favorite_opens_its_saved_website_in_new_tab(self):
        favorite = Favorite.objects.create(
            title="Django",
            category="开发；文档",
            url="https://www.djangoproject.com/",
            is_published=True,
        )

        home_response = self.client.get("/")
        list_response = self.client.get("/favorites/")

        self.assertContains(home_response, 'href="https://www.djangoproject.com/" target="_blank" rel="noopener noreferrer"')
        self.assertContains(list_response, "开发")
        self.assertContains(list_response, "文档")
        self.assertContains(home_response, 'class="content-meta post-category-label">开发</span>')
        self.assertContains(home_response, 'class="content-meta post-category-label">文档</span>')
        self.assertContains(list_response, 'class="content-meta post-category-label">开发</span>')
        self.assertContains(list_response, 'class="content-meta post-category-label">文档</span>')
        self.assertEqual(favorite.category, "开发；文档")

    def test_admin_category_fields_explain_semicolon_separation(self):
        admin_user = get_user_model().objects.create_superuser("category-admin", "category@example.com", "strong-password-123")
        self.client.force_login(admin_user)

        post_response = self.client.get("/admin/blog/post/add/")
        favorite_response = self.client.get("/admin/blog/favorite/add/")

        self.assertContains(post_response, "多个类别请使用中文分号“；”分隔。")
        self.assertContains(favorite_response, "多个类别请使用中文分号“；”分隔。")

    def test_about_social_icons_use_configured_urls_in_new_tabs(self):
        SocialLink.objects.update_or_create(platform="bili", defaults={"url": "https://space.bilibili.com/example"})

        response = self.client.get("/")

        self.assertContains(response, 'href="https://space.bilibili.com/example" target="_blank" rel="noopener noreferrer"')

    def test_admin_modules_follow_requested_order(self):
        admin_user = get_user_model().objects.create_superuser("module-admin", "modules@example.com", "strong-password-123")
        self.client.force_login(admin_user)

        response = self.client.get("/admin/")
        content = response.content.decode()
        module_labels = ["分类", "趣味前端", "开发随笔", "个人收藏", "关于我"]
        positions = [content.index(label) for label in module_labels]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(positions, sorted(positions))
