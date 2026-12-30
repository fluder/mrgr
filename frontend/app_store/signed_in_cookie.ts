// Says only that this browser is signed in, for the server that chooses what `/` shows: the website or the
// app. Never used for access.
export function setSignedInCookie(isSignedIn: boolean) {
    const maxAge = isSignedIn ? 365 * 24 * 60 * 60 : 0;
    const secure = location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `mrgr_signed_in=1; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
}
