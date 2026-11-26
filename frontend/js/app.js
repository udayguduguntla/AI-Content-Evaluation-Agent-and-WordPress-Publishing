// Show a red error message in the #message box. Empty text hides the box.
function showError(text) {
    const box = document.getElementById("message");
    if (!box) return;
    box.textContent = text || "";
    box.className = text ? "error" : "error hidden";
}

// Show a green success message in the #message box. Empty text hides the box.
function showOk(text) {
    const box = document.getElementById("message");
    if (!box) return;
    box.textContent = text || "";
    box.className = text ? "message" : "error hidden";
}

// Call the backend and return the JSON answer. If the call fails, throw an Error with the server's message.
async function api(path, options) {
    const response = await fetch(path, options || {});
    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.indexOf("application/json") !== -1) {
        data = await response.json();
    } else {
        data = await response.text();
    }
    if (!response.ok) {
        const detail = data && data.detail ? data.detail : "Request failed";
        throw new Error(detail);
    }
    return data;
}

// Return the logged-in user, or null when nobody is logged in.
async function currentUser() {
    try {
        return await api("/auth/me");
    } catch (error) {
        return null;
    }
}

// Read one value from the page address, for example ?id=123.
function queryValue(name) {
    return new URLSearchParams(window.location.search).get(name) || "";
}

// Create an element with some text and add it to the parent. Returns the new element.
function addText(parent, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.appendChild(node);
    return node;
}

// Add a small status label such as "approved" to the parent element.
function addStatus(parent, status) {
    const badge = addText(parent, "span", status.replace("_", " "));
    badge.className = status === "failed" ? "status failed" : "status";
    return badge;
}

// Tell the server to log out, then go to the login page.
async function logout() {
    await api("/auth/logout", { method: "POST" });
    window.location.href = "/login.html";
}

// Make the Log out button work on pages that have one.
function bindLogout() {
    const button = document.getElementById("logout");
    if (button) {
        button.addEventListener("click", function () {
            logout();
        });
    }
}

// Login page: skip it when already logged in, otherwise send the email and password.
async function setupLogin() {
    const user = await currentUser();
    if (user) {
        window.location.href = "/dashboard.html";
        return;
    }
    document.getElementById("login-form").addEventListener("submit", async function (event) {
        event.preventDefault();
        showError("");
        try {
            await api("/auth/login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    email: document.getElementById("email").value,
                    password: document.getElementById("password").value
                })
            });
            window.location.href = "/dashboard.html";
        } catch (error) {
            showError(error.message);
        }
    });
}

// All articles loaded for the dashboard. The status filter works on this list.
let dashboardArticles = [];

// Draw the articles table, keeping only the status chosen in the filter.
function drawArticles() {
    const filter = document.getElementById("status-filter").value;
    const box = document.getElementById("article-list");
    box.innerHTML = "";
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Title", "Writer", "Website", "Status", "Score"].forEach(function (name) {
        addText(head, "th", name);
    });
    table.appendChild(head);
    let shown = 0;
    dashboardArticles.forEach(function (article) {
        if (filter && article.overall_status !== filter) return;
        shown += 1;
        const row = document.createElement("tr");
        const titleCell = document.createElement("td");
        const link = document.createElement("a");
        link.href = "/article.html?id=" + article.id;
        link.textContent = article.article_title;
        titleCell.appendChild(link);
        row.appendChild(titleCell);
        addText(row, "td", article.writer_name);
        addText(row, "td", article.site_name);
        const statusCell = document.createElement("td");
        addStatus(statusCell, article.overall_status);
        row.appendChild(statusCell);
        addText(row, "td", article.latest_score === null ? "-" : String(article.latest_score));
        table.appendChild(row);
    });
    if (shown === 0) {
        addText(box, "p", "No articles to show.");
        return;
    }
    box.appendChild(table);
}

// Dashboard page: show the article list, and for admins the writer form and writer list.
async function setupDashboard() {
    bindLogout();
    const user = await currentUser();
    if (!user) {
        window.location.href = "/login.html";
        return;
    }
    document.getElementById("who").textContent = user.full_name + " (" + user.role + ")";
    if (user.role === "admin") {
        document.getElementById("admin-box").classList.remove("hidden");
        document.getElementById("sites-link").classList.remove("hidden");
        document.getElementById("writer-form").addEventListener("submit", async function (event) {
            event.preventDefault();
            try {
                await api("/auth/register", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        full_name: document.getElementById("full-name").value,
                        email: document.getElementById("writer-email").value,
                        password: document.getElementById("writer-password").value
                    })
                });
                document.getElementById("writer-form").reset();
                showOk("Writer created");
                loadUsers();
            } catch (error) {
                showError(error.message);
            }
        });
        loadUsers();
    }
    document.getElementById("status-filter").addEventListener("change", drawArticles);
    try {
        dashboardArticles = await api("/articles");
        drawArticles();
    } catch (error) {
        showError(error.message);
    }
}

// Admin only: list the users, each with an Activate or Deactivate button.
async function loadUsers() {
    let users = [];
    try {
        users = await api("/auth/users");
    } catch (error) {
        showError(error.message);
        return;
    }
    const box = document.getElementById("user-list");
    box.innerHTML = "";
    users.forEach(function (user) {
        const row = document.createElement("p");
        row.textContent = user.full_name + " - " + user.email + " - " + user.role + " - " + (user.is_active ? "active" : "inactive");
        if (user.role !== "admin") {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = user.is_active ? "Deactivate" : "Activate";
            button.addEventListener("click", async function () {
                try {
                    await api("/auth/users/" + user.id + "/active", {
                        method: "PUT",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ is_active: !user.is_active })
                    });
                    loadUsers();
                } catch (error) {
                    showError(error.message);
                }
            });
            row.appendChild(button);
        }
        box.appendChild(row);
    });
}

// Submit page: fill the website list and send the form (with images) to the server.
async function setupSubmit() {
    bindLogout();
    const user = await currentUser();
    if (!user) {
        window.location.href = "/login.html";
        return;
    }
    const setup = await api("/auth/setup");
    document.getElementById("share-note").textContent = "Share the Google Doc with " + (setup.google_service_account_email || "the service account") + ".";
    const sites = await api("/sites");
    const siteSelect = document.getElementById("site");
    sites.forEach(function (site) {
        const option = document.createElement("option");
        option.value = site.id;
        option.textContent = site.site_name;
        siteSelect.appendChild(option);
    });
    if (sites.length === 0) {
        showError("There is no active website yet. Ask an admin to add one.");
    }
    document.getElementById("publish-type").addEventListener("change", function () {
        const box = document.getElementById("schedule-box");
        if (document.getElementById("publish-type").value === "scheduled") {
            box.classList.remove("hidden");
        } else {
            box.classList.add("hidden");
        }
    });
    document.getElementById("article-form").addEventListener("submit", async function (event) {
        event.preventDefault();
        const form = new FormData();
        form.append("article_title", document.getElementById("title").value);
        form.append("google_docs_url", document.getElementById("docs-url").value);
        form.append("wordpress_site_id", document.getElementById("site").value);
        form.append("primary_keyword", document.getElementById("primary").value);
        form.append("secondary_keywords", document.getElementById("secondary").value);
        form.append("min_word_count", document.getElementById("min-words").value);
        form.append("seo_instructions", document.getElementById("instructions").value);
        form.append("categories", document.getElementById("categories").value);
        form.append("tags", document.getElementById("tags").value);
        form.append("publishing_type", document.getElementById("publish-type").value);
        form.append("scheduled_date", document.getElementById("schedule-date").value);
        form.append("scheduled_time", document.getElementById("schedule-time").value);
        form.append("featured_filename", document.getElementById("featured").value);
        const files = document.getElementById("images").files;
        for (let i = 0; i < files.length; i++) {
            form.append("images", files[i]);
        }
        try {
            const article = await api("/articles", { method: "POST", body: form });
            window.location.href = "/article.html?id=" + article.id;
        } catch (error) {
            showError(error.message);
        }
    });
}

// Turn a list into one line of text, or "None" when it is empty.
function listToText(items) {
    if (!items || !items.length) return "None";
    return items.join(", ");
}

// Add a small table of category scores (for example "relevance: 16") to a parent element.
function addScoresTable(parent, scores) {
    const names = Object.keys(scores);
    if (!names.length) return;
    const table = document.createElement("table");
    table.className = "scores";
    names.forEach(function (name) {
        const row = document.createElement("tr");
        addText(row, "td", name.replace("_score", ""));
        addText(row, "td", String(scores[name]));
        table.appendChild(row);
    });
    parent.appendChild(table);
}

// Draw the whole article page, and show only the buttons that fit the current status.
function drawArticle(article) {
    document.getElementById("page-title").textContent = article.article_title;
    const summary = document.getElementById("summary");
    summary.innerHTML = "";
    addText(summary, "h2", article.article_title);
    const statusLine = addText(summary, "p", "Status: ");
    addStatus(statusLine, article.overall_status);
    if (article.failure_reason) addText(summary, "p", "Failure: " + article.failure_reason);
    addText(summary, "p", "Website: " + article.site_name);
    addText(summary, "p", "Keyword: " + article.primary_keyword);
    addText(summary, "p", "Tags: " + listToText(article.tags));
    addText(summary, "p", "Categories: " + listToText(article.categories));
    if (article.wordpress_post_url) {
        const link = document.createElement("a");
        link.href = article.wordpress_post_url;
        link.textContent = article.wordpress_post_url;
        const p = document.createElement("p");
        p.appendChild(link);
        summary.appendChild(p);
    }

    const assets = document.getElementById("assets");
    assets.innerHTML = "";
    addText(assets, "h2", "Images");
    article.assets.forEach(function (asset) {
        let line = asset.filename + " - " + asset.upload_status;
        if (asset.is_featured) line += " - featured";
        if (asset.error_message) line += " - " + asset.error_message;
        addText(assets, "p", line);
    });

    const revisions = document.getElementById("revisions");
    revisions.innerHTML = "";
    addText(revisions, "h2", "Revisions");
    article.revisions.forEach(function (revision) {
        const block = document.createElement("div");
        block.className = "card";
        addText(block, "h3", "Revision " + revision.revision_number);
        addText(block, "p", "Words: " + (revision.word_count === null ? "-" : revision.word_count));
        if (revision.metrics) {
            addText(block, "p", "Keyword count: " + revision.metrics.primary_count);
            addText(block, "p", "Keyword density: " + revision.metrics.primary_density + "%");
            const place = revision.metrics.placement || {};
            addText(block, "p", "In title: " + place.title + ", introduction: " + place.introduction + ", headings: " + place.headings);
            if (revision.metrics.missing_images && revision.metrics.missing_images.length) {
                addText(block, "p", "Missing images: " + revision.metrics.missing_images.join(", "));
            }
        }
        revisions.appendChild(block);
    });

    const evaluations = document.getElementById("evaluations");
    evaluations.innerHTML = "";
    addText(evaluations, "h2", "Evaluations");
    let latest = null;
    article.evaluations.forEach(function (item) {
        if (!item.error_message) latest = item;
        const block = document.createElement("div");
        block.className = "card";
        addText(block, "h3", "Score: " + (item.overall_score === null ? "failed" : item.overall_score));
        if (item.error_message) addText(block, "p", item.error_message);
        addScoresTable(block, item.individual_category_scores || {});
        addText(block, "p", "Strengths: " + listToText(item.strengths));
        addText(block, "p", "Issues: " + listToText(item.issues));
        addText(block, "p", "Suggestions: " + listToText(item.suggestions));
        if (item.keyword_analysis) {
            // Suggested extra keywords are saved inside this text, on their own line.
            addText(block, "p", "Keyword analysis: " + item.keyword_analysis).classList.add("keep-lines");
        }
        addText(block, "p", item.evaluation_summary || "");
        if (item.suggested_tags && item.suggested_tags.length) {
            addText(block, "p", "Suggested tags: " + item.suggested_tags.join(", "));
            addText(block, "p", "Reason: " + (item.tag_reason || ""));
        }
        evaluations.appendChild(block);
    });

    const publishing = document.getElementById("publishing");
    publishing.innerHTML = "";
    addText(publishing, "h2", "Publishing");
    article.publishing_logs.forEach(function (log) {
        addText(publishing, "p", log.publishing_status + (log.error_message ? " - " + log.error_message : ""));
    });

    const hasSuggestion = latest && latest.suggested_tags && latest.suggested_tags.length && !latest.tag_decision;
    document.getElementById("accept-tags").classList.toggle("hidden", !hasSuggestion);
    document.getElementById("keep-tags").classList.toggle("hidden", !hasSuggestion);
    const status = article.overall_status;
    const publishingFailure = status === "failed" && article.failure_reason === "publishing";
    const processingFailure = status === "failed" && !publishingFailure;
    document.getElementById("process").classList.toggle("hidden", ["submitted", "revision_required"].indexOf(status) === -1 && !processingFailure);
    document.getElementById("evaluate").classList.toggle("hidden", status !== "processing" && !processingFailure);
    document.getElementById("resubmit").classList.toggle("hidden", status !== "revision_required" && !processingFailure);
    document.getElementById("publish").classList.toggle("hidden", status !== "approved" && !publishingFailure);
}

// Disable or enable the action buttons, so a slow call (like Evaluate) cannot be started twice.
function setBusy(busy) {
    ["process", "evaluate", "resubmit", "publish", "accept-tags", "keep-tags"].forEach(function (id) {
        document.getElementById(id).disabled = busy;
    });
}

// Article page: load the article and connect each button to its API call.
async function setupArticle() {
    bindLogout();
    const user = await currentUser();
    if (!user) {
        window.location.href = "/login.html";
        return;
    }
    const articleId = queryValue("id");

    // Load the article again and redraw the page.
    async function reload() {
        const article = await api("/articles/" + articleId);
        drawArticle(article);
    }

    // Send a POST for one action button, then redraw the page.
    async function run(path) {
        showError("");
        setBusy(true);
        showOk("Working...");
        try {
            await api(path, { method: "POST" });
            await reload();
            showOk("Done");
        } catch (error) {
            showError(error.message);
            await reload();
        } finally {
            setBusy(false);
        }
    }

    document.getElementById("process").addEventListener("click", function () {
        run("/articles/" + articleId + "/process");
    });
    document.getElementById("evaluate").addEventListener("click", function () {
        run("/articles/" + articleId + "/evaluate");
    });
    document.getElementById("resubmit").addEventListener("click", function () {
        run("/articles/" + articleId + "/resubmit");
    });
    document.getElementById("publish").addEventListener("click", function () {
        run("/articles/" + articleId + "/publish");
    });
    document.getElementById("accept-tags").addEventListener("click", function () {
        run("/articles/" + articleId + "/accept-suggested-tags");
    });
    document.getElementById("keep-tags").addEventListener("click", function () {
        run("/articles/" + articleId + "/keep-original-tags");
    });
    document.getElementById("asset-form").addEventListener("submit", async function (event) {
        event.preventDefault();
        const form = new FormData();
        form.append("featured_filename", document.getElementById("more-featured").value);
        const files = document.getElementById("more-images").files;
        for (let i = 0; i < files.length; i++) form.append("images", files[i]);
        try {
            await api("/articles/" + articleId + "/assets", { method: "POST", body: form });
            await reload();
            showOk("Images saved");
        } catch (error) {
            showError(error.message);
        }
    });
    try {
        await reload();
    } catch (error) {
        showError(error.message);
    }
}

// Websites page (admin only): list the sites, and add, edit or test them.
async function setupSites() {
    bindLogout();
    const user = await currentUser();
    if (!user) {
        window.location.href = "/login.html";
        return;
    }
    if (user.role !== "admin") {
        showError("Admin access is required");
        return;
    }

    // Load the registered websites, each with an Edit and a Test connection button.
    async function loadSites() {
        let sites = [];
        try {
            sites = await api("/sites");
        } catch (error) {
            showError(error.message);
            return;
        }
        const box = document.getElementById("site-list");
        box.innerHTML = "";
        sites.forEach(function (site) {
            const block = document.createElement("div");
            block.className = "card";
            addText(block, "h3", site.site_name);
            addText(block, "p", site.site_url + " - " + site.timezone + " - " + (site.is_active ? "active" : "inactive"));
            const edit = document.createElement("button");
            edit.type = "button";
            edit.textContent = "Edit";
            edit.addEventListener("click", function () {
                document.getElementById("site-id").value = site.id;
                document.getElementById("site-name").value = site.site_name;
                document.getElementById("site-url").value = site.site_url;
                document.getElementById("site-user").value = site.username || "";
                document.getElementById("site-password").value = "";
                document.getElementById("site-timezone").value = site.timezone;
                document.getElementById("site-seo").value = site.seo_guidelines || "";
                document.getElementById("site-active").checked = site.is_active;
                document.getElementById("site-form-title").textContent = "Edit website";
                document.getElementById("site-form").scrollIntoView();
            });
            const test = document.createElement("button");
            test.type = "button";
            test.textContent = "Test connection";
            test.addEventListener("click", async function () {
                try {
                    const result = await api("/sites/" + site.id + "/test-connection", { method: "POST" });
                    showOk("Connected as " + result.name);
                } catch (error) {
                    showError(error.message);
                }
            });
            block.appendChild(edit);
            block.appendChild(test);
            box.appendChild(block);
        });
    }

    document.getElementById("site-form").addEventListener("submit", async function (event) {
        event.preventDefault();
        const payload = {
            site_name: document.getElementById("site-name").value,
            site_url: document.getElementById("site-url").value,
            username: document.getElementById("site-user").value,
            application_password: document.getElementById("site-password").value,
            timezone: document.getElementById("site-timezone").value,
            seo_guidelines: document.getElementById("site-seo").value,
            is_active: document.getElementById("site-active").checked
        };
        const siteId = document.getElementById("site-id").value;
        try {
            if (siteId) {
                await api("/sites/" + siteId, {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });
            } else {
                await api("/sites", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });
            }
            document.getElementById("site-form").reset();
            document.getElementById("site-id").value = "";
            document.getElementById("site-active").checked = true;
            document.getElementById("site-form-title").textContent = "Add website";
            showOk("Website saved");
            loadSites();
        } catch (error) {
            showError(error.message);
        }
    });
    loadSites();
}

// Each page has data-page in its <body>. Start the code for the page that is open.
const page = document.body.dataset.page;
if (page === "login") setupLogin();
if (page === "dashboard") setupDashboard();
if (page === "submit") setupSubmit();
if (page === "article") setupArticle();
if (page === "sites") setupSites();
