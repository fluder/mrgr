// Only the form: accounts and sign-in are the backend's. It stores the sign-in the way the app reads it.
const ENDPOINTS = {"sign-in": "/api/account/sign-in/", "sign-up": "/api/account/register/"};

const DEFAULT_SETTINGS = {
    ui_split_sizes: [], ui_agent_sizes: [], ui_agent_open: false, theme_desktop: "darcula",
    theme_mobile: "darcula", language: "en", max_open_tabs_desktop: 10, max_open_tabs_mobile: 2,
    editor_font_size_desktop: 13, editor_font_size_mobile: 13, deploy_log_font_size_desktop: 13,
    deploy_log_font_size_mobile: 13, mobile_accordion_collapsed_bottom: true, agent_last_backend: "",
    agent_last_model: "", agent_last_effort: ""
};

function errorText(data) {
    if (Array.isArray(data.detail)) {
        return data.detail.map((item) => item.msg).join(". ");
    }
    return data.detail || data.message || "Something went wrong. Try again.";
}

addEventListener("DOMContentLoaded", () => {
    const section = document.querySelector(".auth"),
        form = section.querySelector("form"),
        button = form.querySelector("button"),
        error = form.querySelector(".auth__error"),
        mode = section.dataset.mode,
        // a link into the app keeps its place after the #
        appHash = location.hash;

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(form));
        button.disabled = true;
        error.textContent = "";
        try {
            const response = await fetch(section.dataset.api + ENDPOINTS[mode], {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(body)
            });
            const data = await response.json();
            if (!response.ok) {
                error.textContent = errorText(data);
                return;
            }
            localStorage.setItem("token", data.token);
            localStorage.setItem("account", JSON.stringify({
                id: data.id, email: data.email, full_name: data.full_name,
                settings: data.settings || DEFAULT_SETTINGS, updated_at: data.updated_at
            }));
            // only tells the proxy to serve the app at /, never used to sign in
            const secure = location.protocol === "https:" ? "; Secure" : "";
            document.cookie = "mrgr_signed_in=1; Path=/; Max-Age=31536000; SameSite=Lax" + secure;
            // assign() would not load anything when only the part after the # differs
            // the account page sends people here and gets them back
            history.replaceState(null, "", appHash === "#account" ? "/account" : "/" + appHash);
            location.reload();
        } catch (err) {
            error.textContent = "Could not reach the server. Try again.";
        } finally {
            button.disabled = false;
        }
    });

    button.disabled = false;
});
