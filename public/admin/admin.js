(() => {
  const app = document.querySelector("#admin-app");
  if (!app) return;

  const state = {
    catalog: null,
    health: null,
    session: null,
    teachers: [],
    folderSubject: "",
    uploadSubject: "",
    uploadFolder: "",
    editingMaterialId: "",
  };

  // The dialog lives outside .admin-shell so it survives a re-render
  // triggered by the action it confirms.
  const dialog = document.createElement("dialog");
  dialog.className = "admin-delete-dialog";
  app.append(dialog);
  let dialogOptions = null;

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => {
      const entities = {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      };
      return entities[character];
    });
  }

  function selectedSubject(name) {
    return state.catalog.subjects.find((subject) => subject.name === name);
  }

  function subjectsForOptions(selectedName) {
    return state.catalog.subjects.map((subject) =>
      '<option value="' + escapeHtml(subject.name) + '"' +
      (subject.name === selectedName ? " selected" : "") + ">" +
      escapeHtml(subject.name) + "</option>",
    ).join("");
  }

  function foldersForSubject(subjectName) {
    return selectedSubject(subjectName)?.folders || [];
  }

  function folderOptions(subjectName, selectedFolder) {
    return foldersForSubject(subjectName).map((folder) =>
      '<option value="' + escapeHtml(folder) + '"' +
      (folder === selectedFolder ? " selected" : "") + ">" +
      escapeHtml(folder) + "</option>",
    ).join("");
  }

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) {
      return Math.max(1, Math.round(bytes / 1024)) + " KB";
    }
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  function plural(count, word) {
    return count + " " + word + (count === 1 ? "" : "s");
  }

  async function requestJson(url, options) {
    let response;
    try {
      response = await fetch(url, options);
    } catch (error) {
      throw new Error(
        "The server could not be reached. Check your connection and try again.",
      );
    }
    let result = null;
    try {
      result = await response.json();
    } catch (error) {
      // A proxy error page is not JSON; the status decides what to say.
    }
    if (response.status === 401) {
      window.location.replace("/login/");
      throw new Error("Your session has ended. Sign in again.");
    }
    if (!response.ok) {
      throw new Error(
        result?.error ||
          "The server is not responding properly. Try again in a minute.",
      );
    }
    if (!result) {
      throw new Error(
        "The server sent an unexpected reply. Try again in a minute.",
      );
    }
    return result;
  }

  function sendJson(url, method, payload) {
    return requestJson(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }

  function setNotice(message, kind) {
    const notice = app.querySelector("#admin-notice");
    if (!notice) return;
    notice.textContent = message;
    notice.className = "admin-notice";
    if (kind) notice.classList.add("is-" + kind);
    notice.hidden = !message;
  }

  function openDialog(options) {
    dialogOptions = options;
    const fields = (options.fields || []).map((field) =>
      "<label>" + escapeHtml(field.label) +
      '<input name="' + escapeHtml(field.name) + '"' +
      ' type="' + (field.type || "text") + '"' +
      ' value="' + escapeHtml(field.value || "") + '"' +
      (field.maxLength ? ' maxlength="' + Number(field.maxLength) + '"' : "") +
      (field.minLength ? ' minlength="' + Number(field.minLength) + '"' : "") +
      (field.autocomplete
        ? ' autocomplete="' + escapeHtml(field.autocomplete) + '"'
        : ' autocomplete="off"') +
      (field.optional ? "" : " required") + "></label>",
    ).join("");
    dialog.innerHTML = [
      '<form id="admin-dialog-form" method="dialog">',
      "<h2>" + escapeHtml(options.title) + "</h2>",
      options.copy ? "<p>" + escapeHtml(options.copy) + "</p>" : "",
      options.warning
        ? '<p class="admin-delete-warning">' +
          escapeHtml(options.warning) + "</p>"
        : "",
      fields,
      options.confirmWord
        ? "<label>Type <strong>" + escapeHtml(options.confirmWord) +
          '</strong> to confirm<input name="confirmation"' +
          ' autocomplete="off" required></label>'
        : "",
      '<p class="admin-delete-error" role="alert"></p>',
      '<div class="admin-dialog-actions">',
      '<button class="admin-small-button" type="button" data-cancel-dialog>Cancel</button>',
      '<button class="admin-small-button' +
        (options.danger ? " is-danger" : "") + '" type="submit">' +
        escapeHtml(options.submitLabel) + "</button>",
      "</div></form>",
    ].join("");
    dialog.showModal();
  }

  async function handleDialogSubmit(form) {
    const options = dialogOptions;
    if (!options) return;
    const errorText = form.querySelector(".admin-delete-error");
    const values = Object.fromEntries(new FormData(form));
    if (
      options.confirmWord &&
      String(values.confirmation).trim().toLowerCase() !== options.confirmWord
    ) {
      errorText.textContent =
        'Please type "' + options.confirmWord + '" to confirm.';
      form.querySelector("[name=confirmation]").focus();
      return;
    }
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    errorText.textContent = "Working…";
    try {
      await options.onSubmit(values);
      dialogOptions = null;
      dialog.close();
    } catch (error) {
      errorText.textContent =
        error.message || "The change could not be saved.";
      submit.disabled = false;
    }
  }

  function renderFolderList() {
    const subject = selectedSubject(state.folderSubject);
    const folders = subject?.folders || [];
    const list = app.querySelector("#admin-folder-list");
    app.querySelector("#folder-list-subject").textContent =
      subject?.name || "";
    app.querySelector("#folder-count").textContent =
      plural(folders.length, "folder");

    if (!folders.length) {
      list.innerHTML =
        '<p class="admin-empty-inline">No folders created for ' +
        escapeHtml(subject?.name || "this subject") + " yet.</p>";
      return;
    }

    list.innerHTML = folders.map((folder) => [
      '<span class="admin-folder-chip">',
      '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true">',
      '<path d="M2.5 5h5.2l1.5 1.7h8.3v8.8H2.5z" />',
      "</svg><span>" + escapeHtml(folder) + "</span>",
      '<button class="admin-icon-button is-neutral" type="button"',
      ' data-rename-folder data-subject="' + escapeHtml(subject.name) +
        '" data-folder="' + escapeHtml(folder) + '"',
      ' aria-label="Rename folder ' + escapeHtml(folder) + '"',
      ' title="Rename folder">',
      '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true">',
      '<path d="M4 16h3l8.5-8.5-3-3L4 13zM11.5 5.5l3 3" />',
      "</svg></button>",
      '<button class="admin-icon-button is-danger" type="button"',
      ' data-delete-folder data-subject="' + escapeHtml(subject.name) +
        '" data-folder="' + escapeHtml(folder) + '"',
      ' aria-label="Delete folder ' + escapeHtml(folder) + ' and its files"',
      ' title="Delete folder and its files">',
      '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true">',
      '<path d="M4 6h12M8 6V4h4v2m-6 0 .6 10h6.8L14 6m-4 3v4m2-4v4" />',
      "</svg></button></span>",
    ].join("")).join("");
  }

  function renderDocumentCard(material) {
    if (state.editingMaterialId === material.id) {
      return renderEditForm(material);
    }
    return [
      '<article class="admin-document-card">',
      '<div class="admin-document-main">',
      '<span class="admin-document-icon" aria-hidden="true">PDF</span>',
      '<div class="admin-document-copy">',
      "<h3>" + escapeHtml(material.title) + "</h3>",
      "<p>" + escapeHtml(material.subject) + " / " +
        escapeHtml(material.folder) + "</p>",
      "<p>" + escapeHtml(material.fileName) + " · " +
        formatSize(material.fileSize) + "</p>",
      material.description
        ? '<p class="admin-document-description">' +
          escapeHtml(material.description) + "</p>"
        : "",
      "</div></div>",
      '<div class="admin-document-actions">',
      '<a class="admin-small-link" href="' + escapeHtml(material.pdfUrl) +
        '" target="_blank" rel="noopener noreferrer">OPEN PDF ↗</a>',
      '<button class="admin-small-button" type="button" data-edit-material="' +
        escapeHtml(material.id) + '">EDIT</button>',
      '<label class="admin-small-button admin-replace-label">REPLACE PDF',
      '<input type="file" accept=".pdf,application/pdf"',
      ' data-replace-material="' + escapeHtml(material.id) + '">',
      "</label>",
      '<button class="admin-small-button is-danger" type="button"',
      ' data-delete-material="' + escapeHtml(material.id) + '">DELETE</button>',
      "</div></article>",
    ].join("");
  }

  function renderEditForm(material) {
    return [
      '<form class="admin-edit-form" data-edit-form="' +
        escapeHtml(material.id) + '">',
      '<label class="admin-edit-description">Document title',
      '<input name="title" maxlength="200" required value="' +
        escapeHtml(material.title) + '"></label>',
      '<label>Subject<select name="subject" required data-edit-subject-select>' +
        subjectsForOptions(material.subject) + "</select></label>",
      '<label>Folder<select name="folder" required>' +
        folderOptions(material.subject, material.folder) + "</select></label>",
      '<label class="admin-edit-description">Description',
      '<textarea name="description" maxlength="2000" rows="3">' +
        escapeHtml(material.description) + "</textarea></label>",
      '<div class="admin-edit-actions">',
      '<button class="admin-small-button" type="submit">SAVE DETAILS</button>',
      '<button class="admin-small-button" type="button" data-cancel-edit>CANCEL</button>',
      "</div></form>",
    ].join("");
  }

  function renderDocumentList() {
    const materials = state.catalog.materials.filter(
      (material) => material.subject === state.uploadSubject,
    );
    app.querySelector("#existing-documents-count").textContent = materials.length;
    const list = app.querySelector("#admin-document-list");
    if (!materials.length) {
      list.innerHTML = [
        '<div class="admin-empty-documents">',
        '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">',
        '<path d="M6 3h8l4 4v14H6zM14 3v5h5M9 13h6M9 17h6" />',
        "</svg><h3>No files yet</h3>",
        "<p>Select a subject, pick a folder, and upload your PDF.</p>",
        "</div>",
      ].join("");
      return;
    }
    list.innerHTML = materials.map(renderDocumentCard).join("");
  }

  function updateUploadFolderOptions() {
    const folders = foldersForSubject(state.uploadSubject);
    const select = app.querySelector("#admin-upload-folder");
    const label = app.querySelector("#admin-upload-folder-label");
    label.textContent = "2. Select folder inside " + state.uploadSubject;
    select.innerHTML = folderOptions(state.uploadSubject, state.uploadFolder);
    select.disabled = folders.length === 0;
    app.querySelector("#admin-no-folder").textContent =
      "No folders found in " + state.uploadSubject +
      ". Please create a folder using the box above first!";
    if (folders.length) {
      if (!folders.includes(state.uploadFolder)) {
        state.uploadFolder = folders[0];
        select.value = state.uploadFolder;
      }
      app.querySelector("#admin-upload-submit").disabled = false;
      app.querySelector("#admin-no-folder").hidden = true;
    } else {
      state.uploadFolder = "";
      app.querySelector("#admin-upload-submit").disabled = true;
      app.querySelector("#admin-no-folder").hidden = false;
    }
  }

  function renderAccount() {
    const panel = app.querySelector("#admin-account");
    if (!panel) return;
    const isAdmin = state.session.role === "admin";
    const teacherList = state.teachers.length
      ? state.teachers.map((teacher) => [
        '<span class="admin-folder-chip"><span>',
        escapeHtml(teacher.name) + " (" + escapeHtml(teacher.username) + ")",
        "</span>",
        '<button class="admin-icon-button is-danger" type="button"',
        ' data-remove-teacher="' + escapeHtml(teacher.username) + '"',
        ' aria-label="Remove teacher ' + escapeHtml(teacher.name) + '"',
        ' title="Remove teacher account">',
        '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true">',
        '<path d="M4 6h12M8 6V4h4v2m-6 0 .6 10h6.8L14 6m-4 3v4m2-4v4" />',
        "</svg></button></span>",
      ].join("")).join("")
      : '<p class="admin-empty-inline">No teacher accounts have been created yet.</p>';

    panel.innerHTML = [
      '<div class="admin-panel-heading">',
      '<span class="admin-panel-icon" aria-hidden="true">♢</span>',
      '<div><h2 id="admin-account-heading">Your Account</h2>',
      "<p>Signed in as <strong>" + escapeHtml(state.session.username) +
        "</strong> (" + (isAdmin ? "administrator" : "teacher") + ")</p>",
      "</div></div>",
      isAdmin
        ? '<p class="admin-account-copy">The administrator password is set on the server, so it cannot be changed here.</p>' +
          '<div class="admin-folder-list-wrap">' +
          '<div class="admin-folder-list-heading"><span>Teacher accounts (click trash icon to remove an account):</span>' +
          "<span>" + plural(state.teachers.length, "teacher") + "</span></div>" +
          '<div class="admin-folder-list">' + teacherList + "</div></div>"
        : '<div class="admin-subject-actions">' +
          '<button class="admin-small-button" type="button" data-change-password>CHANGE PASSWORD</button>' +
          "</div>",
    ].join("");
  }

  function captureDrafts() {
    const drafts = {};
    app.querySelectorAll(".admin-shell form[id]").forEach((form) => {
      const values = {};
      form.querySelectorAll("input[name], textarea[name]").forEach((field) => {
        if (field.type !== "file") values[field.name] = field.value;
      });
      drafts[form.id] = values;
    });
    return drafts;
  }

  function restoreDrafts(drafts, submittedFormId) {
    Object.entries(drafts).forEach(([formId, values]) => {
      if (formId === submittedFormId) return;
      const form = app.querySelector("#" + CSS.escape(formId));
      if (!form) return;
      Object.entries(values).forEach(([name, value]) => {
        const field = form.querySelector('[name="' + CSS.escape(name) + '"]');
        if (field && field.type !== "file") field.value = value;
      });
    });
  }

  // Rebuilds the page. Anything typed into a form other than the one just
  // submitted is carried over, including a chosen PDF.
  function renderAdmin(submittedFormId) {
    const drafts = captureDrafts();
    const chosenFile = submittedFormId === "admin-upload-form"
      ? null
      : app.querySelector("#admin-pdf-file");
    const maxNameLength = Number(state.health.maxFolderNameLength) || 100;
    const maxFileSize = Number(state.health.maxUploadBytes) || 0;
    const maxFileMiB = Math.floor(maxFileSize / (1024 * 1024));
    const subjectCount = state.catalog.subjects.length;
    const folderCount = state.catalog.subjects.reduce(
      (total, subject) => total + subject.folders.length,
      0,
    );
    const documentCount = state.catalog.materials.length;

    app.querySelector(".admin-shell").innerHTML = [
      '<section class="admin-intro" aria-labelledby="admin-page-title">',
      '<div class="admin-intro-copy">',
      '<p class="admin-intro-kicker">CS CORE / LIBRARY STUDIO</p>',
      '<h1 id="admin-page-title">Curate the <em>library.</em></h1>',
      "<p>Build a well-organised home for every course, chapter, and study document.</p>",
      '</div><div class="admin-intro-stats">',
      "<div><strong>" + subjectCount + "</strong><span>subjects</span></div>",
      "<div><strong>" + folderCount + "</strong><span>folders</span></div>",
      "<div><strong>" + documentCount + "</strong><span>PDFs</span></div>",
      "</div></section>",
      '<div id="admin-notice" class="admin-notice" role="status" hidden></div>',
      '<section class="admin-folder-panel" aria-labelledby="admin-subject-heading">',
      '<div class="admin-panel-heading">',
      '<span class="admin-panel-icon" aria-hidden="true">＋</span>',
      '<div><h2 id="admin-subject-heading">Create New Subject</h2>',
      "<p>Add a subject partition to the directory and admin selectors.</p>",
      "</div></div>",
      '<form class="admin-folder-form admin-subject-form" id="admin-subject-form">',
      '<label>Subject Name<input name="name" type="text" maxlength="' +
        Number(state.health.maxSubjectNameLength || 80) + '" required',
      ' placeholder="e.g. Computer Graphics"></label>',
      '<label>Course Code<input name="code" type="text" maxlength="' +
        Number(state.health.maxSubjectCodeLength || 32) + '" required',
      ' placeholder="e.g. CG-401"></label>',
      '<label>Description<input name="description" type="text" maxlength="' +
        Number(state.health.maxSubjectDescriptionLength || 200) + '"',
      ' placeholder="Topics covered in this subject"></label>',
      '<label>Card Icon<input name="icon" type="text" maxlength="' +
        Number(state.health.maxSubjectIconLength || 12) + '" required',
      ' placeholder="e.g. ✦"></label>',
      '<label>First Folder <span>(optional)</span><input name="firstFolder"',
      ' type="text" maxlength="' + maxNameLength + '"',
      ' placeholder="e.g. Unit 1: Fundamentals"></label>',
      '<button class="admin-primary-button" type="submit">＋ &nbsp; ADD SUBJECT</button>',
      "</form></section>",
      '<section class="admin-folder-panel" id="admin-workspace">',
      '<div class="admin-panel-heading">',
      '<span class="admin-panel-icon" aria-hidden="true">',
      '<svg viewBox="0 0 20 20" fill="none">',
      '<path d="M2.5 5h5.2l1.5 1.7h8.3v8.8H2.5zM10 9v4m-2-2h4" />',
      "</svg></span><div><h2>Manage Subject Folders</h2>",
      '<p>Add a top folder (e.g. "Unit 1: Fundamentals", "Chapter 3: Trees"), or edit the selected subject</p>',
      "</div></div>",
      '<form class="admin-folder-form" id="admin-folder-form">',
      '<label>Select Subject<select id="admin-folder-subject" required>' +
        subjectsForOptions(state.folderSubject) + "</select></label>",
      '<label>New Folder Name<input id="admin-folder-name" name="folder"',
      ' type="text" maxlength="' + maxNameLength + '" required',
      ' placeholder="e.g. Unit 5: Graph Theory, Chapter 2: Pointers"></label>',
      '<button class="admin-primary-button" type="submit">＋ &nbsp; ADD FOLDER</button>',
      "</form>",
      '<div class="admin-subject-actions"><span>Selected subject:</span>',
      '<button class="admin-small-button" type="button" data-edit-subject>EDIT SUBJECT DETAILS</button>',
      '<button class="admin-small-button is-danger" type="button" data-delete-subject>DELETE SUBJECT</button>',
      "</div>",
      '<div class="admin-folder-list-wrap">',
      '<div class="admin-folder-list-heading">',
      '<span>Folders in <strong id="folder-list-subject"></strong> (pencil renames, trash deletes folder &amp; files):</span>',
      '<span id="folder-count"></span></div>',
      '<div class="admin-folder-list" id="admin-folder-list"></div>',
      "</div></section>",
      '<section class="admin-management-grid">',
      '<section class="admin-upload-card" aria-labelledby="admin-upload-heading">',
      '<div class="admin-upload-heading"><svg viewBox="0 0 20 20" fill="none" aria-hidden="true">',
      '<path d="M10 13V3m-4 4 4-4 4 4M3 13v4h14v-4" />',
      '</svg><h2 id="admin-upload-heading">Upload PDF to Folder</h2></div>',
      '<form id="admin-upload-form" class="admin-upload-form">',
      '<label>1. Subject<select id="admin-upload-subject" name="subject" required>' +
        subjectsForOptions(state.uploadSubject) + "</select></label>",
      '<label><span id="admin-upload-folder-label"></span>' +
        '<select id="admin-upload-folder" name="folder" required></select></label>',
      '<p class="admin-no-folder" id="admin-no-folder" hidden></p>',
      '<label>3. Material title<input name="title" type="text" maxlength="200" required',
      ' placeholder="e.g. Chapter 1: Introduction to Variables"></label>',
      '<label>Description<textarea name="description" maxlength="2000" rows="3"',
      ' placeholder="Optional details about this PDF"></textarea></label>',
      '<label>4. PDF file<input id="admin-pdf-file" name="pdf" type="file"',
      ' accept=".pdf,application/pdf" required></label>',
      '<p class="admin-file-hint">PDF only' +
        (maxFileMiB ? " · Up to " + maxFileMiB + " MiB" : "") + "</p>",
      '<button class="admin-primary-button admin-upload-button" id="admin-upload-submit"',
      ' type="submit">UPLOAD PDF</button>',
      "</form></section>",
      '<section class="admin-documents" aria-labelledby="admin-documents-heading">',
      '<h2 id="admin-documents-heading">',
      '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true">',
      '<path d="M4 2.5h8l4 4v11H4zM12 2.5v4h4M7 11h6M7 14h6" />',
      '</svg>Existing Documents (<span id="existing-documents-count">0</span>)</h2>',
      '<div id="admin-document-list" class="admin-document-list"></div>',
      "</section></section>",
      '<section class="admin-folder-panel" id="admin-account"',
      ' aria-labelledby="admin-account-heading"></section>',
    ].join("");

    restoreDrafts(drafts, submittedFormId);
    if (chosenFile) {
      app.querySelector("#admin-pdf-file").replaceWith(chosenFile);
    }
    renderFolderList();
    updateUploadFolderOptions();
    renderDocumentList();
    renderAccount();
  }

  async function reloadCatalog(submittedFormId) {
    const [catalog, health] = await Promise.all([
      requestJson("/api/catalog"),
      requestJson("/api/health"),
    ]);
    if (!catalog.subjects?.length) {
      throw new Error("The catalog does not contain any subjects.");
    }
    state.catalog = catalog;
    state.health = health;
    const names = catalog.subjects.map((subject) => subject.name);
    if (!names.includes(state.folderSubject)) state.folderSubject = names[0];
    if (!names.includes(state.uploadSubject)) state.uploadSubject = names[0];
    const uploadFolders = foldersForSubject(state.uploadSubject);
    if (!uploadFolders.includes(state.uploadFolder)) {
      state.uploadFolder = uploadFolders[0] || "";
    }
    renderAdmin(submittedFormId);
  }

  async function reloadTeachers() {
    if (state.session.role !== "admin") return;
    state.teachers = (await requestJson("/api/teachers")).teachers;
  }

  async function handleCreateSubject(form) {
    const submit = form.querySelector("button[type=submit]");
    const formData = new FormData(form);
    submit.disabled = true;
    setNotice("Creating the subject…", "pending");
    try {
      const result = await sendJson("/api/subjects", "POST", {
        name: formData.get("name"),
        code: formData.get("code"),
        description: formData.get("description"),
        icon: formData.get("icon"),
        firstFolder: formData.get("firstFolder"),
      });
      state.folderSubject = result.subject.name;
      state.uploadSubject = result.subject.name;
      state.uploadFolder = result.subject.folders[0] || "";
      await reloadCatalog(form.id);
      setNotice(
        'Created "' + result.subject.name + '".' +
          (result.subject.folders.length
            ? " It is ready for uploads."
            : " Add a folder before uploading documents."),
        "success",
      );
    } catch (error) {
      setNotice(error.message || "The subject could not be created.", "error");
      submit.disabled = false;
    }
  }

  async function handleCreateFolder(form) {
    const submit = form.querySelector("button[type=submit]");
    const nameInput = form.querySelector("#admin-folder-name");
    submit.disabled = true;
    setNotice("Creating the folder…", "pending");
    try {
      const result = await sendJson("/api/folders", "POST", {
        subject: state.folderSubject,
        folder: nameInput.value,
      });
      state.folderSubject = result.subject;
      state.uploadSubject = result.subject;
      state.uploadFolder = result.folder;
      await reloadCatalog(form.id);
      setNotice('Created "' + result.folder + '" under ' + result.subject + ".", "success");
    } catch (error) {
      setNotice(error.message || "The folder could not be created.", "error");
      submit.disabled = false;
    }
  }

  async function handleUpload(form) {
    const submit = form.querySelector("#admin-upload-submit");
    const fileInput = form.querySelector("#admin-pdf-file");
    const file = fileInput.files[0];
    if (!file) {
      setNotice("Choose a PDF file to upload.", "error");
      return;
    }
    if (state.health.maxUploadBytes && file.size > state.health.maxUploadBytes) {
      setNotice("The selected PDF exceeds the upload size limit.", "error");
      return;
    }

    submit.disabled = true;
    setNotice("Uploading the PDF…", "pending");
    try {
      const result = await requestJson("/api/upload", {
        method: "POST",
        body: new FormData(form),
      });
      state.uploadSubject = result.material.subject;
      state.uploadFolder = result.material.folder;
      await reloadCatalog(form.id);
      setNotice('Uploaded "' + result.material.title + '".', "success");
    } catch (error) {
      setNotice(error.message || "The PDF could not be uploaded.", "error");
      submit.disabled = false;
    }
  }

  function openFolderDeleteDialog(subject, folder) {
    openDialog({
      title: "Delete folder and files?",
      copy: 'Delete "' + folder + '" from ' + subject + "?",
      warning: "This removes the folder and its documents from the portal.",
      confirmWord: "delete",
      submitLabel: "DELETE FOLDER",
      danger: true,
      onSubmit: async () => {
        const result = await sendJson("/api/folders", "DELETE", {
          subject,
          folder,
        });
        state.folderSubject = subject;
        await reloadCatalog();
        setNotice(result.message, "success");
      },
    });
  }

  function openFolderRenameDialog(subject, folder) {
    openDialog({
      title: "Rename folder",
      copy: "Documents in this folder stay inside it.",
      fields: [{
        name: "newName",
        label: "Folder name",
        value: folder,
        maxLength: Number(state.health.maxFolderNameLength) || 100,
      }],
      submitLabel: "SAVE NAME",
      onSubmit: async (values) => {
        const result = await sendJson("/api/folders", "PUT", {
          subject,
          folder,
          newName: values.newName,
        });
        if (state.uploadSubject === subject && state.uploadFolder === folder) {
          state.uploadFolder = result.folder;
        }
        await reloadCatalog();
        setNotice('Renamed "' + folder + '" to "' + result.folder + '".', "success");
      },
    });
  }

  function openSubjectEditDialog() {
    const subject = selectedSubject(state.folderSubject);
    if (!subject) return;
    openDialog({
      title: "Edit subject details",
      copy: "Folders and documents follow the subject if you rename it.",
      fields: [
        {
          name: "name",
          label: "Subject name",
          value: subject.name,
          maxLength: Number(state.health.maxSubjectNameLength) || 80,
        },
        {
          name: "code",
          label: "Course code",
          value: subject.code,
          maxLength: Number(state.health.maxSubjectCodeLength) || 32,
        },
        {
          name: "description",
          label: "Description",
          value: subject.description,
          maxLength: Number(state.health.maxSubjectDescriptionLength) || 200,
          optional: true,
        },
        {
          name: "icon",
          label: "Card icon",
          value: subject.icon,
          maxLength: Number(state.health.maxSubjectIconLength) || 12,
        },
      ],
      submitLabel: "SAVE SUBJECT",
      onSubmit: async (values) => {
        const result = await sendJson("/api/subjects", "PUT", {
          subject: subject.name,
          name: values.name,
          code: values.code,
          description: values.description,
          icon: values.icon,
        });
        state.folderSubject = result.subject.name;
        if (state.uploadSubject === subject.name) {
          state.uploadSubject = result.subject.name;
        }
        await reloadCatalog();
        setNotice('Saved "' + result.subject.name + '".', "success");
      },
    });
  }

  function openSubjectDeleteDialog() {
    const subject = selectedSubject(state.folderSubject);
    if (!subject) return;
    const documentCount = state.catalog.materials.filter(
      (material) => material.subject === subject.name,
    ).length;
    openDialog({
      title: "Delete subject?",
      copy: 'Delete "' + subject.name + '" with its ' +
        plural(subject.folders.length, "folder") + " and " +
        plural(documentCount, "document") + "?",
      warning: "This cannot be undone.",
      confirmWord: "delete",
      submitLabel: "DELETE SUBJECT",
      danger: true,
      onSubmit: async () => {
        const result = await sendJson("/api/subjects", "DELETE", {
          subject: subject.name,
        });
        await reloadCatalog();
        setNotice(result.message, "success");
      },
    });
  }

  function openPasswordDialog() {
    openDialog({
      title: "Change password",
      copy: "Your other devices will be signed out.",
      fields: [
        {
          name: "currentPassword",
          label: "Current password",
          type: "password",
          autocomplete: "current-password",
        },
        {
          name: "newPassword",
          label: "New password (10 characters or more)",
          type: "password",
          autocomplete: "new-password",
          minLength: 10,
          maxLength: 256,
        },
        {
          name: "confirmPassword",
          label: "Confirm new password",
          type: "password",
          autocomplete: "new-password",
          minLength: 10,
          maxLength: 256,
        },
      ],
      submitLabel: "CHANGE PASSWORD",
      onSubmit: async (values) => {
        await sendJson("/api/account/password", "PUT", {
          currentPassword: values.currentPassword,
          newPassword: values.newPassword,
          confirmPassword: values.confirmPassword,
        });
        setNotice("Your password was changed.", "success");
      },
    });
  }

  function openTeacherRemoveDialog(username) {
    const teacher = state.teachers.find((item) => item.username === username);
    if (!teacher) return;
    openDialog({
      title: "Remove teacher account?",
      copy: "Remove " + teacher.name + " (" + teacher.username + ")?",
      warning:
        "They are signed out at once and can no longer manage content. " +
        "Documents they uploaded stay in the library.",
      submitLabel: "REMOVE TEACHER",
      danger: true,
      onSubmit: async () => {
        await sendJson("/api/teachers", "DELETE", { username });
        await reloadTeachers();
        renderAccount();
        setNotice("Removed the account for " + teacher.name + ".", "success");
      },
    });
  }

  async function handleEditMaterial(form) {
    const materialId = form.dataset.editForm;
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    setNotice("Saving document details…", "pending");
    try {
      const formData = new FormData(form);
      await sendJson(
        "/api/materials/" + encodeURIComponent(materialId),
        "PUT",
        {
          title: formData.get("title"),
          subject: formData.get("subject"),
          folder: formData.get("folder"),
          description: formData.get("description"),
        },
      );
      state.editingMaterialId = "";
      await reloadCatalog();
      setNotice("Document details saved.", "success");
    } catch (error) {
      setNotice(error.message || "The document details could not be saved.", "error");
      submit.disabled = false;
    }
  }

  async function replacePdf(materialId, fileInput) {
    const file = fileInput.files[0];
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setNotice("Choose a PDF file to replace this document.", "error");
      fileInput.value = "";
      return;
    }
    if (state.health.maxUploadBytes && file.size > state.health.maxUploadBytes) {
      setNotice("The selected PDF exceeds the upload size limit.", "error");
      fileInput.value = "";
      return;
    }
    if (!window.confirm('Replace the PDF with "' + file.name + '"?')) {
      fileInput.value = "";
      return;
    }
    setNotice("Replacing the PDF…", "pending");
    try {
      const formData = new FormData();
      formData.append("pdf", file);
      await requestJson(
        "/api/materials/" + encodeURIComponent(materialId) + "/replace-pdf",
        { method: "PUT", body: formData },
      );
      await reloadCatalog();
      setNotice("PDF replaced successfully.", "success");
    } catch (error) {
      // Clearing the field lets the same file be chosen again.
      fileInput.value = "";
      setNotice(error.message || "The PDF could not be replaced.", "error");
    }
  }

  async function deleteMaterial(materialId) {
    const material = state.catalog.materials.find(
      (item) => item.id === materialId,
    );
    if (!material || !window.confirm(
      'Delete "' + material.title + '" from the portal?'
    )) return;
    setNotice("Deleting the document…", "pending");
    try {
      await requestJson("/api/materials/" + encodeURIComponent(materialId), {
        method: "DELETE",
      });
      await reloadCatalog();
      setNotice('Deleted "' + material.title + '".', "success");
    } catch (error) {
      setNotice(error.message || "The document could not be deleted.", "error");
    }
  }

  app.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.id === "admin-subject-form") {
      event.preventDefault();
      handleCreateSubject(form);
    } else if (form.id === "admin-folder-form") {
      event.preventDefault();
      handleCreateFolder(form);
    } else if (form.id === "admin-upload-form") {
      event.preventDefault();
      handleUpload(form);
    } else if (form.id === "admin-dialog-form") {
      event.preventDefault();
      handleDialogSubmit(form);
    } else if (form.matches("[data-edit-form]")) {
      event.preventDefault();
      handleEditMaterial(form);
    }
  });

  app.addEventListener("change", (event) => {
    const target = event.target;
    if (target.id === "admin-folder-subject") {
      state.folderSubject = target.value;
      renderFolderList();
      return;
    }
    if (target.id === "admin-upload-subject") {
      state.uploadSubject = target.value;
      state.uploadFolder = foldersForSubject(target.value)[0] || "";
      updateUploadFolderOptions();
      renderDocumentList();
      return;
    }
    if (target.id === "admin-upload-folder") {
      state.uploadFolder = target.value;
      return;
    }
    if (target.matches("[data-edit-subject-select]")) {
      target.form.elements.folder.innerHTML = folderOptions(target.value, "");
      return;
    }
    if (target.matches("[data-replace-material]")) {
      replacePdf(target.dataset.replaceMaterial, target);
    }
  });

  app.addEventListener("click", (event) => {
    const target = event.target.closest("button");
    if (!target) return;
    if (target.hasAttribute("data-delete-folder")) {
      openFolderDeleteDialog(target.dataset.subject, target.dataset.folder);
    } else if (target.hasAttribute("data-rename-folder")) {
      openFolderRenameDialog(target.dataset.subject, target.dataset.folder);
    } else if (target.hasAttribute("data-edit-subject")) {
      openSubjectEditDialog();
    } else if (target.hasAttribute("data-delete-subject")) {
      openSubjectDeleteDialog();
    } else if (target.hasAttribute("data-change-password")) {
      openPasswordDialog();
    } else if (target.hasAttribute("data-remove-teacher")) {
      openTeacherRemoveDialog(target.dataset.removeTeacher);
    } else if (target.hasAttribute("data-cancel-dialog")) {
      dialogOptions = null;
      dialog.close();
    } else if (target.hasAttribute("data-edit-material")) {
      state.editingMaterialId = target.dataset.editMaterial;
      renderDocumentList();
    } else if (target.hasAttribute("data-cancel-edit")) {
      state.editingMaterialId = "";
      renderDocumentList();
    } else if (target.hasAttribute("data-delete-material")) {
      deleteMaterial(target.dataset.deleteMaterial);
    }
  });

  document.querySelector("[data-admin-logout]")?.addEventListener(
    "click",
    async (event) => {
      event.preventDefault();
      try {
        await fetch("/api/session", { method: "DELETE" });
      } finally {
        window.location.replace("/login/");
      }
    },
  );

  async function load() {
    try {
      // On a static host nothing redirects signed-out visitors, so check here.
      const session = await requestJson("/api/session");
      if (!session.authenticated) {
        window.location.replace("/login/");
        return;
      }
      state.session = session;
      await reloadTeachers();
      await reloadCatalog();
    } catch (error) {
      app.querySelector(".admin-shell").innerHTML = [
        '<div class="admin-spacer" aria-hidden="true"></div>',
        '<section class="state-card"><h1 class="state-title">',
        'The content manager is unavailable</h1><p class="state-message">',
        escapeHtml(error.message || "The server could not be reached."),
        "</p></section>",
      ].join("");
    }
  }

  load();
})();
