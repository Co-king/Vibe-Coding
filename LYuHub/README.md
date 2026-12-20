# LYuHub

个人博客，使用 Django 模板渲染页面，MySQL 8 保存分类和文章。

## 本地运行

1. 创建并激活虚拟环境：

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. 复制 `.env.example` 为 `.env`，填写 Django secret key、本机 MySQL 连接配置和 OSS Bucket/Endpoint。阿里云访问密钥直接从 `.env` 文件中的 `ACCESSKEY` 与 `ACCESSSECRET` 读取。默认数据库名为 `lyuhub`。
3. 创建数据库并初始化表：

   ```powershell
   mysql -u root -p -e "CREATE DATABASE lyuhub CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver
   ```

首页地址为 `http://127.0.0.1:8000/`，文章和分类在 `/admin/` 管理。

在后台新建或编辑文章时，可以上传封面图片，并在“文章附件”区域添加多个文件。支持 JPG、PNG、WebP、GIF 封面；附件支持 HTML/HTM、PDF、ZIP、TXT、Markdown、JSON、CSV，单个文件不超过 20 MB。HTML 附件会在受限沙箱中打开，其他附件以下载方式提供。文章勾选“已发布”后才会显示在博客页面。

趣味前端作品在后台“前端作品”中单独管理，填写名称、简介、封面和 HTML 文件。发布后会出现在首页及 `/works/`，点击卡片会在新标签页打开 HTML。博客从 OSS 读取作品页并以内联 HTML 响应，CSP 沙箱允许脚本执行，同时隔离页面与博客源。沙箱不提供 `localStorage`，作品 HTML 应包含页面所需内容。

开发随笔可在文章正文添加插图。先在文章编辑页的“正文插图”区域上传图片并填写插图标识，再点击“插入正文”将图片放到光标位置。个人收藏在后台单独维护名称、类别、网址和封面。关于我模块的哔哩哔哩、抖音、微博链接在后台“关于我”中设置，留空的平台不会显示为可点击链接。

开发随笔正文使用所见即所得富文本编辑器。后台提供标题、字体、粗体、斜体、下划线、列表、引用、代码块、链接和图片等工具。图片可以直接通过编辑器工具栏上传并插入正文。

OSS 配置就绪后，新上传会直接保存到 Bucket。已有本地上传可以用 `python manage.py migrate_media_to_oss` 复制到 OSS；命令会校验远端对象并保留本地原件作为备份。Bucket 可保持私有，博客使用 Django 路由提供封面和附件。
