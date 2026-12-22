// Same-origin API: the dashboard is served by the FastAPI app itself, so
// relative paths work on any host and port.
const API_BASE = "";

const reviewButton = document.getElementById("reviewButton");
const buttonText = document.getElementById("buttonText");
const spinner = document.getElementById("spinner");
const errorBox = document.getElementById("error");

const SAMPLES = {
    "python-sqli": {
        language: "python",
        code: [
            "def get_user(user_id):",
            "    query = \"SELECT * FROM users WHERE id = \" + user_id",
            "    return execute(query)"
        ].join("\n")
    },
    "python-clean": {
        language: "python",
        code: [
            "def get_user(cursor, user_id):",
            "    cursor.execute(",
            "        \"SELECT id, username FROM users WHERE id = ?\",",
            "        (user_id,),",
            "    )",
            "    return cursor.fetchone()"
        ].join("\n")
    },
    "javascript-xss": {
        language: "javascript",
        code: [
            "var name = location.hash.slice(1);",
            "document.getElementById(\"greeting\").innerHTML = \"Hello \" + name;",
            "eval(name);"
        ].join("\n")
    },
    "sql-delete": {
        language: "sql",
        code: [
            "SELECT * FROM sessions;",
            "DELETE FROM sessions;"
        ].join("\n")
    }
};

function showError(message) {
    errorBox.textContent = message;
    errorBox.classList.remove("hidden");
}

function clearError() {
    errorBox.textContent = "";
    errorBox.classList.add("hidden");
}

function setLoading(loading) {
    reviewButton.disabled = loading;
    buttonText.textContent = loading ? "Analyzing..." : "Review Code";
    spinner.classList.toggle("hidden", !loading);
}

// FastAPI validation errors return detail as a list of objects, while
// application errors return a string. Handle both.
function errorMessage(data, fallback) {
    if (!data || !data.detail) {
        return fallback;
    }
    if (typeof data.detail === "string") {
        return data.detail;
    }
    if (Array.isArray(data.detail)) {
        return data.detail.map((item) => item.msg || "Invalid input").join("; ");
    }
    return fallback;
}

async function checkHealth() {
    const dot = document.getElementById("statusDot");
    const text = document.getElementById("statusText");
    try {
        const response = await fetch(`${API_BASE}/health`);
        if (!response.ok) {
            throw new Error("health check failed");
        }
        const data = await response.json();
        dot.className = "status-dot";
        text.textContent = data.groq_configured
            ? "API connected · Groq enrichment on"
            : "API connected · rule-based review";
    } catch (error) {
        dot.className = "status-dot status-down";
        text.textContent = "API unreachable";
    }
}

function renderFindings(findings) {
    const container = document.getElementById("findings");
    container.innerHTML = "";

    if (!findings.length) {
        container.innerHTML = "<p>No issues matched the checks. Nice work.</p>";
        return;
    }

    findings.forEach((finding) => {
        const item = document.createElement("div");
        item.className = "finding";

        const title = document.createElement("div");
        title.className = "finding-header";

        const issue = document.createElement("span");
        issue.className = "finding-title";
        issue.textContent = finding.issue;

        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = finding.severity;

        title.appendChild(issue);
        title.appendChild(badge);
        item.appendChild(title);

        const explanation = document.createElement("p");
        explanation.textContent = finding.explanation || "";
        item.appendChild(explanation);

        const suggestion = document.createElement("p");
        suggestion.innerHTML = "<strong>Suggestion:</strong> ";
        suggestion.appendChild(document.createTextNode(finding.suggestion || ""));
        item.appendChild(suggestion);

        if (finding.line) {
            const line = document.createElement("p");
            line.innerHTML = "<strong>Line:</strong> ";
            line.appendChild(document.createTextNode(String(finding.line)));
            item.appendChild(line);
        }

        if (finding.historical_rule) {
            const rule = document.createElement("div");
            rule.className = "rule";
            rule.innerHTML = "<strong>Historical Rule:</strong><br>";
            rule.appendChild(document.createTextNode(finding.historical_rule));
            item.appendChild(rule);
        }

        container.appendChild(item);
    });
}

function renderList(elementId, items) {
    const element = document.getElementById(elementId);
    element.innerHTML = "";

    if (!items.length) {
        element.innerHTML = "<li>None identified.</li>";
        return;
    }

    items.forEach((item) => {
        const li = document.createElement("li");
        li.textContent = item;
        element.appendChild(li);
    });
}

function renderResult(data) {
    document.getElementById("qualityScore").textContent = data.quality_rating;
    document.getElementById("findingCount").textContent = data.findings.length;
    document.getElementById("practiceCount").textContent = data.best_practices.length;
    document.getElementById("optimizationCount").textContent = data.optimizations.length;
    document.getElementById("summary").textContent = data.summary;
    document.getElementById("engineBadge").textContent =
        data.engine === "groq" ? "Groq review" : "Rule-based review";

    renderFindings(data.findings);
    renderList("bestPractices", data.best_practices);
    renderList("optimizations", data.optimizations);

    document.getElementById("resultSection").classList.remove("hidden");
    document.getElementById("resultSection").scrollIntoView({
        behavior: "smooth",
        block: "start"
    });
}

async function loadProgress(apiKey) {
    const response = await fetch(`${API_BASE}/progress`, {
        headers: {
            "X-API-Key": apiKey
        }
    });

    if (!response.ok) {
        return;
    }

    const data = await response.json();

    document.getElementById("totalReviews").textContent = data.total_reviews;
    document.getElementById("averageQuality").textContent = data.average_quality ?? "-";
    document.getElementById("bestQuality").textContent = data.best_quality ?? "-";
    document.getElementById("improvement").textContent =
        data.improvement === null
            ? "-"
            : `${data.improvement > 0 ? "+" : ""}${data.improvement}`;

    document.getElementById("progressSection").classList.remove("hidden");
}

async function loadHistory(apiKey) {
    const response = await fetch(`${API_BASE}/reviews`, {
        headers: {
            "X-API-Key": apiKey
        }
    });
    if (!response.ok) {
        return;
    }
    const data = await response.json();
    const container = document.getElementById("history");
    container.innerHTML = "";
    if (!data.reviews.length) {
        container.innerHTML = "<p>No previous reviews yet.</p>";
        document.getElementById("historySection").classList.remove("hidden");
        return;
    }
    data.reviews.forEach((review) => {
        const item = document.createElement("div");
        item.className = "history-item";
        const meta = document.createElement("div");
        meta.className = "history-meta";
        const language = document.createElement("span");
        language.className = "history-language";
        language.textContent = review.language.toUpperCase();
        const score = document.createElement("span");
        score.className = "history-score";
        score.textContent = `${review.quality_rating} / 10`;
        meta.appendChild(language);
        meta.appendChild(score);
        const date = document.createElement("div");
        date.className = "history-date";
        date.textContent = review.created_at;
        const summary = document.createElement("p");
        summary.className = "history-summary";
        summary.textContent = review.summary;
        item.appendChild(meta);
        item.appendChild(date);
        item.appendChild(summary);
        container.appendChild(item);
    });
    document.getElementById("historySection").classList.remove("hidden");
}

document.getElementById("registerButton").addEventListener("click", async () => {
    clearError();
    const username = document.getElementById("username").value.trim();
    const note = document.getElementById("registerNote");

    if (username.length < 3) {
        showError("Choose a username with at least 3 characters.");
        return;
    }

    try {
        const response = await fetch(`${API_BASE}/users`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ username })
        });
        const data = await response.json();
        if (!response.ok) {
            throw new Error(errorMessage(data, "Could not create an API key."));
        }
        document.getElementById("apiKey").value = data.api_key;
        note.textContent =
            "API key created for " + data.username +
            " and filled in below. Copy it now, it will not be shown again.";
        note.classList.remove("hidden");
    } catch (error) {
        showError(error.message);
    }
});

document.getElementById("sample").addEventListener("change", (event) => {
    const sample = SAMPLES[event.target.value];
    if (!sample) {
        return;
    }
    document.getElementById("language").value = sample.language;
    document.getElementById("code").value = sample.code;
});

reviewButton.addEventListener("click", async () => {
    clearError();

    const apiKey = document.getElementById("apiKey").value.trim();
    const language = document.getElementById("language").value;
    const code = document.getElementById("code").value;

    if (!apiKey) {
        showError("Create an API key above, or paste an existing one.");
        return;
    }

    if (!code.trim()) {
        showError("Please enter some code to review.");
        return;
    }

    setLoading(true);

    try {
        const response = await fetch(`${API_BASE}/review`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": apiKey
            },
            body: JSON.stringify({
                language,
                code
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(errorMessage(data, "Review request failed."));
        }

        renderResult(data);
        await loadProgress(apiKey);
        await loadHistory(apiKey);

    } catch (error) {
        showError(error.message);
    } finally {
        setLoading(false);
    }
});

checkHealth();
