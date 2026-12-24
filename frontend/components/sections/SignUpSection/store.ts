import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { ApiServerError } from "@/utils/api";

// The server's rules for a new account (backend/app/services/accounts.py), checked here before sending.
const EMAIL_RE = /^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$/;
export const MIN_PASSWORD_LENGTH = 8;


// The fields a server refusal names; empty for any other error.
function refusedFields(detail: unknown): string[] {
    return Array.isArray(detail) ? detail.map((entry) => entry?.loc?.[1]) : [];
}


export class SignUpSectionStore {
    email: string = "";
    password: string = "";
    fullName: string = "";
    error: string | null = null;
    isLoading: boolean = false;
    emailRefused: boolean = false;
    passwordRefused: boolean = false;

    constructor() {
        initComponentStore(this);
    }

    setEmail(value: string) {
        this.email = value;
        this.emailRefused = false;
        this.error = null;
    }

    setPassword(value: string) {
        this.password = value;
        this.passwordRefused = false;
        this.error = null;
    }

    setFullName(value: string) {
        this.fullName = value;
        this.error = null;
    }

    async submit() {
        // Enter can be pressed again while the request runs.
        if (this.isLoading) return;
        if (!this.email || !this.password) {
            this.error = "Please fill in all fields.";
            return;
        }
        if (!this.fullName) {
            this.error = "Please enter your name.";
            return;
        }
        this.emailRefused = !EMAIL_RE.test(this.email);
        // Counted in characters, as the server does.
        this.passwordRefused = [...this.password].length < MIN_PASSWORD_LENGTH;
        if (this.emailRefused || this.passwordRefused) {
            this.error = null;
            return;
        }
        this.isLoading = true;
        this.error = null;
        try {
            await appStore.account.signUp(this.email, this.password, this.fullName);
        } catch (e) {
            if (e instanceof ApiServerError) {
                const fields = refusedFields(e.detail);
                this.emailRefused = fields.includes("email");
                this.passwordRefused = fields.includes("password");
                if (!this.emailRefused && !this.passwordRefused) this.error = e.message;
            } else {
                this.error = "Connection error. Please try again.";
            }
        } finally {
            this.isLoading = false;
        }
    }
}
