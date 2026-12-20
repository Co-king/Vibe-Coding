document.addEventListener("DOMContentLoaded", () => {
  const textarea = document.getElementById("id_body");
  if (!textarea || typeof Quill === "undefined") return;

  textarea.closest(".form-row")?.classList.add("richtext-form-row");

  const editorContainer = document.createElement("div");
  editorContainer.className = "blog-richtext-editor";
  textarea.parentNode.insertBefore(editorContainer, textarea);
  textarea.classList.add("blog-richtext-source");
  textarea.hidden = true;

  const editor = new Quill(editorContainer, {
    theme: "snow",
    placeholder: "请输入文章正文",
    modules: {
      toolbar: {
        container: [
          [{ header: [1, 2, 3, false] }],
          ["bold", "italic", "underline", "strike"],
          [{ color: [] }, { background: [] }],
          [{ list: "ordered" }, { list: "bullet" }],
          [{ indent: "-1" }, { indent: "+1" }],
          ["blockquote", "code-block", "link", "image"],
          [{ align: [] }],
          ["clean"],
        ],
        handlers: { image: () => uploadImage(editor, textarea) },
      },
    },
  });

  if (textarea.value) editor.root.innerHTML = textarea.value;

  const form = textarea.closest("form");
  if (form) {
    form.addEventListener("submit", () => {
      textarea.value = editor.root.innerHTML;
    });
  }

  addExistingImageButtons(editor);
});

function uploadImage(editor, textarea) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/jpeg,image/png,image/webp,image/gif";
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;

    const formData = new FormData();
    formData.append("image", file);
    try {
      const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]")?.value;
      const response = await fetch(textarea.dataset.uploadUrl, {
        method: "POST",
        body: formData,
        headers: { "X-CSRFToken": csrfToken },
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "图片上传失败");

      const selection = editor.getSelection(true);
      editor.insertEmbed(selection.index, "image", payload.url, "user");
      editor.setSelection(selection.index + 1, 0, "user");
    } catch (error) {
      window.alert(error.message);
    }
  });
  input.click();
}

function addExistingImageButtons(editor) {
  const imageGroup = document.getElementById("body_images-group");
  if (!imageGroup) return;

  function addButton(row) {
    const keyField = row.querySelector(".field-key input[type='text']");
    if (!keyField || row.querySelector("[data-insert-post-image]")) return;

    const button = document.createElement("button");
    button.type = "button";
    button.dataset.insertPostImage = "";
    button.textContent = "插入正文";
    button.addEventListener("click", () => {
      const key = keyField.value.trim();
      if (!/^[-_a-zA-Z0-9]+$/.test(key)) {
        keyField.setCustomValidity("请填写有效的插图标识。");
        keyField.reportValidity();
        keyField.setCustomValidity("");
        return;
      }

      const selection = editor.getSelection(true);
      editor.insertText(selection.index, `[[image:${key}]]`, "user");
      editor.setSelection(selection.index + key.length + 10, 0, "user");
    });
    keyField.insertAdjacentElement("afterend", button);
  }

  imageGroup.querySelectorAll("tr.form-row:not(.empty-form)").forEach(addButton);
  new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      mutation.addedNodes.forEach((node) => {
        if (!(node instanceof Element)) return;
        if (node.matches("tr.form-row:not(.empty-form)")) addButton(node);
        node.querySelectorAll("tr.form-row:not(.empty-form)").forEach(addButton);
      });
    }
  }).observe(imageGroup, { childList: true, subtree: true });
}
