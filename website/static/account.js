// Only the forms of the account settings: the rules and the answers to refused input are the backend's.
const SIGN_IN = "/sign-in#account";
const EMAIL_SENT = "If this address is free, we have sent a link to it. Your email changes when you open the link " +
    "(24 hours). No mail? Check the address and the spam folder.";
const EMAIL_CHANGED = "Your email was changed. Sign in with the new address from now on. You stay signed in on " +
    "your devices.";
const FAILED = "Something went wrong. Try again.";

// The token of the confirmation link: out of the address bar and the history at once.
let linkToken = "";
if (location.pathname === "/account/confirm-email") {
    linkToken = location.hash.slice(1);
    history.replaceState(null, "", location.pathname);
}

function signIn() {
    localStorage.removeItem("token");
    localStorage.removeItem("account");
    location.replace(SIGN_IN);
}

// The app shows name and email from the copy of the sign-in until the server's arrive: keep it current.
function renewCopy(profile) {
    const account = JSON.parse(localStorage.getItem("account"));
    if (account && account.id === profile.id) {
        account.email = profile.email;
        account.full_name = profile.full_name;
        localStorage.setItem("account", JSON.stringify(account));
    }
}

async function call(path, body) {
    const headers = {}, token = localStorage.getItem("token");
    if (token) {
        headers.Authorization = "Bearer " + token;
    }
    if (body) {
        headers["Content-Type"] = "application/json";
    }
    const response = await fetch(document.querySelector(".account").dataset.api + "/api/account/" + path, {
        method: body ? "POST" : "GET",
        headers,
        body: body && JSON.stringify(body)
    });
    if (response.status === 401) {
        signIn();
        return new Promise(() => {}); // the page is being left
    }
    const data = response.status === 204 ? null : await response.json();
    if (!response.ok) {
        const error = new Error(FAILED);
        if (Array.isArray(data.detail)) {
            error.message = data.detail.map((item) => item.msg).join(". ");
            error.fields = data.detail.map((item) => item.loc[1]);
        }
        throw error;
    }
    return data;
}

function answer(form, text, isError) {
    const line = form.querySelector(".account__answer");
    line.textContent = text;
    line.classList.toggle("account__answer--error", !!isError);
}

// One form, one call, its answer beside it.
function onSubmit(form, pending, send) {
    const button = form.querySelector("button");
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(form));
        button.disabled = true;
        answer(form, pending);
        for (let input of form.querySelectorAll("[aria-invalid]")) {
            input.removeAttribute("aria-invalid");
        }
        try {
            answer(form, await send(body));
        } catch (err) {
            // anything that is not an answer of the server is a failed connection
            answer(form, err instanceof TypeError ? "Could not reach the server. Try again." : err.message, true);
            for (let field of err.fields || []) {
                form.elements[field]?.setAttribute("aria-invalid", "true");
            }
        } finally {
            button.disabled = false;
        }
    });
}

function confirmPage(form) {
    const button = form.querySelector("button");
    if (!linkToken) {
        answer(form, "This link is not complete. Open it from the mail again.", true);
        return;
    }
    // Only the button changes something: opening the link alone does not.
    onSubmit(form, "Confirming…", async () => {
        await call("email/confirm/", {token: linkToken});
        button.hidden = true;
        if (localStorage.getItem("token")) {
            // the change is done: a copy that can not be renewed now is renewed by the app
            call("profile/").then(renewCopy).catch(() => {});
        }
        return EMAIL_CHANGED;
    });
    button.disabled = false;
}

function accountPage(forms) {
    const [nameForm, passwordForm, emailForm] = forms,
        load = document.querySelector(".account__load");

    function show(profile) {
        renewCopy(profile);
        nameForm.elements.full_name.value = profile.full_name;
        for (let input of document.querySelectorAll("[data-email]")) {
            input.value = profile.email;
        }
    }

    onSubmit(nameForm, "Saving…", async (body) => {
        show(await call("name/", body));
        return "Your name was saved.";
    });
    onSubmit(passwordForm, "Saving…", async (body) => {
        await call("password/", body);
        passwordForm.reset();
        passwordForm.querySelector("[data-email]").value = emailForm.querySelector("[data-email]").value;
        return "Your password was changed. You stay signed in on your devices.";
    });
    onSubmit(emailForm, "Sending…", async (body) => {
        await call("email/", body);
        emailForm.elements.password.value = "";
        return EMAIL_SENT;
    });

    call("profile/").then((profile) => {
        show(profile);
        emailForm.querySelector(profile.can_change_email ? ".account__change" : ".account__off").hidden = false;
        for (let form of forms) {
            if (form === emailForm && !profile.can_change_email) {
                continue;
            }
            for (let control of form.querySelectorAll("input[name], button")) {
                control.disabled = false;
            }
        }
    }).catch(() => {
        load.textContent = "Could not load your account. Reload the page.";
    });
}

addEventListener("DOMContentLoaded", () => {
    // The sections of the header are on another page: for a signed-in person that is /about.
    for (let link of document.querySelectorAll('.header a[href^="#"]')) {
        link.href = link.getAttribute("href") === "#top" ? "/about" : "/about" + link.getAttribute("href");
    }

    const forms = [...document.querySelectorAll("[data-form]")];
    if (forms[0].dataset.form === "confirm") {
        confirmPage(forms[0]);
    } else if (!localStorage.getItem("token")) {
        signIn();
    } else {
        // "/" shows the app only with this cookie
        document.cookie = "mrgr_signed_in=1; Path=/; Max-Age=31536000; SameSite=Lax" +
            (location.protocol === "https:" ? "; Secure" : "");
        accountPage(forms);
    }
});
