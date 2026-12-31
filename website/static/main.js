addEventListener("DOMContentLoaded", () => {
    const menu = document.querySelector(".header__menu");

    // A link into the app keeps its place after the #: it goes along to sign in and sign up.
    // The anchors of the page itself are not such a place.
    if (location.hash && !document.getElementById(location.hash.slice(1))) {
        for (let link of document.querySelectorAll('a[href="/sign-in"], a[href="/sign-up"]')) {
            link.hash = location.hash;
        }
    }

    // iPhone Safari's own event of a two finger zoom. Only on touch screens: Safari on a Mac sends it
    // for the touchpad too.
    if (matchMedia("(pointer: coarse)").matches) {
        document.addEventListener("gesturestart", (e) => e.preventDefault());
    }

    document.addEventListener("click", (e) => {
        if (!menu.contains(e.target) || e.target.closest("a")) {
            menu.open = false;
        }
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            menu.open = false;
        }
    });
});
