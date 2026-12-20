from django.contrib import admin
from django.urls import path

from blog import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("category/<slug:slug>/", views.category, name="category"),
    path("works/", views.work_list, name="work-list"),
    path("works/<slug:slug>/open/", views.work_open, name="work-open"),
    path("uploads/work-covers/<path:path>", views.work_cover, name="work-cover"),
    path("favorites/", views.favorite_list, name="favorite-list"),
    path("uploads/favorite-covers/<int:pk>/", views.favorite_cover, name="favorite-cover"),
    path("uploads/post-images/<int:pk>/", views.post_body_image, name="post-body-image"),
    path("posts/<slug:slug>/", views.post_detail, name="post-detail"),
    path("uploads/covers/<path:path>", views.cover_image, name="cover-image"),
    path("attachments/<int:pk>/", views.attachment, name="attachment"),
]
