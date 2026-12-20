import mimetypes
import re
import nh3
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.utils.safestring import mark_safe

from .models import Category, Favorite, Post, PostAttachment, PostImage, SocialLink, Work


BODY_HTML_TAGS = {
    "a", "b", "blockquote", "br", "caption", "code", "del", "div", "em", "figcaption", "figure",
    "h1", "h2", "h3", "h4", "hr", "i", "img", "li", "ol", "p", "pre", "s", "span", "strong",
    "sub", "sup", "table", "tbody", "td", "th", "thead", "tr", "u", "ul",
}
BODY_HTML_ATTRIBUTES = {
    "*": {"class"},
    "a": {"href", "rel", "target"},
    "img": {"src", "alt", "width", "height"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}


def _three_slots(items):
    slots = list(items[:3])
    return slots + [None] * (3 - len(slots))


def home(request):
    categories = Category.objects.all()
    posts = Post.objects.filter(is_published=True).select_related("category")
    previews = {category.slug: _three_slots(posts.filter(category=category)) for category in categories}
    works = _three_slots(Work.objects.filter(is_published=True))
    return render(request, "blog/home.html", {
        "nav_categories": categories,
        "previews": previews,
        "works": works,
        "favorites": _three_slots(Favorite.objects.filter(is_published=True)),
        "social_urls": dict(SocialLink.objects.values_list("platform", "url")),
    })


def work_list(request):
    works = Work.objects.filter(is_published=True)
    return render(request, "blog/works.html", {"nav_categories": Category.objects.all(), "works": works})


def work_open(request, slug):
    work = get_object_or_404(Work, slug=slug, is_published=True)
    return _stored_file(work.html_file.name, as_attachment=False, sandbox_html=True)


def work_cover(request, path):
    if not path.startswith("works/covers/") or not path.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        raise Http404
    if not Work.objects.filter(cover_image=path, is_published=True).exists():
        raise Http404
    return _stored_file(path, as_attachment=False)


def category(request, slug):
    selected = get_object_or_404(Category, slug=slug)
    posts = Post.objects.filter(category=selected, is_published=True)
    categories = Category.objects.all()
    return render(request, "blog/category.html", {"category": selected, "nav_categories": categories, "posts": posts})


def post_detail(request, slug):
    post = get_object_or_404(Post, slug=slug, is_published=True)
    body_parts = [{
        "html": mark_safe(nh3.clean(
            post.body,
            tags=BODY_HTML_TAGS,
            attributes=BODY_HTML_ATTRIBUTES,
            url_schemes={"http", "https", "mailto"},
            link_rel=None,
        )),
    }] if post.body else []
    return render(request, "blog/post_detail.html", {
        "post": post,
        "body_parts": body_parts,
        "nav_categories": Category.objects.all(),
    })


def post_body_image(request, pk):
    image = get_object_or_404(PostImage, pk=pk)
    if not (image.post_id and image.post.is_published) and not request.user.is_staff:
        raise Http404
    return _stored_file(image.image.name, as_attachment=False)


def favorite_list(request):
    return render(request, "blog/favorites.html", {
        "favorites": Favorite.objects.filter(is_published=True),
        "nav_categories": Category.objects.all(),
    })


def favorite_cover(request, pk):
    favorite = get_object_or_404(
        Favorite.objects.filter(is_published=True).exclude(cover_image=""), pk=pk
    )
    return _stored_file(favorite.cover_image.name, as_attachment=False)


def cover_image(request, path):
    if not path.startswith("posts/covers/") or not path.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        raise Http404
    if not Post.objects.filter(cover_image=path, is_published=True).exists():
        raise Http404
    return _stored_file(path, as_attachment=False)


def attachment(request, pk):
    item = get_object_or_404(PostAttachment.objects.select_related("post"), pk=pk, post__is_published=True)
    return _stored_file(item.file.name, as_attachment=not item.is_html, sandbox_html=item.is_html)


def _stored_file(path, *, as_attachment, sandbox_html=False):
    try:
        uploaded = default_storage.open(path, "rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404
    content_type = "text/html; charset=utf-8" if sandbox_html else mimetypes.guess_type(path)[0]
    response = FileResponse(uploaded, as_attachment=as_attachment, filename=path.rsplit("/", 1)[-1], content_type=content_type or "application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    if sandbox_html:
        response["Content-Security-Policy"] = (
            "sandbox allow-scripts; default-src data: blob: https:; "
            "script-src 'unsafe-inline' 'unsafe-eval' data: blob: https:; "
            "style-src 'unsafe-inline' data: blob: https:; "
            "img-src data: blob: https:; media-src data: blob: https:; "
            "connect-src data: blob: https:; base-uri 'none'; form-action 'none'"
        )
    return response
